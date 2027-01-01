"""Local per-user supervisor. Only explicitly enrolled checkouts can wake a session."""
from contextlib import suppress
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
import portable_service
import portable_fs
import protect
import relay
import webcheck

IDLE = 900
PHASES = {'open':'작업 중','merging':'병합 중','merged':'병합 완료','restored':'복구 완료',
          'conflict':'충돌 검토','failed':'검증 실패','stopped':'중단'}
ERRORS = duet.ERRORS + (KeyError, TypeError)


class Parallel(duet.Session):
    """Hooks can auto-approve. A human may explicitly confirm the reviewed revision."""
    def _config(self):
        cfg=always.read(self.folder.parent.parent)
        if not cfg or cfg['name']!=self.name or cfg['branch']!=live.branch_id(self.root):
            raise ValueError('프로젝트 연결이 종료되었습니다.')
        return cfg

    def _waiting(self,cfg):
        if self.data['phase'] not in ('open','stopped'):
            return '',False
        if self.scan_error:
            return self.scan_error,False
        reasons=[]
        now=time.time()
        for side in duet.SIDES:
            member=cfg['members'].get(side)
            app=duet.NAMES[side]
            if not member:
                return app+' 연결 대기',False
            if now-member['time']>=IDLE:
                reasons.append(app+' 완료 확인 만료')
            elif member['status']=='working':
                return app+' 응답 완료 대기',False
            elif member['status']!='done':
                reasons.append(app+' 작업 중단')
            elif not member.get('stamp'):
                reasons.append(app+' 변경 확인 필요')
            elif member['stamp']!=self.scan.get('sides',{}).get(side):
                reasons.append(app+' 완료 후 변경됨')
        if not self.scan['files']:
            return '반영할 변경이 없습니다.',False
        if not reasons and self.data['phase']=='open':
            for side in duet.SIDES:
                if always.coordination.missed_after_timeout(self.root,cfg,side):
                    return duet.NAMES[side]+' 종료 후 새 결정 도착 · 같은 대화에서 확인하거나 검토 후 재시도하세요.',True
            notice = self.dependencies()
            if notice:
                return notice,False
        if self.data['phase']=='stopped':
            reasons.append('세션 중단')
        if self.data.get('retrySeq')==cfg['seq']:
            reasons.append('검사 중단 후 변경 확인 필요')
        return ' · '.join(reasons),bool(reasons)

    def dependencies(self):
        return webcheck.dependency_notice(self.root, [f['path'] for f in self.scan['files']])

    def approve(self,cfg):
        self.approval=(self.folder.parent.parent,self.name,cfg['seq'])
        self.data['confirmed']=self.scan['sides'].copy()
        self._begin_merge({})

    def action(self,payload):
        if not isinstance(payload,dict) or payload.get('action') not in ('merge','undo','retry','cancel'):
            raise ValueError('작업 완료는 앱에서 감지합니다.')
        with self.lock:
            cfg=self._config()
            if payload['action']=='retry':
                if self.worker and self.worker.is_alive():
                    raise ValueError('진행 중인 작업을 기다리세요.')
                self._refresh(True)
                if not self._waiting(cfg)[1] or payload.get('revision')!=self.scan['revision']:
                    raise ValueError('완료 상태와 변경을 다시 확인하세요.')
                return self.approve(cfg)
            if payload['action']=='merge':
                if any(m['status']=='working' and time.time()-m['time']<IDLE
                       for m in cfg['members'].values()):
                    raise ValueError('진행 중인 작업을 기다리세요.')
                self.approval=(self.folder.parent.parent,self.name,cfg['seq'])
            return super().action(payload)

    def state(self):
        with self.lock:
            result=super().state()
            result['always']='parallel'
            result['waiting'],result['canRetry']=self._waiting(self._config())
            return result


class Runtime:
    def __init__(self,root,records,cfg):
        self.root,self.records,self.cfg = root,records,cfg
        self.parallel = cfg['mode']=='parallel'
        cls = Parallel if self.parallel else always_shared.Shared
        self.session = cls(root,cfg['name'])
        self.position = 0
        self.checked_seq = None
        self.waiting_dependencies = False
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
        warning = always.coordination.blocked_notice(self.cfg)
        if warning or self.web_error:
            result['message'] = '\n'.join(filter(None, (warning, result['message'], self.web_error)))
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
        if not self.parallel:
            return
        if self.checked_seq==cfg['seq']:
            # Only poll package readiness. On recovery re-scan both trees and
            # recheck completion, expiry and stamps before approving anything.
            if not self.waiting_dependencies or self.session.dependencies():
                return
        self.waiting_dependencies = False
        pair=cfg['members']
        if not all(pair.get(side,{}).get('status')=='done' and pair[side].get('stamp')
                   for side in duet.SIDES):
            return
        with session.lock:
            if session.data['phase'] not in ('open','failed'):
                return
            self.checked_seq=cfg['seq']
            try:
                session._refresh(True)
            except ValueError:
                # A later clean scan must not silently resume an interrupted approval.
                session.data['retrySeq']=cfg['seq']
                session._save()
                return
            if session.data['phase']=='open':
                waiting, manual = session._waiting(cfg)
                if not waiting:
                    session.approve(cfg)
                elif not manual and session.scan['files']:
                    self.waiting_dependencies = True

    def summary(self):
        cfg = self.cfg
        phase = self.session.data['phase'] if self.parallel else 'open'
        pair = cfg['members']
        text = PHASES.get(phase,'대기')
        if phase=='open':
            text = ('두 앱 연결됨' if len(pair)==2 else '상대 대기')
        if self.waiting_dependencies:
            text='웹 의존성 대기'
        if always.coordination.blocked_notice(cfg):
            text='공유 차단 · 대시보드 확인'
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
    fd = portable_fs.lock_folder(folder, blocking=False)
    status = None
    active = {}
    menu = None
    done = threading.Event()
    for sig in (signal.SIGTERM,signal.SIGINT):
        signal.signal(sig,lambda *_:done.set())
    last = None
    written = 0
    try:
        (folder/'stop').unlink(missing_ok=True)
        status = portable_service.Status()
        autosave.replace(folder/'status.url', status.url)
        while not done.is_set() and not relay.checked(folder/'stop'):
            summaries = []
            keep = set()
            for records,root,cfg in enrolled(folder):
                summary = dict(project=root.name,branch='',phase='대화 대기',codex='대기',claude='대기',url='',preview=False)
                # Keep a grace period for manual confirmation after the hook timeout.
                if time.time()-cfg['updated']<(IDLE*2 if cfg['mode']=='parallel' else IDLE):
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
                status.projects = summaries
                autosave.replace(folder/'menu.json',data)
                written,last = time.monotonic(),data
            if sys.platform == 'darwin' and (not menu or menu.poll() is not None):
                command=[str(folder/'ContextDuet'),str(folder/'menu.json'),'--probe',str(folder/'probe.json')]
                if (folder/'ContextDuet').is_file():
                    menu=subprocess.Popen(command)
            done.wait(.65 if active else 1.5)
    finally:
        if status:
            status.shutdown()
            status.server_close()
            (folder/'status.url').unlink(missing_ok=True)
        if menu and menu.poll() is None:
            menu.terminate()
        for runtime in active.values():
            runtime.close()
        os.close(fd)


if __name__=='__main__':
    run()
