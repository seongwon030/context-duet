"""Per-checkout consent and short, bounded event records for Always On."""
import coordination
import json
import shlex
import os
from pathlib import Path
import secrets
import time

import autosave
import backups
import conflicts
import duet
import guard
import live
import peer
import protect
import portable_fs
import relay
import shell_targets
import snapshots
import transaction as tx
from repo_state import git, fingerprint

MARK = '.always-on'
LOCAL = '.contextduet-local'
ROLES = {'codex':'codex','claude-code':'claude'}


def home():
    base = Path.home().resolve()/'.relay'
    relay.checked(base, directory=True, create=True)
    folder = base/'.always'
    relay.checked(folder, directory=True, create=True)
    return folder


def read(records):
    return protect.load(records, MARK)


def coordinates(root):
    store = relay.storage(root,True)
    return store, relay.history(root,store,True)


def _carry(root,folder,cfg,phase):
    """Only re-use verified images of earlier publications, never unrelated edits."""
    import duet_merge
    base=cfg['base']
    if git(root,'rev-parse','HEAD').decode().strip()!=base:
        return {}
    overlay=duet_merge._overlay(Path(cfg['trees']['codex']),base)
    if overlay!=duet_merge._overlay(Path(cfg['trees']['claude']),base):
        raise ValueError('기준이 서로 다릅니다.')
    if phase=='merged':
        receipt=protect.load(folder,duet_merge.UNDO)
        if not receipt or receipt['base']!=base or receipt['scope']!=backups.scope(root):
            raise ValueError('이전 병합 기록을 확인하세요.')
        overlay.update({name:[version,mode] for name,(_,mode,version) in receipt['entries'].items()})
    if not overlay:
        return {}
    if len(overlay)>backups.MAX_COUNT or git(root,'diff','--cached','--name-only','-z','--'):
        raise ValueError('이전 변경 수 또는 스테이징을 확인하세요.')
    images={}
    remaining=backups.MAX_TOTAL
    for name,(version,mode) in overlay.items():
        if not snapshots.eligible(name) or relay.sensitive(name):
            raise ValueError('이전 반영 경로를 확인하세요.')
        data,access=duet_merge._read(root,name)
        remaining-=len(data or b'')
        if remaining<0 or tx.version(data)!=version or (data is not None and mode!=access):
            raise ValueError('병합 후 원본이 변경되었습니다.')
        images[name]=(data,mode)
    return images


def _seed(tree,base,images):
    entries={}
    for name,(data,mode) in images.items():
        path=protect.member(tree,name)
        if data is None:
            path.unlink(missing_ok=True)
        else:
            path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            backups.atomic(path,data,mode)
        entries[name]=[tx.version(data),mode]
    protect.save(relay.history(tree,relay.storage(tree)),dict(base=base,entries=entries),'.always-base')


def prepare(root,name,images=None,expected=None):
    """Keep both checkouts writable under the original app's project permission."""
    if not images:
        duet.clean(root)
    parent = root/LOCAL
    marker = parent/'.gitignore'
    if not os.path.lexists(parent):
        relay.checked(parent, directory=True, create=True)
        autosave.replace(marker,'*\n')
    if (not relay.checked(parent, directory=True) or not relay.checked(marker)
            or marker.read_text() != '*\n' or git(root,'ls-files','--',LOCAL)):
        raise ValueError('예약된 작업 경로를 확인하세요. '+LOCAL)
    folder = parent/name
    portable_fs.mkdir_private(folder, exist_ok=False)
    relay.checked(folder, directory=True)
    base = git(root,'rev-parse','HEAD').decode().strip()
    if images and base!=expected:
        raise ValueError('기준 커밋이 변경되었습니다.')
    paths = {}
    for side in duet.SIDES:
        dest = folder/side
        git(root,'-c','core.hooksPath=/dev/null','worktree','add','-q','--detach',str(dest),base)
        paths[side] = str(dest)
    with duet.Session(root,name,paths,resume=bool(images)) as session:
        if images:
            for tree in session.trees.values():
                _seed(tree,base,images)
        return paths,session.data['ids'],base


