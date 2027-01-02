import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class FirstRun(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.home = Path(d.name).resolve()
        self.env = dict(os.environ, HOME=str(self.home), PYTHONDONTWRITEBYTECODE="1")
        self.env.pop("CODEX_HOME", None)
        self.env.pop("CLAUDE_CONFIG_DIR", None)
        self.files = [self.home/".codex/hooks.json", self.home/".claude/settings.json"]

    def cli(self, *args, ok=True, cwd=None):
        p = subprocess.run([sys.executable, "-B", ROOT/"install.py", *args],
                           env=self.env, cwd=cwd or self.home, input="", capture_output=True, text=True)
        self.assertEqual(p.returncode == 0, ok, p.stderr)
        self.assertNotIn("Traceback", p.stderr)
        return p.stdout+p.stderr

    def test_empty_preview_install_and_remove(self):
        self.cli("remove-hooks")
        self.assertIn("hooks.json", self.cli("preview"))
        self.assertFalse(any(self.home.iterdir()))
        self.assertIn("trust", self.cli("install"))
        for f in self.files:
            self.assertEqual(f.stat().st_mode & 0o777, 0o600)
            self.assertEqual(sum(map(len, json.loads(f.read_text())["hooks"].values())), 5)
        self.assertFalse((self.home/".codex/config.toml").exists())
        self.assertEqual(self.cli("preview"), "")
        self.assertIn("terminal", self.cli("trust", ok=False))
        self.cli("remove-hooks")
        for f in self.files:
            self.assertFalse(any(json.loads(f.read_text())["hooks"].values()))

    def test_invalid_settings_preserved_no_partial_install(self):
        f = self.files[1]
        f.parent.mkdir()
        for bad in ["", "{", "[]", '{"hooks":null}', '{"hooks":{"Stop":[false]}}']:
            f.write_text(bad)
            self.assertIn(str(f), self.cli("install", ok=False))
            self.assertEqual(f.read_text(), bad)
            self.assertFalse(self.files[0].parent.exists())
        f.unlink()
        f.symlink_to(self.home/"later")
        self.cli("install", ok=False)
        self.assertFalse((self.home/"later").exists())

    def test_first_creation_never_replaces_a_concurrent_file(self):
        import install
        f = self.home/"config"
        with patch.object(install, "current", return_value=None):
            f.write_text("theirs")
            with self.assertRaises((ValueError, FileExistsError)):
                install.replace(f, None, b"ours")
        self.assertEqual(f.read_text(), "theirs")

    def test_launcher_only_grants_current_worktree(self):
        repo = self.home/"sample project"
        repo.mkdir()
        subprocess.run(["git","init","-q"], cwd=repo, check=True)
        child = repo/"sub"
        child.mkdir()
        binary = self.home/"codex"
        binary.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
        binary.chmod(0o700)
        self.env["PATH"] = str(self.home)+os.pathsep+self.env["PATH"]
        self.cli("install")
        self.cli("codex", ok=False)
        self.cli("codex", "-C", "/", cwd=child, ok=False)
        self.assertFalse((self.home/".relay").exists())
        path = self.home/".relay"/hashlib.sha256(os.fsencode(repo)).hexdigest()[:24]
        args = self.cli("codex", "exec", "--json", "hello", cwd=child).splitlines()
        self.assertEqual([args[0], *args[2:4]], ["--add-dir", "exec", "--json"])
        self.assertEqual(Path(args[1]).parent, path)
        self.assertRegex(Path(args[1]).name, r"^\.history-[a-f0-9]{64}$")
        path = Path(args[1])
        self.assertEqual(path.stat().st_mode & 0o777, 0o700)
        self.assertFalse((path/".auto").exists())
        self.assertFalse((self.home/".codex/config.toml").exists())

    def test_review_rejects_duplicate_modified_or_unrelated_hooks(self):
        import onboarding
        cfg = self.files[0]
        command = "python3 -I -S -B /example/autosave.py codex"
        def item(event, matcher, i):
            return dict(key=f"{cfg}:event:{i}", source="user", sourcePath=str(cfg),
                        handlerType="command", command=command, eventName=event, matcher=matcher,
                        timeoutSec=20 if event=="stop" else 3, enabled=True, isManaged=False, trustStatus="untrusted",
                        currentHash="sha256:"+str(i)*64)
        hooks = [item(event, matcher, i) for i,(event, matcher) in enumerate([
            ("preToolUse","^Bash$"),("preToolUse","^apply_patch$"),("stop",None),
            ("userPromptSubmit",None),("postToolUse",None)])]
        other = dict(hooks[0], command="other", key="unrelated")
        self.assertEqual(len(onboarding.select(hooks+[other], cfg, command)), 5)
        for change in [dict(command="other"),dict(matcher=".*"),dict(source="project"),
                       dict(sourcePath="/tmp/x"),dict(enabled=False),dict(isManaged=True),
                       dict(key=hooks[1]["key"]),dict(currentHash=""),{"async":True}]:
            with self.assertRaises(ValueError):
                onboarding.select([dict(hooks[0], **change), *hooks[1:]], cfg, command)
        with self.assertRaises(ValueError):
            onboarding.select(hooks+[hooks[0]], cfg, command)

    def test_changed_hooks_or_decline_never_write_trust(self):
        import onboarding
        events = []
        first = {"test":{"trusted_hash":"first"}}
        other = {"test":{"trusted_hash":"second"}}
        with patch.object(onboarding, "persist", events.append):
            self.assertFalse(onboarding.confirm(first, lambda:first, lambda _: "n"))
            with self.assertRaises(ValueError):
                onboarding.confirm(first, lambda:other, lambda _: "y")
            self.assertEqual(events, [])
            self.assertTrue(onboarding.confirm(first, lambda:first, lambda _: "yes"))
            self.assertEqual(events, [first])


    def test_codex_write_denial_has_worktree_launch_advice(self):
        import runpy
        script = ROOT/"relay/scripts/relay.py"
        sys.path.insert(0, str(script.parent))
        self.addCleanup(sys.path.pop, 0)
        import io
        with patch.object(sys, "argv", [str(script),"send","weekly","--agent","codex","--base","0"]), \
                patch("repo_state.git_command", side_effect=PermissionError("denied")), \
                patch("sys.stderr", new_callable=io.StringIO) as err:
            with self.assertRaises(SystemExit):
                runpy.run_path(str(script), run_name="__main__")
            self.assertIn("npx context-duet", err.getvalue())

    def test_wrong_profile_never_reports_success_or_installs_elsewhere(self):
        for key in ["CODEX_HOME", "CLAUDE_CONFIG_DIR"]:
            self.env[key] = str(self.home/"other")
            self.assertIn(key, self.cli("install", ok=False))
            self.assertFalse(any(self.home.iterdir()))
            del self.env[key]

    def test_changed_installation_does_not_suggest_manual_trust(self):
        self.cli("install")
        script = self.home/".codex/skills/relay/scripts/autosave.py"
        script.write_text("# local changes")
        msg = self.cli("doctor",ok=False)
        self.assertNotIn("Codex /hooks",msg)
        self.assertIn("autosave.py",msg)

    def test_project_npm_bin_not_used_by_doctor_or_launcher(self):
        self.cli("install")
        repo = self.home/"project"
        local = repo/"node_modules/.bin"
        local.mkdir(parents=True)
        subprocess.run(["git","init","-q"],cwd=repo,check=True)
        shadow = local/"codex"
        shadow.write_text('#!/bin/sh\ntouch "$HOME/wrong-cli"\n')
        shadow.chmod(0o700)
        real = self.home/"codex"
        real.write_text('#!/bin/sh\ntouch "$HOME/good-cli"\n')
        real.chmod(0o700)
        self.env["PATH"] = os.pathsep.join([str(local),str(self.home),self.env["PATH"]])
        for action in ["doctor","codex"]:
            self.cli(action,ok=action=="codex",cwd=repo)
            self.assertFalse((self.home/"wrong-cli").exists())
            self.assertTrue((self.home/"good-cli").exists())
            (self.home/"good-cli").unlink()

    def test_update_only_legacy_stop_timeout(self):
        self.cli('install')
        for path in self.files:
            cfg=json.loads(path.read_bytes())
            stop=cfg['hooks']['Stop']
            stop[-1]['hooks'][0]['timeout']=3
            stop.insert(0,{'hooks':[{'type':'command','command':'echo keep','timeout':3}]})
            stop.append({'hooks':[{'type':'command','command':'echo last','timeout':3}]})
            path.write_text(json.dumps(cfg))
        self.cli('install')
        for path in self.files:
            hooks=json.loads(path.read_bytes())['hooks']
            self.assertEqual([group['hooks'][0]['timeout'] for group in hooks['Stop']],[3,20,3])
            self.assertEqual(hooks['PostToolUse'][-1]['hooks'][0]['timeout'],3)
        self.assertEqual(self.cli('preview'),'')

    def project813(self):
        project = self.home/'repo'
        project.mkdir()
        def git(*args):
            subprocess.run(['git', '-c', 'user.email=test@example.invalid', '-c', 'user.name=Test',
                            *args], cwd=project, env=self.env, check=True, capture_output=True)
        git('init', '-q')
        git('commit', '--allow-empty', '-m', 'base')
        return project, git

    def test_start_preflight_and_noninteractive_consent(self):
        self.assertIn('Git', self.cli('start', '--yes', ok=False))
        root, git = self.project813()
        self.assertIn('--yes', self.cli('start', cwd=root, ok=False))
        (root/'new.txt').write_text('test')
        self.assertIn('커밋', self.cli('start', '--yes', cwd=root, ok=False))
        git('checkout', '--detach')
        self.assertIn('브랜치', self.cli('start', '--yes', cwd=root, ok=False))
        self.assertFalse(any(p.exists() for p in self.files))

    def test_start_review_gate_and_no_share(self):
        import install, onboarding
        root, _ = self.project813()
        previous = Path.cwd()
        self.addCleanup(os.chdir, previous)
        os.chdir(root)
        with patch.object(Path, 'home', return_value=self.home), patch.object(install, 'exec_python') as launch, \
                patch.object(onboarding, 'review', side_effect=ValueError('pending')) as review, \
                patch.object(sys.stdin, 'isatty', return_value=False):
            with self.assertRaisesRegex(ValueError, 'pending'):
                install.start(['--yes'])
            self.assertEqual(review.call_args.args[0], 'doctor')
            self.assertTrue(all(p.exists() for p in self.files))
            self.assertFalse((self.home/'.relay').exists())
            launch.assert_not_called()
            review.side_effect = None
            install.start(['--yes', '--no-share', '--web', 'off'])
            self.assertIn('--no-share', launch.call_args.args)
            self.assertIn('--parallel', launch.call_args.args)
            self.assertIn('off', launch.call_args.args)
            with patch.object(sys.stdin, 'isatty', return_value=True), patch.object(sys.stdout, 'isatty', return_value=True), \
                    patch('builtins.input', return_value='n'), patch.object(install, 'apply') as apply:
                with self.assertRaises(ValueError):
                    install.start([])
                apply.assert_not_called()
