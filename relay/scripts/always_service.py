"""Local per-user supervisor. Only explicitly enrolled checkouts can wake a session."""
from contextlib import suppress
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time

if __name__ == '__main__':
    sys.path.insert(0,str(Path(__file__).resolve().parent))

import always
import always_shared
import always_web
import autosave
import duet
import duet_server
import live
import protect
import relay

IDLE = 900
PHASES = {'open':'작업 중','merging':'병합 중','merged':'병합 완료','restored':'복구 완료',
          'conflict':'충돌 검토','failed':'검증 실패','stopped':'중단'}
ERRORS = duet.ERRORS + (KeyError, TypeError)


class Parallel(duet.Session):
    """Only hooks can mark work complete. Human review and undo remain available."""
    def action(self,payload):
        if not isinstance(payload,dict) or payload.get('action') not in ('merge','undo'):
            raise ValueError('작업 완료는 앱에서 감지합니다.')
        return super().action(payload)

    def state(self):
        result = super().state()
        result['always'] = 'parallel'
        return result


class Runtime:
    def __init__(self,root,records,cfg):
        self.root,self.records,self.cfg = root,records,cfg
        self.parallel = cfg['mode']=='parallel'
        cls = Parallel if self.parallel else always_shared.Shared
        self.session = cls(root,cfg['name'])
        self.position = 0
        self.checked_seq = None
        self.web_error = ''
        self.server = None
        self.closing = threading.Event()

    def start(self):
        self.server = duet_server.Server(self,0)
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        if self.cfg['web']!='off':
            self.web_thread = threading.Thread(target=self._web,daemon=True)
            self.web_thread.start()

    @property
    def fd(self):
        return self.session.fd

    def state(self):
        result = self.session.state()
        if self.parallel and self.cfg['share']:
            result['coordination'] = {
                side: always.coordination.counts(self.cfg['members'].get(side, {}))
                for side in duet.SIDES}
        if self.web_error:
            result['message'] = (result['message']+' · '+self.web_error).strip(' ·')
        return result

    def action(self,payload):
        if self.closing.is_set():
            raise ValueError('프로젝트 연결이 종료되었습니다.')
        self.session.action(payload)

    def _web(self):
        while not self.closing.is_set():
            try:
                with always_web.open_views(self.session,self.cfg['web'],self.cfg['install'],cancel=self.closing) as views:
                    self.server.previews = views
                    self.web_error = ''
                    if views is not None:
                        while not self.closing.wait(3) and views.active():
                            pass
            except ERRORS:
                self.web_error = '개발 서버를 시작하지 못했습니다. 의존성과 포트를 확인하세요.'
                if self.cfg['web']!='detect':
                    return
            finally:
                self.server.previews = None
            self.closing.wait(6)

    def sync(self):
        cfg = always.read(self.records)
        if not cfg or cfg['name']!=self.cfg['name'] or cfg['branch']!=live.branch_id(self.root):
            raise ValueError('프로젝트 연결이 종료되었습니다.')
        session = self.session
        for row in cfg['events']:
            if row['seq'] <= self.position:
                continue
            if self.parallel:
                session.emit(row['who'],row['kind'],row['text'])
            else:
                session.feed(row)
            self.position = row['seq']
        self.cfg = cfg
        if not self.parallel or session.data['phase']!='open':
            return
        if self.checked_seq==cfg['seq']:
            return
        pair = cfg['members']
        if not all(pair.get(side,{}).get('status')=='done' and pair[side].get('stamp')
                   and time.time()-pair[side]['time']<IDLE for side in duet.SIDES):
            return
        with session.lock:
            self.checked_seq=cfg['seq']
            session._refresh(True)
            stamps = {side:pair[side]['stamp'] for side in duet.SIDES}
            if session.scan['sides']!=stamps:
                session.data['message']='완료 후 변경이 있어 자동 병합을 보류했습니다.'
                return
            # Recheck the exact completed turns under the publication lock.
            session.approval = (self.records,cfg['name'],cfg['seq'])
            session.data['confirmed']=stamps
            session._begin_merge({})

    def summary(self):
        cfg = self.cfg
        phase = self.session.data['phase'] if self.parallel else 'open'
        pair = cfg['members']
        text = PHASES.get(phase,'대기')
        if phase=='open':
            text = ('두 앱 연결됨' if len(pair)==2 else '상대 대기')
        result = dict(project=self.root.name,branch=self.session.data['branch'] if self.parallel else self.session.branch,
                      phase=text,url=self.server.url,preview=bool(self.server.previews))
        for side in duet.SIDES:
            last = next((e['kind'] for e in reversed(cfg['events']) if e['who']==side and e['kind'] not in ('followup','delivered','ack')),'')
            result[side] = {**duet.LABELS,'change':'수정 중','done':'완료'}.get(last,'대기')
        return result

    def close(self):
        self.closing.set()
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            if hasattr(self,'web_thread'):
                self.web_thread.join(5)
        self.session.close()


def enrolled(folder):
    for index in folder.glob('*.project'):
        try:
            link = protect.load(folder,index.name)
            root,records = Path(link['root']),Path(link['records'])
            if not records.is_relative_to(folder.parent) or records.resolve()!=records:
                continue
            cfg = always.read(records)
            if not cfg or link['name']!=cfg['name'] or cfg['root']!=str(root):
                continue
            yield records,root,cfg
        except ERRORS:
            continue


def run():
    folder = always.home()
    fd = os.open(folder,os.O_RDONLY|os.O_NOFOLLOW|os.O_DIRECTORY)
    fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
    active = {}
    menu = None
    done = threading.Event()
    for sig in (signal.SIGTERM,signal.SIGINT):
        signal.signal(sig,lambda *_:done.set())
    last = None
    written = 0
    try:
        while not done.is_set():
            summaries = []
            keep = set()
            for records,root,cfg in enrolled(folder):
                summary = dict(project=root.name,branch='',phase='대화 대기',codex='대기',claude='대기',url='',preview=False)
                if time.time()-cfg['updated']<IDLE:
                    try:
                        if records in active and active[records].cfg['name']!=cfg['name']:
                            active.pop(records).close()
                        if records not in active:
                            if (root.resolve()!=root or relay.history(root,relay.storage(root)).resolve()!=records or
                                    live.branch_id(root)!=cfg['branch']):
                                raise ValueError('프로젝트가 변경되었습니다.')
                            active[records] = Runtime(root,records,cfg)
                            active[records].start()
                        runtime = active[records]
                        runtime.sync()
                        summary = runtime.summary()
                        keep.add(records)
                    except ERRORS as exc:
                        summary['phase']='폴더·브랜치 확인'
                        print(type(exc).__name__,file=sys.stderr,flush=True)
                summaries.append(summary)
            for key in active.keys()-keep:
                active.pop(key).close()
            data = json.dumps(dict(projects=summaries),ensure_ascii=False)
            if data!=last or time.monotonic()-written>12:
                autosave.replace(folder/'menu.json',data)
                written,last = time.monotonic(),data
            if not menu or menu.poll() is not None:
                command=[str(folder/'ContextDuet'),str(folder/'menu.json'),'--probe',str(folder/'probe.json')]
                if (folder/'ContextDuet').is_file():
                    menu=subprocess.Popen(command)
            done.wait(.65 if active else 1.5)
    finally:
        if menu and menu.poll() is None:
            menu.terminate()
        for runtime in active.values():
            runtime.close()
        os.close(fd)


if __name__=='__main__':
    run()
