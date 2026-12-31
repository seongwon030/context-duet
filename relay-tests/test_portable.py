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
            if os.name == 'nt':
                if app == '.claude':
                    self.assertEqual(hooks['UserPromptSubmit'][0]['hooks'][0]['shell'], 'powershell')
                    shell = ['pwsh','-NoProfile','-NonInteractive','-Command',command]
                else:
                    # System32/bash.exe launches WSL. Exercise the native Git for Windows shell.
                    git_exec = Path(subprocess.check_output(['git', '--exec-path'], env=self.env,
                                                           text=True).strip())
                    bash = next((d/'bin/bash.exe' for d in git_exec.parents
                                 if (d/'bin/bash.exe').is_file()), None)
                    self.assertIsNotNone(bash, git_exec)
                    shell = [str(bash), '-c', command]
            else:
                shell = ['/bin/sh','-c',command]
            event = dict(hook_event_name='UserPromptSubmit', session_id='trial',
                         cwd=str(self.repo), prompt='연결 전')
            proc = subprocess.run(shell, cwd=self.repo, env=self.env, input=json.dumps(event).encode(),
                                  capture_output=True, timeout=10)
            self.assertEqual(proc.returncode, 0, (app, proc.stderr, proc.stdout[:500]))
            self.assertEqual(proc.stdout, b'')
            self.assertEqual(sum(map(len,hooks.values())),5)
            self.assertTrue((self.home/app/'skills/relay/scripts/portable_fs.py').exists())
        self.call('remove-hooks')
        self.assertFalse(any(json.loads((self.home/'.codex/hooks.json').read_bytes())['hooks'].values()))

    def test_stdio(self):
        messages = [dict(id=1,method='initialize'),dict(id=2,method='tools/list'),dict(id=3,method='ping')]
        body = ''.join(json.dumps(dict(jsonrpc='2.0',**m))+'\n' for m in messages)
        results = [json.loads(s)['result'] for s in self.call('mcp', body=body).splitlines()]
        self.assertEqual(results[0]['serverInfo']['version'],json.loads((ROOT/'package.json').read_bytes())['version'])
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
             patch('repo_state.git',return_value=b'i/lf    w/crlf  attr/                 \tfile.txt\0'):
            self.assertEqual(duet_merge._baseline(self.repo,'file.txt',entry)[0],b'a\r\nb\r\n')
        with patch.object(duet_merge,'_read',return_value=(b'c\r\nb\r\n',0o644)):
            with self.assertRaises(ValueError):
                duet_merge._baseline(self.repo,'file.txt',entry)

    def test_windows_hook_registration(self):
        import install, onboarding, re
        from unittest.mock import patch
        script = self.home/'autosave.py'
        with patch.object(sys, 'platform', 'win32'):
            for agent in ['codex', 'claude-code']:
                hooks = json.loads(install.register(b'{}',script,agent,False))['hooks']
                shell = hooks['PreToolUse'][1]['matcher']
                for name in ('Bash', 'PowerShell', 'powershell', 'pwsh'):
                    self.assertTrue(re.fullmatch(shell,name), name)
                self.assertFalse(re.fullmatch(shell,'Other'))
                self.assertIn(('preToolUse',shell),onboarding.expected())
