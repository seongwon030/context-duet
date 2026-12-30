"""Portable service lifecycle, with no writes to a real login profile."""
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'relay/scripts'
sys.path.insert(0, str(SCRIPTS))
import duet_preview


class Portable(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / '한글 이름'
        self.root.mkdir()

    def test_headless_menu_outside_repository(self):
        result = subprocess.run([sys.executable, '-I', '-S', '-B', '-X', 'utf8', str(SCRIPTS/'always_setup.py'), 'menu'],
                                env=dict(os.environ, HOME=str(self.root), USERPROFILE=str(self.root)),
                                cwd=self.root, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b'menu-on', result.stdout)

    def test_windows_uses_node_entry_instead_of_unquoted_batch_script(self):
        (self.root/'node.exe').touch()
        for framework, entry in [('vite', 'vite/bin/vite.js'), ('next', 'next/dist/bin/next')]:
            binary = self.root/'node_modules'/entry
            binary.parent.mkdir(parents=True)
            binary.touch()
            with patch.object(sys, 'platform', 'win32'), patch.dict(os.environ, PATH=str(self.root)):
                cmd = duet_preview.command(self.root, framework, 1234)
                self.assertEqual(Path(cmd[1]), binary)
                self.assertIn('127.0.0.1', cmd)
                duet_preview.prepare(self.root, False, framework)

    def test_windows_git_and_node_only_use_absolute_executables(self):
        import portable_fs
        import reconcile
        import repo_state
        import safety
        import structured
        shims = self.root/'node_modules'/'.bin'
        tools = self.root/'Program Files'
        shims.mkdir(parents=True)
        tools.mkdir()
        for name in ('git', 'node'):
            (shims/(name+'.exe')).touch()
            (self.root/(name+'.cmd')).touch()
            (tools/(name+'.exe')).touch()
        paths = os.pathsep.join(['.', str(shims), str(self.root), str(tools)])
        with patch.dict(os.environ, PATH=paths), patch.object(sys, 'platform', 'win32'), \
                patch.object(portable_fs, 'os', wraps=os) as host:
            host.name = 'nt'
            git = str(tools/'git.exe')
            node = str(tools/'node.exe')
            self.assertEqual(repo_state.git_command(self.root)[0], git)
            self.assertEqual(duet_preview.command(self.root, 'vite', 1234)[0], node)
            # Inspect the actual process arguments without launching Windows binaries.
            with patch('subprocess.run', return_value=subprocess.CompletedProcess([], 0, b'{}')) as run:
                safety.merge(b'base', b'left', b'right')
                reconcile.regions(b'base', b'left', b'right')
                structured.validate('file.json', b'{}')
                self.assertEqual([call.args[0][0] for call in run.call_args_list], [git, git, node])
            (tools/'git.exe').unlink()
            with self.assertRaises(FileNotFoundError):
                repo_state.git_command(self.root)

    def test_windows_login_handles_only_its_own_registry_entry(self):
        import portable_service as service
        from contextlib import nullcontext
        from types import SimpleNamespace
        values = {}
        def get(key, name):
            if name not in key:
                raise FileNotFoundError
            return key[name]
        def create(user, path, reserved, access):
            self.assertEqual(user, 'HKCU')
            self.assertEqual(path, r'Software\Microsoft\Windows\CurrentVersion\Run')
            return nullcontext(values)
        registry = SimpleNamespace(HKEY_CURRENT_USER='HKCU', REG_SZ=1, KEY_SET_VALUE=2, KEY_QUERY_VALUE=1,
            CreateKeyEx=create, QueryValueEx=get, DeleteValue=dict.__delitem__,
            SetValueEx=lambda key, name, _, kind, data: key.update({name:(data,kind)}))
        command = ['pythonw.exe', '-I', str(self.root/'always_service.py')]
        with patch.dict(sys.modules, winreg=registry):
            service.windows(command, False)
            self.assertEqual(values['ContextDuet'], ('pythonw.exe -I "'+command[-1]+'"',1))
            service.windows(command, True)
            self.assertEqual(values, {})
            values['ContextDuet']=('other.exe',1)
            with self.assertRaises(ValueError):
                service.windows(command, True)
            self.assertEqual(values['ContextDuet'], ('other.exe',1))

    @unittest.skipIf(sys.platform == 'win32', 'POSIX desktop entry')
    def test_desktop_startup_preserves_other_jobs_and_quotes_path(self):
        import portable_service as service
        path = self.root/'autostart'/'contextduet.desktop'
        with patch.dict(os.environ, XDG_CONFIG_HOME=str(self.root)):
            service.desktop(['python3', '-I', str(self.root/'test%file.py')], False)
            self.assertIn('"'+str(self.root/'test%%file.py')+'"', path.read_text(encoding='utf8'))
            path.write_text('[Desktop Entry]\nExec=other\n')
            for remove in (True, False):
                with self.assertRaises(ValueError):
                    service.desktop(['python3', 'test.py'], remove)
                self.assertIn('Exec=other', path.read_text())

    @unittest.skipIf(sys.platform == 'win32', 'temporary XDG profile only')
    def test_repeated_login_keeps_url_then_unregisters(self):
        import portable_service as service
        import always
        script = SCRIPTS/'always_service.py'
        with patch.dict(os.environ, HOME=str(self.root), XDG_CONFIG_HOME=str(self.root)):
            folder = always.home()
            try:
                service.login(folder, script)
                first = service.url(folder)
                self.assertTrue(first)
                service.login(folder, script)
                self.assertEqual(service.url(folder), first)
            finally:
                service.login(folder, script, remove=True)
            self.assertFalse(service.url(folder))
            self.assertFalse((self.root/'autostart'/'contextduet.desktop').exists())

    def test_status_is_private_and_shutdown_releases_singleton(self):
        import portable_service as service
        import always
        with patch.dict(os.environ, HOME=str(self.root), USERPROFILE=str(self.root)):
            folder = always.home()
            with subprocess.Popen([sys.executable, '-I', '-S', '-B', str(SCRIPTS/'always_service.py')],
                                  cwd=self.root) as child:
                try:
                    deadline = time.monotonic() + 10
                    while not service.url(folder) and time.monotonic() < deadline and child.poll() is None:
                        time.sleep(.1)
                    host, token = service.url(folder).removeprefix('http://').split('/#')
                    self.assertTrue(host.startswith('127.0.0.1:'))
                    for path, headers, status in [
                            ('/', {}, 200), ('/projects', {}, 403),
                            ('/projects', {'Origin':'https://other.test','Authorization':'Bearer '+token}, 403),
                            ('/projects', {'Authorization':'Bearer '+token}, 200)]:
                        conn = http.client.HTTPConnection(host, timeout=3)
                        conn.request('GET', path, headers=headers)
                        response = conn.getresponse()
                        data = response.read()
                        conn.close()
                        self.assertEqual(response.status, status)
                        self.assertNotIn(token.encode(), data)
                        if path == '/projects' and status == 200:
                            self.assertEqual(json.loads(data), [])
                    service.stop(folder)
                    self.assertEqual(child.wait(timeout=5), 0)
                    self.assertFalse(service.url(folder))
                finally:
                    if child.poll() is None:
                        child.terminate()

    @unittest.skipUnless(sys.platform == 'win32', 'requires native Windows jobs')
    def test_job_forwards_private_stdio(self):
        import portable_service as service
        child = service.spawn([sys.executable,'-c','import sys;sys.stdout.buffer.write(sys.stdin.buffer.read())'],
                              cwd=self.root, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        data = '한글 요청'.encode()
        self.assertEqual(child.communicate(data, timeout=5)[0], data)

    @unittest.skipUnless(sys.platform == 'win32', 'requires native Windows jobs')
    def test_exit_cleans_up_grandchild(self):
        import portable_service as service
        script = ('import subprocess,sys; subprocess.Popen([sys.executable,"-c",'
                  '"import time,pathlib;time.sleep(.8);pathlib.Path(\'late\').touch()"])')
        child = service.spawn([sys.executable, '-c', script], cwd=self.root)
        self.assertEqual(child.wait(timeout=8), 0)
        time.sleep(1)
        self.assertFalse((self.root/'late').exists())
