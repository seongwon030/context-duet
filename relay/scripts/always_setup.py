"""Manage the per-user menu and this checkout's explicit Always On consent."""
import argparse
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time

if __name__ == '__main__':
    sys.path.insert(0,str(Path(__file__).resolve().parent))

import always
import autosave
import duet
import relay
import portable_service
import webcheck

LABEL = 'io.github.seongwon030.contextduet'
BASE = Path(__file__).resolve().parent
DOMAIN = f'gui/{os.getuid()}' if hasattr(os, 'getuid') else None

def definition():
    bins = []
    # Node may be installed via Homebrew and Codex via a version manager.
    here = Path.cwd()
    root = next((p for p in (here, *here.parents) if (p/'.git').exists()), None)
    tools = ('node','npm','codex')
    search = []
    for directory in os.get_exec_path():
        path = Path(directory)
        if not path.is_absolute() or 'node_modules' in path.parts:
            continue
        try:
            folder = path.resolve()
            if folder == here or 'node_modules' in folder.parts:
                continue
            # The login service reuses these directories for every project.
            if root and (folder.is_relative_to(root) or path.is_relative_to(root)
                         or any((folder/tool).resolve().is_relative_to(root) for tool in tools)):
                continue
            search.append(str(folder))
        except (OSError, RuntimeError):
            continue
    for binary in tools:
        exe = shutil.which(binary, path=os.pathsep.join(search))
        if exe:
            bins.append(str(Path(exe).parent))
    path = os.pathsep.join(dict.fromkeys(bins+['/usr/bin','/bin','/usr/sbin','/sbin']))
    return dict(Label=LABEL,RunAtLoad=True,KeepAlive=True,ThrottleInterval=10,
                LimitLoadToSessionType='Aqua',EnvironmentVariables=dict(PATH=path),
                ProgramArguments=[sys.executable,'-I','-S','-B',str(BASE/'always_service.py')])


def job(*args):
    return subprocess.run(['/bin/launchctl',*args],capture_output=True,timeout=20).returncode==0


def bootstrap(path):
    # launchd may still be retiring the old process after bootout returns.
    for delay in (0, .15, .35, .75, 1.5, 2.5):
        time.sleep(delay)
        if job('bootstrap',DOMAIN,str(path)):
            return
    raise ValueError('macOS 사용자 로그인 항목을 시작할 수 없습니다.')


def login(remove=False):
    folder=always.home()
    path=Path.home()/'Library'/'LaunchAgents'/(LABEL+'.plist')
    path.parent.mkdir(exist_ok=True)
    target=DOMAIN+'/'+LABEL
    existing=relay.checked(path)
    cfg=definition()
    if existing:
        old=plistlib.loads(path.read_bytes())
        if old.get('Label')!=LABEL or old.get('ProgramArguments',[])[-1:]!=cfg['ProgramArguments'][-1:]:
            raise ValueError('같은 이름의 다른 로그인 항목을 보존했습니다.')
    if remove:
        if existing:
            if job('print',target) and not job('bootout',target):
                raise ValueError('로그인 항목을 중지하지 못했습니다.')
            path.unlink()
        return
    binary=folder/'ContextDuet'
    source=BASE.parent/'mac'/'Menu.swift'
    build=not binary.exists() or binary.stat().st_mtime<source.stat().st_mtime
    newest_module=max(p.stat().st_mtime_ns for p in BASE.glob('*.py'))
    if build:
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            dest=Path(tmp)/binary.name
            subprocess.run(['/usr/bin/swiftc',str(source),'-o',str(dest)],check=True,timeout=120)
            dest.chmod(0o700)
            os.replace(dest,binary)
    running=job('print',target)
    if existing and old==cfg and running and not build and path.stat().st_mtime_ns>=newest_module:
        return
    if running and (not existing or not job('bootout',target)):
        raise ValueError('기존 메뉴바 서비스를 확인하세요.')
    autosave.replace(path,plistlib.dumps(cfg).decode())
    started = time.time()
    bootstrap(path)
    for _ in range(80):
        if (folder/'menu.json').exists() and (folder/'menu.json').stat().st_mtime>=started:
            return
        time.sleep(.1)
    raise ValueError('로그인 서비스 상태와 macOS 백그라운드 권한을 확인하세요.')


