"""Discover same-checkout development servers. Only explicit modes start processes."""
from contextlib import contextmanager
import http.client
import json
import os
import subprocess
import sys
import shutil
import time

import duet_preview as web


def _framework(root):
    manifest = root/'package.json'
    if not manifest.is_file() or manifest.is_symlink():
        return None
    try:
        data = json.loads(manifest.read_text(encoding='utf8'))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    deps = set()
    for section in ('devDependencies', 'dependencies'):
        if isinstance(data.get(section), dict):
            deps.update(data[section])
    # Next apps can also include Vite for tests or Storybook.
    return next((kind for kind in ('next', 'vite') if kind in deps), None)


def _lsof(*args):
    """Return same-user PID/name pairs. Keep process information local and ephemeral."""
    binary = '/usr/sbin/lsof' if sys.platform == 'darwin' else shutil.which('lsof')
    if not binary or sys.platform == 'win32':
        return
    try:
        result = subprocess.run(
            [binary, '-nP', '-a', '-u', str(os.getuid()), '-F0pn', *args],
            capture_output=True, timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        return
    pid = None
    for field in result.stdout.split(b'\0'):
        field = field.lstrip(b'\n')
        if field.startswith(b'p') and field[1:].isdigit():
            pid = field[1:].decode()
        elif pid and field.startswith(b'n'):
            yield pid, os.fsdecode(field[1:])


def _listeners():
    sockets = [(pid, name) for pid, name in _lsof('-iTCP@127.0.0.1', '-sTCP:LISTEN')
               if name.startswith(web.HOST + ':') and name.split(':')[1].isdigit()]
    if not sockets:
        return set()
    pids = ','.join({pid for pid, _ in sockets})
    cwd = dict(_lsof('-p', pids, '-d', 'cwd'))
    return {(cwd[pid], pid, int(name.split(':')[1])) for pid, name in sockets if pid in cwd}


def _matches(port, kind):
    # Probe only dev assets. Loading / could trigger a slow first compilation.
    connection = http.client.HTTPConnection(web.HOST, port, timeout=3)
    try:
        if kind == 'vite':
            connection.request('HEAD', '/@vite/client')
            response = connection.getresponse()
            return response.status == 200 and response.headers.get_content_type() in (
                'text/javascript', 'application/javascript')
        connection.request('GET', '/_next/static/development/_devPagesManifest.json')
        with connection.getresponse() as response:
            if response.status != 200 or response.headers.get_content_type() != 'application/json':
                return False
            data = json.loads(response.read(65536))
            return isinstance(data, dict) and isinstance(data.get('pages'), list)
    except (OSError, http.client.HTTPException, ValueError, RecursionError):
        return False
    finally:
        connection.close()


class _Observed(web.Previews):
    """An attached port must still belong to the same process and checkout."""
    def __init__(self, urls, children, attached):
        super().__init__(urls, children)
        self.attached = set(attached)
        # Preparing siblings can take minutes. Validate again on the first read.
        self.next_probe = 0

    def active(self):
        if self.connected and time.monotonic() >= self.next_probe:
            self.next_probe = time.monotonic() + 3
            self.connected = self.attached <= _listeners()
        return self.connected and all(child.poll() is None for child in self.children)


@contextmanager
def open_views(session, mode='detect', install=False, *, cancel=None):
    if mode not in ('off', 'detect', 'auto', 'vite', 'next'):
        raise ValueError('지원하지 않는 웹 미리보기 모드입니다.')
    if mode == 'off':
        yield None
        return
    session.check_trees()
    kind = mode if mode in ('vite', 'next') else _framework(session.root)
    if not kind:
        yield None
        return

    trees = {'root': session.root, **session.trees}
    listeners = sorted(_listeners())
    attached = {}
    for side, tree in trees.items():
        for entry in listeners:
            cwd, _, port = entry
            if cwd == str(tree.resolve()) and 1024 <= port <= 65535 and _matches(port, kind):
                attached[side] = entry
                break

    if mode == 'detect' and len(attached) < len(trees):
        attached = {'root': attached['root']} if 'root' in attached else {}
    urls = {side: f'http://{web.HOST}:{port}' for side, (_, _, port) in attached.items()}
    if mode == 'detect' or len(attached) == len(trees):
        yield _Observed(urls, (), attached.values()) if urls else None
        return
    with web.launch(session, kind, install, existing=urls, cancel=cancel) as group:
        yield _Observed(group.urls, group.children, attached.values()) if urls else group
