"""User login, authenticated project list and owned process groups."""
import http.server
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import threading
import time


def _run_job():
    """Place this wrapper in a kill-on-close job before launching any child."""
    import ctypes as c
    from ctypes import wintypes as w

    class Basic(c.Structure):
        _fields_ = [('user', c.c_int64), ('job', c.c_int64), ('flags', w.DWORD),
                    ('min', c.c_size_t), ('max', c.c_size_t), ('limit', w.DWORD),
                    ('affinity', c.c_size_t), ('priority', w.DWORD), ('scheduling', w.DWORD)]

    class Extended(c.Structure):
        _fields_ = [('basic', Basic), ('io', c.c_uint64 * 6), ('memory', c.c_size_t * 4)]

    kernel = c.WinDLL('kernel32', use_last_error=True)
    kernel.CreateJobObjectW.restype = w.HANDLE
    job = w.HANDLE(kernel.CreateJobObjectW(None, None))
    limits = Extended()
    limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not (job and kernel.SetInformationJobObject(job, 9, c.byref(limits), c.sizeof(limits))
            and kernel.AssignProcessToJobObject(job, w.HANDLE(-1))):
        raise c.WinError(c.get_last_error())
    # This process owns the only handle. Exit or TerminateProcess closes the job.
    return subprocess.call(sys.argv[1:])


if __name__ == '__main__':
    sys.exit(_run_job())


import duet_server
import relay


def spawn(command, **kwargs):
    if sys.platform == 'win32':
        command = [sys.executable, '-I', '-S', '-B', str(Path(__file__).resolve()), *command]
        return subprocess.Popen(command, creationflags=subprocess.CREATE_NO_WINDOW, **kwargs)
    return subprocess.Popen(command, start_new_session=True, **kwargs)


def executable(name):
    """Resolve global Windows CLIs without searching the checkout or npm project shims."""
    for part in os.get_exec_path():
        folder = Path(part)
        if not folder.is_absolute() or 'node_modules' in (p.lower() for p in folder.parts):
            continue
        for suffix in ('.exe', '.cmd'):
            binary = folder/(name + suffix)
            if binary.is_file():
                return str(binary)
    raise FileNotFoundError(name)


def desktop(command, remove):
    import autosave
    base = Path(os.environ.get('XDG_CONFIG_HOME', ''))
    folder = (base if base.is_absolute() else Path.home()/'.config')/'autostart'
    path = folder/'contextduet.desktop'

    def quote(value):
        if any(ord(x)<32 for x in value):
            raise ValueError('로그인 경로를 확인하세요.')
        escaped = re.sub(r'(["\x60$\\])', r'\\\1', value).replace('\\', '\\\\').replace('%','%%')
        return '"' + escaped + '"'

    content = ('[Desktop Entry]\nType=Application\nName=ContextDuet\nTerminal=false\nExec='
               + ' '.join(map(quote, command)) + '\n')
    if relay.checked(path):
        if path.read_text(encoding='utf8') != content:
            raise ValueError('같은 이름의 다른 로그인 항목을 보존했습니다.')
        if remove:
            path.unlink()
    elif not remove:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        autosave.replace(path, content)


def windows(command, remove):
    import winreg
    line = subprocess.list2cmdline(command)
    if len(line) > 260:
        raise ValueError('Windows 로그인 항목 경로가 너무 깁니다.')
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER,
            r'Software\Microsoft\Windows\CurrentVersion\Run', 0,
            winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE) as key:
        try:
            old = winreg.QueryValueEx(key, 'ContextDuet')
        except FileNotFoundError:
            if not remove:
                winreg.SetValueEx(key, 'ContextDuet', 0, winreg.REG_SZ, line)
            return
        if old != (line, winreg.REG_SZ):
            raise ValueError('같은 이름의 다른 로그인 항목을 보존했습니다.')
        if remove:
            winreg.DeleteValue(key, 'ContextDuet')


def running(folder):
    import portable_fs
    try:
        fd = portable_fs.lock_folder(folder, blocking=False)
    except BlockingIOError:
        return True
    os.close(fd)
    return False


def url(folder):
    path = folder/'status.url'
    if running(folder) and relay.checked(path):
        value = path.read_text(encoding='ascii')
        if re.fullmatch(r'http://127\.0\.0\.1:\d{1,5}/#[\w-]{43}', value):
            return value
    return ''


