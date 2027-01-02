import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class InstallerTests(unittest.TestCase):
    def test_add_twice_then_remove(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            cli = Path(__file__).resolve().parents[1] / "install.py"
            env = dict(os.environ,HOME=d,USERPROFILE=d)
            original = {"hooks":{"Stop":[{"hooks":[{"type":"command","command":"echo existing"}]}],
                                "PostToolUse":[{"hooks":[{"type":"command","command":"echo other"}]}],
                                "PreToolUse": [], "UserPromptSubmit": []},"untouched":"keep"}
            targets = [home/".codex/hooks.json",home/".claude/settings.json"]
            for p in targets:
                p.parent.mkdir()
                p.write_text(json.dumps(original,indent=2))
            for action in ("install","install","remove-hooks"):
                p = subprocess.run([sys.executable,"-B",str(cli),action],env=env,capture_output=True,text=True)
                self.assertEqual(p.returncode,0,p.stderr)
                for path in targets:
                    data=json.loads(path.read_text())
                    if action=="install":
                        for event in ("Stop","UserPromptSubmit","PostToolUse","PreToolUse"):
                            group=data["hooks"][event].pop()
                            if event == "PreToolUse":
                                self.assertEqual(group["matcher"], "^(Bash|PowerShell|Powershell|powershell|pwsh)$" if os.name=="nt" else "^Bash$")
                                self.assertTrue((path.parent/"skills/relay/scripts/backups.py").is_file())
                                group=data["hooks"][event].pop()
                                self.assertIn("matcher",group)
                                self.assertTrue((path.parent/"skills/relay/scripts/conflicts.py").is_file())
                            self.assertIn("autosave.py",group["hooks"][0]["command"])
                        self.assertTrue((path.parent/"skills/relay/scripts/autosave.py").exists())
                        self.assertTrue((path.parent/"skills/relay/scripts/live.py").exists())
                        for asset in ("bridge.js","manifest.json"):
                            self.assertEqual((path.parent/"skills/relay/web/extension"/asset).read_bytes(),
                                             (cli.parent/"web/extension"/asset).read_bytes())
                    if action == 'install':
                        scripts=path.parent/'skills/relay/scripts'
                        subprocess.run([sys.executable,'-B','-c','import project_merge, project_policy, project_analysis, project_proposal'],
                                       cwd=scripts,env=env,check=True)
                        self.assertTrue((scripts/'project_validate.cjs').is_file())
                    self.assertEqual(data,original)

    def test_packaged_duet_validators_without_dev_dependencies(self):
        """Both npx duet and the installed hook must work outside the source tree."""
        import tarfile
        repo = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory).resolve()
            env = dict(os.environ, HOME=str(home), USERPROFILE=str(home))
            env.pop('NODE_PATH', None)
            env.pop('PYTHONPATH', None)
            packed = subprocess.check_output(
                ['npm.cmd' if os.name == 'nt' else 'npm','pack','--offline','--ignore-scripts','--silent',
                 '--cache', str(home/'cache'),'--pack-destination',str(home)],
                cwd=repo, env=env, text=True).strip()
            with tarfile.open(home/packed) as archive:
                for suffix in ('scripts/structured.py', 'scripts/portable_fs.py', 'scripts/webcheck.py',
                               'bundle/scripts/structured.cjs', 'bundle/scripts/webcheck.cjs'):
                    relative = 'package/relay/'+suffix
                    path = home/relative
                    path.parent.mkdir(exist_ok=True,parents=True)
                    path.write_bytes(archive.extractfile(relative).read())
            scripts = home/'package/relay/scripts'
            subprocess.run([sys.executable,'-B','-c',
                            "import structured; structured.validate('test.ts',b'export const x=2')"],
                           cwd=scripts, env=env, check=True)
            (home/'test.js').write_text('export const x=2')
            (home/'inputs.json').write_text(json.dumps([['test.js'],['test.js'],{}]))
            subprocess.run(['node',home/'package/relay/bundle/scripts/webcheck.cjs','inputs.json'],
                           cwd=home, env=env, check=True)


class UpgradeTests(unittest.TestCase):
    def test_official_mcp_upgrade_and_modified_second_app(self):
        repo = Path(__file__).resolve().parents[1]
        version = json.loads((repo/'package.json').read_text())['version'].encode()
        rel = 'scripts/duet_mcp.py'
        data = (repo/'relay'/rel).read_bytes()
        for previous in (b'8.1.1', b'8.1.2'):
            with self.subTest(previous=previous), tempfile.TemporaryDirectory() as directory:
                home = Path(directory)
                files = [home/app/'skills/relay'/rel for app in ('.codex', '.claude')]
                old = data.replace(version, previous)
                self.assertNotEqual(old, data)
                for path in files:
                    path.parent.mkdir(parents=True)
                    path.write_bytes(old)

                def run(action):
                    env = dict(os.environ, HOME=directory, USERPROFILE=directory)
                    for key in ('CODEX_HOME', 'CLAUDE_CONFIG_DIR'):
                        env.pop(key, None)
                    return subprocess.run([sys.executable, '-B', repo/'install.py', action],
                                          capture_output=True, input='', text=True, env=env)

                files[1].write_bytes(old + b'# local')
                self.assertNotEqual(run('install').returncode, 0)
                self.assertEqual([p.read_bytes() for p in files], [old, old + b'# local'])
                self.assertFalse((home/'.codex/hooks.json').exists())
                files[1].write_bytes(old)
                result = run('install')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual([p.read_bytes() for p in files], [data, data])
                preview = run('preview')
                self.assertEqual((preview.returncode, preview.stdout), (0, ''))

    def test_upgrade_check_verifies_archive_and_detects_missing_hash(self):
        import base64
        import hashlib
        import io
        import tarfile
        from unittest.mock import patch
        import check_upgrade
        repo = Path(__file__).resolve().parents[1]
        current_version = json.loads((repo/'package.json').read_text())['version'].encode()
        files = {
            'package/package.json': b'{"name":"context-duet","version":"8.1.2"}',
            'package/relay/scripts/relay.py': (repo/'relay/scripts/relay.py').read_bytes().replace(current_version, b'8.1.2')
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'previous.tgz'
            with tarfile.open(path, 'w:gz') as tar:
                for name, data in files.items():
                    member = tarfile.TarInfo(name)
                    member.size = len(data)
                    tar.addfile(member, io.BytesIO(data))
            integrity = 'sha512-' + base64.b64encode(hashlib.sha512(path.read_bytes()).digest()).decode()
            with self.assertRaisesRegex(ValueError, 'integrity'):
                check_upgrade.check(path, 'bad', '8.1.2')
            with self.assertRaisesRegex(ValueError, 'version'):
                check_upgrade.check(path, integrity, '8.1.1')
            self.assertGreater(check_upgrade.check(path, integrity, '8.1.2'), 0)
            with patch.dict(check_upgrade.install.V812, clear=True), self.assertRaisesRegex(ValueError, 'relay.py'):
                check_upgrade.check(path, integrity, '8.1.2')