def registration(root, store, records, mode, web, install, share):
    branch = live.branch_id(root)
    if not branch or (store/protect.MARK).exists() or (store/'.transaction').exists():
        raise ValueError('일반 Git 브랜치와 보호 상태를 확인하세요.')
    prior = read(records)
    if prior:
        if (branch,mode,web,install,share) == tuple(prior[k] for k in ('branch','mode','web','install','share')):
            return branch, prior
        raise ValueError('기존 프로젝트의 설정을 변경하려면 먼저 off로 해제하세요.')
    return branch, None


def enable(root, mode='shared', web='detect', install=False, share=True, expected=None):
    root = root.resolve()
    store, records = coordinates(root)
    with autosave.locked(store):
        if mode not in ('parallel','shared') or web not in ('detect','auto','vite','next','off'):
            raise ValueError('설정 값을 확인하세요.')
        branch, prior = registration(root, store, records, mode, web, install, share)
        if expected and expected != live.worktree_id(root) + branch:
            raise ValueError('확인한 작업 폴더 또는 브랜치가 변경되었습니다. start를 다시 실행하세요.')
        if prior:
            return prior
        name = 'always-'+secrets.token_hex(6)
        cfg = dict(name=name, branch=branch, mode=mode, web=web, install=install, share=share,
                   root=str(root), members={}, seq=0, events=[], updated=0, trees={}, ids={})
        if mode=='parallel':
            cfg['trees'],cfg['ids'],cfg['base']=prepare(root,name)
        if share:
            links = live.Links(store,'codex','',autosave.read,autosave.replace,root)
            if not links.project:
                links.project = dict(worktree=live.worktree_id(root),branches={},excluded=[],
                                     alwaysBranch=branch,alwaysId=name)
                links.save()
            marker = records/'.auto'
            if not autosave.enabled(records):
                cfg['autoBefore'] = marker.read_text() if relay.checked(marker) else None
                autosave.set_mode(records,'on')
        protect.save(records,cfg,MARK)
        protect.save(home(),dict(root=str(root),records=str(records.resolve()),name=name),store.name+'.project')
        return cfg


def disable(root):
    store, records = coordinates(root)
    with autosave.locked(store):
        cfg = read(records)
        if not cfg:
            return
        (records/MARK).unlink()
        (home()/(store.name+'.project')).unlink(missing_ok=True)
        if cfg['share']:
            links = live.Links(store,'codex','',autosave.read,autosave.replace,root)
            if (links.project or {}).get('alwaysId')==cfg.get('consentId',cfg['name']):
                links.project = None
                links.save()
            marker = records/'.auto'
            if 'autoBefore' in cfg and relay.checked(marker) and marker.read_text()=='on':
                if cfg['autoBefore'] is None:
                    marker.unlink()
                else:
                    autosave.set_mode(records,cfg['autoBefore'])


def note(cfg, role, kind, text, path=None):
    cfg['seq'] += 1
    cfg['updated'] = time.time()
    cfg['events'] = cfg['events'][-99:] + [dict(seq=cfg['seq'],who=role,kind=kind,
        text=text,time=cfg['updated'],path=path)]


def _targets(event, root):
    if event['tool_name']=='Bash':
        return shell_targets.parse(event['tool_input']['command'],event['cwd'],root=root)
    if event['tool_name']=='Read':
        return [event['tool_input'].get('file_path')]
    return list(conflicts.targets(event))


def _reading(command):
    """Only accept simple inspection commands in independent mode."""
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        lexer.commenters = ''
        if any(c in command for c in ('\n', '$', '`', '\\')):
            return False
        words = []
        for token in [*lexer, ';']:
            if token in (';', '&&', '|'):
                if not words:
                    return False
                if words[0]=='git':
                    if words[1:] not in (['status'],['status','--short'],['status','-sb'],['diff'],['diff','--stat']):
                        return False
                elif words[0] not in ('cat','ls','pwd','head','tail','wc','grep','rg','echo','stat','which'):
                    return False
                if any(w.startswith(('--pre','--hostname-bin','--hyperlink-format')) for w in words):
                    return False
                words=[]
            elif token[0:1] in (';', '&', '|', '<', '>', '(', ')'):
                return False
            else:
                words.append(token)
        return True
    except ValueError:
        return False


