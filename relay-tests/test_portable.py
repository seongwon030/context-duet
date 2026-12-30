"""Exercise the package entry point and both hooks in a disposable user profile."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Portable(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve() / '임시 사용자'
        self.repo = self.home / 'store project'
        self.repo.mkdir(parents=True)
        self.env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home),
                        GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')
        for name in ('CODEX_HOME', 'CLAUDE_CONFIG_DIR', 'PYTHONPATH', 'NODE_PATH'):
            self.env.pop(name, None)
        subprocess.run(['git', 'init', '-q', '-b', 'main'], cwd=self.repo, check=True, env=self.env)

    def call(self, *args, body=''):
        proc = subprocess.run(['node', ROOT/'cli.cjs', *args], cwd=self.repo, input=body,
                              env=self.env, encoding='utf8', capture_output=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout

    def test_native_launcher(self):
        pkg = json.loads((ROOT/'package.json').read_bytes())
        self.assertEqual(set(pkg['os']), {'win32','linux','darwin'})
        self.assertEqual(pkg['bin']['context-duet'], 'cli.cjs')
        self.assertIn('hooks.json', self.call('preview'))
        self.assertFalse((self.home/'.codex').exists())
        self.call('install')
        self.assertEqual('', self.call('preview'))
        for app, cfg in [('.codex','hooks.json'),('.claude','settings.json')]:
            hooks = json.loads((self.home/app/cfg).read_bytes())['hooks']
            command = hooks['UserPromptSubmit'][0]['hooks'][0]['command']
            self.assertIn('autosave.py', command)
            self.assertEqual(sum(map(len,hooks.values())),5)
            self.assertTrue((self.home/app/'skills/relay/scripts/portable_fs.py').exists())
        self.call('remove-hooks')
        self.assertFalse(any(json.loads((self.home/'.codex/hooks.json').read_bytes())['hooks'].values()))

    def test_stdio(self):
        messages = [dict(id=1,method='initialize'),dict(id=2,method='tools/list'),dict(id=3,method='ping')]
        body = ''.join(json.dumps(dict(jsonrpc='2.0',**m))+'\n' for m in messages)
        results = [json.loads(s)['result'] for s in self.call('mcp', body=body).splitlines()]
        self.assertEqual(results[0]['serverInfo']['version'],'7.0.0')
        self.assertEqual({t['name'] for t in results[1]['tools']},{'send','list','resume'})
        self.assertEqual(results[2],{})

    def test_normalized_repository_paths(self):
        sys.path.insert(0,str(ROOT/'relay/scripts'))
        self.addCleanup(sys.path.pop,0)
        import conflicts
        name='src/작업.txt'
        self.assertEqual(conflicts.identify(self.repo,self.repo,name)[2],name)

    def test_crlf_baseline(self):
        sys.path.insert(0,str(ROOT/'relay/scripts'))
        self.addCleanup(sys.path.pop,0)
        import duet_merge
        from unittest.mock import patch
        import hashlib
        entry=b'100644 blob '+hashlib.sha1(b'blob 4\x00a\nb\n').hexdigest().encode()
        with patch.object(duet_merge,'_read',return_value=(b'a\r\nb\r\n',0o644)), \
             patch.object(duet_merge,'git',return_value=b'i/lf    w/crlf  attr/                 \tfile.txt\0'):
            self.assertEqual(duet_merge._baseline(self.repo,'file.txt',entry)[0],b'a\r\nb\r\n')
        with patch.object(duet_merge,'_read',return_value=(b'c\r\nb\r\n',0o644)):
            with self.assertRaises(ValueError):
                duet_merge._baseline(self.repo,'file.txt',entry)
