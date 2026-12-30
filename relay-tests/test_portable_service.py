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
        result = subprocess.run([sys.executable, '-I', '-S', '-B', str(SCRIPTS/'always_setup.py'), 'menu'],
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