def _ready(root,records,cfg,event,side,key,turn):
    """Rotate on a fresh request. Keep old trees for recovery."""
    folder=records/'.duets'/cfg['name']
    state=protect.load(folder,'session')
    phase=state['phase']
    kind=event['hook_event_name']
    if phase=='open':
        return True
    args=event.get('tool_input')
    command=args.get('command') if isinstance(args,dict) and event.get('tool_name')=='Bash' else None
    fresh=(kind=='UserPromptSubmit' or (kind=='PreToolUse' and turn
           and isinstance(command,str) and command and LOCAL not in command and _reading(command)))
    if phase=='failed' and not relay.checked(folder/'.duet-partial'):
        member=cfg['members'].get(side,{})
        if member.get('key')!=key or not turn:
            return False
        if member['status']=='working' and turn==member['turn']:
            return True
        if (fresh and turn!=member['turn']
                and cfg.get('reworks',0)<coordination.MAX_REWORK):
            cfg['reworks']=cfg.get('reworks',0)+1
            note(cfg,side,'working','검증 실패 후 재작업')
            return True
        return False
    if phase not in duet.ENDING or not fresh:
        return False
    if turn and any(member['turn']==turn and member['key']==key for member in cfg['members'].values()):
        return False
    name='always-'+secrets.token_hex(6)
    try:
        images=_carry(root,folder,cfg,phase)
        trees,ids,base=prepare(root,name,images,cfg['base'])
    except duet.ERRORS:
        return False
    cfg.setdefault('consentId',cfg['name'])
    cfg.update(name=name,trees=trees,ids=ids,base=base,members={},events=[],seq=0,updated=0,reworks=0)
    protect.save(records,cfg,MARK)
    protect.save(home(),dict(root=str(root),records=str(records.resolve()),name=name),relay.storage(root).name+'.project')
    return True


def peer_view(root, side, path=None):
    store = relay.storage(root)
    with autosave.locked(store):
        return coordination.view(root, read(relay.history(root, store)), side, path)


def _track(path):
    # Never store a hidden filename in the project record or its event stream.
    return (path if conflicts.display(path) != '[경로 숨김]' else
            ':' + backups.digest(os.fsencode(path)))


def _complete(tree,base,member):
    import duet_merge
    stamp,names = duet_merge._worker(tree,base)
    versions=member.get('versions',{})
    if all(versions.get(_track(n)) and versions[_track(n)]==fingerprint(tree,n) for n in names):
        member['stamp']=stamp
        member['review']=not names


FIRST_EDIT_GRACE = 15


def wait_for_first_edit(root, records, agent, key, event, turn):
    """Keep one editing host alive without holding the checkout lock.

    Only watch atomic metadata here. handle() revalidates membership and
    reads any shareable content under the lock, as on an ordinary Stop.
    """
    if (not turn or event.get('stop_hook_active') or event.get('error')
            or not (event.get('last_assistant_message') or '').strip()):
        return
    cfg = read(records)
    if not cfg or cfg['mode'] != 'parallel' or not cfg['share']:
        return
    side = ROLES[agent]
    other = peer.OTHER[side]
    member = cfg['members'].get(side)
    source = cfg['members'].get(other)
    if (not member or member['key'] != key or member['turn'] != coordination.turn_hash(turn)
            or member['status'] != 'working' or not member.get('edited') or member.get('continued')
            or not source or source['status'] != 'working' or source.get('edited')
            or not source['turn'] or time.time()-source['time'] >= 60
            or not coordination.session(root, cfg, side)):
        return
    deadline = time.monotonic() + FIRST_EDIT_GRACE
    while time.monotonic() < deadline:
        time.sleep(.15)
        current = read(records)
        if (not current or current['name'] != cfg['name'] or not current['share']
                or current['members'].get(side) != member):
            return
        partner = current['members'].get(other)
        if (not partner or partner['key'] != source['key'] or partner['turn'] != source['turn']
                or partner['status'] != 'working' or partner.get('edited')):
            return
    return source['turn']


