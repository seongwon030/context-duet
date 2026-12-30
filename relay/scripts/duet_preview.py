"""Opt-in local development servers. Never run a command received from the browser."""
from contextlib import contextmanager, ExitStack
import os
import signal
import socket
import subprocess
import time
import sys
import portable_service

VIEWS = ('root', 'codex', 'claude')
HOST = '127.0.0.1'


def origins(value):
    parts = value.split(',')
    if (len(parts) != 3 or any(not p.isascii() or not p.isdecimal() or len(p) > 5
                              or not 1024 <= int(p) <= 65535 for p in parts)
            or len(set(map(int, parts))) != 3):
        raise ValueError('원본, Codex, Claude 순서로 서로 다른 로컬 포트 3개를 지정하세요. 예) 5173,5174,5175')
    return {name: f'http://{HOST}:{int(port)}' for name, port in zip(VIEWS, parts)}


def reachable(url):
    try:
        with socket.create_connection((HOST, int(url.rsplit(':', 1)[1])), timeout=.2):
            return True
    except OSError:
        return False


class Previews:
    def __init__(self, urls, children=()):
        self.urls = urls
        self.children = children
        self.next_probe = time.monotonic() + 3
        self.connected = True

    def active(self):
        if self.children:
            return all(p.poll() is None for p in self.children)
        # A stopped port can later belong to a different project. Require explicit reattachment.
        if self.connected and time.monotonic() >= self.next_probe:
            self.next_probe = time.monotonic() + 3
            if not all(map(reachable, self.urls.values())):
                self.connected = False
        return self.connected


def attach(value):
    urls = origins(value)
    for url in urls.values():
        if not reachable(url):
            raise ValueError(f'개발 서버가 응답하지 않습니다. {url}')
    return Previews(urls)


def free_ports():
    with ExitStack() as stack:
        ports = []
        for _ in VIEWS:
            sock = stack.enter_context(socket.socket())
            sock.bind((HOST, 0))
            ports.append(sock.getsockname()[1])
        return ports


def command(tree, kind, port):
    if kind not in ('vite','next'):
        raise ValueError('지원하지 않는 개발 서버입니다.')
    flags = ['--host', HOST, '--strictPort'] if kind == 'vite' else ['dev','--webpack','--hostname',HOST]
    if sys.platform == 'win32':
        entry = 'vite/bin/vite.js' if kind == 'vite' else 'next/dist/bin/next'
        executable = [portable_service.executable('node'), str(tree/'node_modules'/entry)]
    else:
        executable = [str(tree/'node_modules'/'.bin'/kind)]
    return [*executable, *flags, '--port', str(port)]


def _check_cancel(cancel):
    if cancel is not None and cancel.is_set():
        raise ValueError('웹 미리보기 시작을 취소했습니다.')


def _install(tree, cancel):
    cmd = ['npm','ci','--ignore-scripts','--no-audit','--no-fund']
    if sys.platform == 'win32':
        cmd[0] = portable_service.executable('npm')
    child = portable_service.spawn(cmd, cwd=tree,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 300
        while child.poll() is None:
            _check_cancel(cancel)
            if time.monotonic() >= deadline:
                raise subprocess.TimeoutExpired(cmd, 300)
            time.sleep(.1)
        if child.returncode:
            raise subprocess.CalledProcessError(child.returncode, cmd)
    finally:
        if child.poll() is None:
            stop([child])


def prepare(tree, install, kind, *, cancel=None):
    _check_cancel(cancel)
    # npm ci deletes an existing node_modules directory. Never use it to refresh a tree.
    if install and not os.path.lexists(tree/'node_modules'):
        if not (tree/'package-lock.json').is_file():
            raise ValueError(f'package-lock.json이 없습니다. 각 폴더에 의존성을 설치하세요. {tree}')
        _install(tree, cancel)
    argv = command(tree, kind, 0)
    path, mode = (argv[1], os.R_OK) if sys.platform == 'win32' else (argv[0], os.X_OK)
    if not os.path.isfile(path) or not os.access(path, mode):
        raise ValueError(f'{kind} 실행 파일이 없습니다. 각 폴더에 의존성을 준비하고 같은 세션을 다시 여세요. {tree}')


def stop(children):
    if sys.platform == 'win32':
        for child in children:
            if child.poll() is None:
                child.kill()
        for child in children:
            child.wait(timeout=5)
        return
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for child in children:
            # Reap exited leaders before attempting a second group signal on macOS.
            if child.poll() is not None:
                continue
            try:
                os.killpg(child.pid, sig)
            except ProcessLookupError:
                pass
        if sig == signal.SIGTERM:
            time.sleep(.5)
    for child in children:
        child.wait(timeout=5)


@contextmanager
def launch(session, kind, install=False, *, existing=None, cancel=None):
    trees = {'root':session.root, **session.trees}
    urls = dict(existing or {})
    missing = [side for side in trees if side not in urls]
    for side in missing:
        session.check_trees()
        prepare(trees[side], install, kind, cancel=cancel)
    ports = dict(zip(missing, free_ports()))
    urls.update({side: f'http://{HOST}:{port}' for side, port in ports.items()})
    children = []
    group = Previews(urls, children)
    try:
        for side, port in ports.items():
            session.check_trees()
            _check_cancel(cancel)
            tree = trees[side]
            children.append(portable_service.spawn(
                command(tree, kind, port), cwd=tree,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                env=dict(os.environ, NEXT_TELEMETRY_DISABLED='1', BROWSER='none')))
        deadline = time.monotonic()+60
        while group.active() and time.monotonic() < deadline:
            _check_cancel(cancel)
            if all(map(reachable,group.urls.values())):
                yield group
                return
            time.sleep(.2)
        raise ValueError('개발 서버 시작 실패. 실행 로그와 포트, 개발용 의존성을 확인하세요.')
    finally:
        stop(children)
