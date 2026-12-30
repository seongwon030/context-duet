"""Run the GUI smoke test explicitly in a logged-in macOS session."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'relay/mac/Menu.swift'


@unittest.skipUnless(sys.platform == 'darwin' and shutil.which('swiftc'), 'requires Swift on macOS')
class MenuTests(unittest.TestCase):
    def test_private_snapshot_and_local_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            main = path / 'main.swift'
            self.assertTrue(SOURCE.is_file(), 'Missing menu app')
            main.write_text(SOURCE.read_text() + '\n' + Path(__file__).with_name('menu.swift').read_text())
            subprocess.run(['swiftc', '-module-cache-path', path / 'cache', '-D', 'MENU_TEST',
                            main, '-o', path / 'test'], check=True)
            subprocess.run([path / 'test', path / 'state.json'], check=True, timeout=10)

    @unittest.skipUnless(os.getenv('CONTEXTDUET_TEST_MENU') == '1', 'opt-in, opens a status menu')
    def test_real_status_item(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            binary, state, probe = folder / 'Menu', folder / 'state', folder / 'probe'
            subprocess.run(['swiftc', '-module-cache-path', folder / 'cache', SOURCE,
                            '-o', binary], check=True)
            token = 'a' * 43
            project = dict(project='booking', branch='main', phase='작업 중',
                           codex='편집 중', claude='대기', preview=True,
                           url='http://127.0.0.1:50001/#' + token)
            state.touch(mode=0o600)
            state.write_text(json.dumps({'projects': [project]}))
            with subprocess.Popen([binary, state, '--probe', probe, '--open-menu'],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE) as app:
                try:
                    for _ in range(100):
                        if probe.exists() and json.loads(probe.read_text())['open']:
                            break
                        if app.poll() is not None:
                            self.fail('Status item exited before opening')
                        time.sleep(0.1)
                    else:
                        self.fail('No open menu observed')
                    info = json.loads(probe.read_text())
                    self.assertTrue(info['visible'])
                    self.assertGreater(info['frame']['width'], 0)
                    self.assertGreater(info['frame']['height'], 0)
                    for label in ['booking', 'main', '작업 중', 'Codex', '편집 중',
                                  'Claude', '대기', '대시보드', '웹 미리보기']:
                        self.assertIn(label, ' '.join(info['titles']))
                    self.assertEqual(probe.stat().st_mode & 0o777, 0o600)
                    self.assertNotIn(token, probe.read_text())
                    self.assertNotIn('127.0.0.1', probe.read_text())

                    # An open menu must not keep showing a vanished project's links.
                    state.unlink()
                    for _ in range(32):
                        current = json.loads(probe.read_text())
                        if not current['open'] and 'booking' not in ' '.join(current['titles']):
                            break
                        time.sleep(0.1)
                    else:
                        self.fail('Stale menu remained open after state was removed')
                    self.assertNotIn('대시보드', ' '.join(current['titles']))
                    state.touch(mode=0o600)
                    state.write_text('{"projects": []}')
                    for _ in range(40):
                        if 'setup' in probe.read_text():
                            break
                        time.sleep(0.1)
                    else:
                        self.fail('Missing setup help after the supervisor recovered')
                    project.update(url='', preview=False, branch='', phase='대화 대기')
                    state.write_text(json.dumps({'projects': [project]}))
                    for _ in range(40):
                        titles = ' '.join(json.loads(probe.read_text())['titles'])
                        if '대화 대기' in titles:
                            break
                        time.sleep(0.1)
                    else:
                        self.fail('Missing idle project')
                    self.assertNotIn('브랜치', titles)
                    self.assertNotIn('미리보기 열기', titles)
                    self.assertNotIn('대시보드 열기', titles)
                finally:
                    app.terminate()
                    out, err = app.communicate(timeout=5)
                    self.assertNotIn(token.encode(), out + err)