def stop(folder):
    import autosave
    if running(folder):
        autosave.replace(folder/'stop', 'stop')
        for _ in range(150):
            if not running(folder):
                return
            time.sleep(.1)
        raise ValueError('서비스 종료를 기다린 뒤 다시 확인하세요.')


def login(folder, script, remove=False):
    win = sys.platform == 'win32'
    python = Path(sys.executable)
    if win and python.with_name('pythonw.exe').is_file():
        python = python.with_name('pythonw.exe')
    command = [str(python), '-I', '-S', '-B', str(script)]
    (windows if win else desktop)(command, remove)
    if remove:
        stop(folder)
        return
    status = folder/'status.url'
    if url(folder):
        if status.stat().st_mtime_ns >= max(p.stat().st_mtime_ns for p in script.parent.glob('*.py')):
            return
        stop(folder)
    if not running(folder):
        options = dict(creationflags=subprocess.CREATE_NO_WINDOW) if win else dict(start_new_session=True)
        env = {k:v for k,v in os.environ.items() if not k.upper().startswith(('GIT_', 'NPM_','NODE_'))}
        env['PATH'] = os.pathsep.join(p for p in os.get_exec_path() if os.path.isabs(p)
                                     and 'node_modules' not in (s.lower() for s in Path(p).parts))
        subprocess.Popen(command, cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, env=env, **options)
    for _ in range(100):
        if url(folder):
            return
        time.sleep(.1)
    raise ValueError('사용자 서비스를 시작하지 못했습니다. 로그인 설정을 확인하세요.')


HTML = """<!doctype html><html lang="ko"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ContextDuet · 프로젝트</title><link rel="stylesheet" href="/status.css">
<main><h1>ContextDuet</h1><section aria-live="polite">프로젝트 확인 중…</section></main>
<script src="/status.js"></script></html>"""
CSS = """body{font:1rem/1.6 system-ui;color:#192639;background:#f2f5f8;margin:0}
main{max-width:38rem;margin:auto;padding:1.4rem}h1{font-size:1.5rem}
article{overflow-wrap:anywhere;background:white;margin:.8rem 0;padding:1.2rem;border-radius:1rem}
a{color:#0059ad}p{margin:.4rem 0}"""
JS = r"""const token=location.hash.slice(1), section=document.querySelector("section");
let last;
async function refresh(){
  try {
    const response=await fetch("/projects",{headers:{Authorization:"Bearer "+token}});
    if(!response.ok) throw Error();
    const projects=await response.json(), state=JSON.stringify(projects);
    if(state!==last){
      last=state;
      section.textContent=projects.length?"":"연결된 프로젝트가 없습니다. Git 폴더에서 setup을 실행하세요.";
      for(const p of projects){
        const card=document.createElement("article");
        const add=(tag,text)=>{const e=document.createElement(tag);e.textContent=text;card.append(e);return e};
        add("strong",[p.project,p.branch].filter(Boolean).join(" · "));
        add("p",p.phase+" · Codex "+p.codex+" · Claude "+p.claude);
        if(/^http:\/\/127\.0\.0\.1:\d+\/#[\w-]{43}$/.test(p.url)){
          add("a","대시보드 열기").href=p.url;
          if(p.preview) add("a"," · 미리보기").href=p.url.replace("/#","/?preview=1#");
        }
        section.append(card);
      }
    }
  } catch { last=null; section.textContent="always menu 명령으로 새 상태 링크를 확인하세요."; }
  setTimeout(refresh,2500);
}
refresh();"""


class Handler(duet_server.Handler):
    def do_GET(self):
        assets = {'/': (HTML, 'text/html'), '/status.css': (CSS, 'text/css'),
                  '/status.js': (JS, 'text/javascript')}
        if self._allow(self.path not in assets):
            if self.path in assets:
                self._body(*assets[self.path])
            elif self.path == '/projects':
                self._json(self.server.projects)
            else:
                self._json({}, 404)

    def do_POST(self):
        self._json({}, 405)


class Status(http.server.ThreadingHTTPServer):
    previews = None

    def __init__(self):
        super().__init__(('127.0.0.1', 0), Handler)
        self.host = '127.0.0.1:' + str(self.server_port)
        self.token = secrets.token_urlsafe(32)
        self.projects = []
        self.url = 'http://' + self.host + '/#' + self.token
        threading.Thread(target=self.serve_forever, daemon=True).start()