def manage(remove=False):
    if sys.platform == 'darwin':
        login(remove)
    else:
        portable_service.login(always.home(), BASE/'always_service.py', remove)


def show_menu():
    link = portable_service.url(always.home())
    print('ContextDuet ·', link or '서비스 중지 · always menu-on 명령으로 시작하세요.')


def preflight(root, web, install, share):
    if install and web not in ('auto', 'vite', 'next'):
        raise ValueError('--web-install requires --web auto, vite or next')
    store = relay.storage(root)
    records = relay.history(root, store)
    branch, prior = always.registration(root, store, records, 'parallel', web, install, share)
    if not prior:
        try:
            always.git(root, 'rev-parse', '--verify', 'HEAD^{commit}')
        except subprocess.CalledProcessError as exc:
            raise ValueError('Git 커밋이 하나 이상 필요합니다. Commit your project before start.') from exc
        duet.clean(root)
    return always.live.worktree_id(root) + branch


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['peer','setup','status','off','menu','menu-on','menu-off'])
    parser.add_argument('--expected',help=argparse.SUPPRESS)
    parser.add_argument('--parallel',action='store_true',help='Separate editor worktrees and publish after both normal Stops')
    parser.add_argument('--web',choices=['detect','off','auto','vite','next'],default='detect')
    parser.add_argument('--web-install',action='store_true',help='Allow npm ci --ignore-scripts for missing dependencies')
    parser.add_argument('--no-share',action='store_true',help='Do not enable Live excerpts')
    parser.add_argument('--side',choices=['codex','claude'],help='Reader of the other app’s edits')
    parser.add_argument('--path',help='Exact relative file path for a full read')
    args=parser.parse_args()
    if args.command in ('menu','menu-on','menu-off'):
        if args.command != 'menu':
            manage(args.command=='menu-off')
        if args.command != 'menu-off':
            show_menu()
        return
    root=relay.repository()
    if args.command=='peer':
        if not args.side:
            parser.error('peer requires --side codex or claude')
        print(json.dumps(always.peer_view(root,args.side,args.path),ensure_ascii=False))
        return
    if args.command=='off':
        always.disable(root)
        print('Always On OFF · 기존 작업 폴더와 기록은 유지합니다.')
        return
    if args.command=='setup':
        if args.web_install and args.web not in ('auto','vite','next'):
            parser.error('--web-install requires --web auto, vite or next')
        if args.expected and args.expected != preflight(root,args.web,args.web_install,not args.no_share):
            raise ValueError('작업 폴더 또는 브랜치가 변경되었습니다. start를 다시 실행하세요.')
        manage()
        cfg=always.enable(root,'parallel' if args.parallel else 'shared',args.web,args.web_install,not args.no_share,expected=args.expected)
    else:
        cfg=always.read(relay.history(root,relay.storage(root)))
    if not cfg:
        print('Always On OFF')
        return
    warning = always.coordination.blocked_notice(cfg)
    sharing = 'blocked' if warning else ('on' if cfg['share'] else 'unchanged')
    if sharing == 'on':
        store = relay.storage(root)
        links = always.live.Links(store, 'codex', '', autosave.read, autosave.replace, root)
        if not links.project or links.branch != cfg['branch'] or not autosave.enabled(relay.history(root, store)):
            sharing = 'off'
    print('ContextDuet 8.1.3 ·',cfg['mode'],'· web',cfg['web'],'· Live', sharing)
    print(warning or '등록 브랜치에서 두 앱의 일반 대화를 시작하세요.')
    if sys.platform == 'darwin':
        print('macOS 메뉴바에서 상태를 볼 수 있습니다.')
    else:
        show_menu()
        if sys.platform == 'win32' and cfg['web']=='detect':
            print('Windows에서 미리보기를 시작하려면 --web auto, vite 또는 next를 선택하세요.')
    if cfg['mode']=='parallel':
        if warning:
            return
        notice = webcheck.dependency_notice(root)
        if notice:
            print(notice)
        print('각 앱의 독립 편집이 끝나면 검증 후 자동 반영합니다. 원본과 다른 폴더에 직접 쓰지 마세요.')

if __name__=='__main__':
    try:
        main()
    except duet.ERRORS as exc:
        sys.exit('ContextDuet · '+str(exc))