def handle(root, records, agent, key, event, turn, *, expired_peer=None):
    """Return (consumed, prompt hint, warning). Called with the checkout lock, never grant permission."""
    cfg = read(records)
    kind = event['hook_event_name']
    side = ROLES[agent]
    pre = kind=='PreToolUse'
    post = kind=='PostToolUse'
    if not cfg or cfg['branch'] != live.branch_id(root):
        return False,'',''
    parallel = cfg['mode']=='parallel'
    if kind=='UserPromptSubmit' and not (event.get('prompt') or '').strip():
        return False,'',''
    turn = coordination.turn_hash(turn)
    if parallel and not _ready(root,records,cfg,event,side,key,turn):
        reason='ContextDuet · 이전 작업을 이어갈 수 없습니다. 대시보드의 검증 결과와 원본 변경 내역을 확인하세요.'
        if pre:
            guard.deny(reason)
        return pre or post,reason if kind=='UserPromptSubmit' else '', ''
    tree = Path(cfg['trees'][side]) if parallel else root
    hint = ''
    if parallel:
        hint = ('ContextDuet 독립 작업 모드입니다. 모든 파일을 다음 전용 폴더의 절대 경로로 읽고 편집하세요. '
                '원본 편집과 커밋은 금지됩니다. 정상 완료 시 검증 후 자동 병합됩니다. '+str(tree))
        if (tree.resolve()!=tree or not (tree/'.git').is_file()
                or live.worktree_id(tree)!=cfg['ids'][side]):
            raise ValueError('독립 작업 폴더가 변경되었습니다.')
    now = time.time()
    member = cfg['members'].get(side)
    if kind in ('Stop','StopFailure','Interrupt'):
        if (not member or member['key']!=key or member['turn']!=turn or member['status']!='working'):
            return False,'',''
        continued = member.get('continued', False)
        ok = (kind=='Stop' and (continued or not event.get('stop_hook_active')) and not event.get('error')
              and bool((event.get('last_assistant_message') or '').strip()))
        if parallel and ok:
            coordination.observe(cfg,side,event,note)
            if (turn and cfg['share'] and int(continued)<coordination.MAX_CONTINUATIONS
                    and (not continued or event.get('stop_hook_active'))):
                try:
                    late = coordination.deliver(root,cfg,side,note,stopping=True)
                except duet.ERRORS as exc:
                    autosave.diagnostic(records,kind,exc)
                else:
                    if late:
                        # Keep both the autosave draft and merge gate open for this turn.
                        member.update(continued=int(continued)+1,time=now)
                        note(cfg,side,'continued','종료 직전 새 자료 전달 · 작업 계속 요청')
                        protect.save(records,cfg,MARK)
                        reason = ('종료 직전에 새 자료가 도착했습니다. 원래 사용자 요청 범위에서만 '
                                  '필요한 변경을 마무리하고, 관련이 없으면 그대로 종료하세요. '
                                  + hint + late)
                        print(json.dumps(dict(decision='block',reason=reason),ensure_ascii=False),flush=True)
                        return True,'',''
        member.update(status='done' if ok else 'interrupted',time=now)
        if parallel and ok and turn:
            if expired_peer:
                member['expiredPeer'] = expired_peer
                note(cfg,side,'timeout','상대 첫 편집 대기 종료 · 뒤늦은 결정은 병합 전 확인')
            try:
                _complete(tree,cfg['base'],member)
            except duet.ERRORS as exc:
                autosave.diagnostic(records,kind,exc)
        status='응답 완료' if ok else '작업 중단'
        if member.get('review'):
            status='편집 취소 · 남은 변경 없음' if member.get('edited') else '검토 완료 · 변경 없음'
        note(cfg,side,member['status'],status)
        protect.save(records,cfg,MARK)
        return False,'',''
    if member and member['key']!=key and (member['status']=='working' and now-member['time']<1800
                                          or parallel and member.get('files')):
        if parallel and pre:
            guard.deny('같은 앱의 다른 대화가 작업 중입니다.')
        return parallel, '', ''
    if not member or member['key']!=key or member['turn']!=turn or member['status']!='working':
        if member and member['key']==key and member['turn']==turn and turn and (pre or post):
            if parallel and pre:
                guard.deny('종료된 요청입니다. 새 입력을 사용하세요.')
            return parallel,'',''
        previous = member or {}
        carry = member if parallel and member and member['key']==key else {}
        member = dict(key=key,turn=turn,status='working',time=now,files=carry.get('files',[]),
                      versions=carry.get('versions',{}),edited=False)
        if parallel:
            member['promptSeen'] = kind == 'UserPromptSubmit'
            member.update({k:carry[k] for k in ('delivered','acknowledged','seen') if k in carry})
            # The hold belongs to the round even if an idle chat is replaced.
            member['private'] = bool(previous.get('private'))
            if member['private']:
                member['privateReason'] = previous.get('privateReason', 'privacy')
        cfg['members'][side]=member
        note(cfg,side,'working','요청 처리 중')
    if parallel and kind == 'UserPromptSubmit':
        member['promptSeen'] = True
        reason = autosave.hidden_reason(event['prompt'])
        if reason:
            member.update(private=True, privateReason=reason)
    member['time']=now
    deny=''
    if pre or post:
        tool=event.get('tool_name','')
        try:
            names = _targets(event,tree)
        except (KeyError,TypeError,ValueError,shell_targets.Unresolved,shell_targets.script_targets.Isolate):
            names=[]
            if pre and parallel:
                deny='쓰기 경로를 확인할 수 없습니다. 편집 전용 도구를 사용하세요.'
        if parallel and pre and tool=='Bash':
            links=live.Links(relay.storage(root),agent,key,autosave.read,autosave.replace,root)
            if ((links.active() or {}).get('mode')=='strict' or
                    not _reading(event.get('tool_input',{}).get('command',''))):
                deny=hint+' 셸 실행은 단순 조회만 지원합니다. 전용 편집 도구를 사용하세요.'
        if parallel and pre and not names and tool in conflicts.TOOLS:
            deny='편집할 파일을 명시하세요.'
        for name in names:
            item=conflicts.identify(tree,event['cwd'],name)
            if not item or Path(item[2]).parts[0]==LOCAL:
                if parallel and pre:
                    deny=hint
                continue
            path=item[2]
            hidden=conflicts.display(path)=='[경로 숨김]'
            if hidden and (not parallel or relay.sensitive(path) or not snapshots.eligible(path)):
                continue
            label,public=('[경로 숨김]',None) if hidden else (path,path)
            if tool=='Read':
                note(cfg,side,'read','읽기 · '+label,public)
            elif pre:
                note(cfg,side,'edit','편집 요청 · '+label,public)
            elif not event.get('error') and not event.get('tool_error'):
                key_path=_track(path)
                if key_path not in member['files'] and len(member['files'])<256:
                    member['files'].append(key_path)
                if parallel and key_path in member['files']:
                    member['versions'][key_path]=fingerprint(tree,path)
                    member['edited']=True
                note(cfg,side,'change','변경 · '+label,public)
    warning = ''
    if parallel and cfg['share'] and (post or kind=='UserPromptSubmit'):
        if kind == 'UserPromptSubmit' or not member.get('privacyNotified'):
            warning = coordination.blocked_notice(cfg)
            if warning:
                member['privacyNotified'] = True
        coordination.observe(cfg,side,event,note)
        try:
            hint += coordination.deliver(root,cfg,side,note)
        except duet.ERRORS as exc:
            autosave.diagnostic(records,kind,exc)
    protect.save(records,cfg,MARK)
    if deny:
        guard.deny(deny)
        return True,'',''
    if parallel and post:
        live.output(kind,hint,warning)
    return parallel and (pre or post),hint,warning
