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
            env = dict(os.environ,HOME=d)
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
                                self.assertEqual(group["matcher"], "^Bash$")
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
                    self.assertEqual(data,original)
