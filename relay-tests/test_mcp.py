import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "relay/scripts"
DRAFT = dict(goal="모바일 화면", changes="A", decisions="B", limits="C", done="D",
             attempts="E", files="F", tests="G", next="H")


class Desktop(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.repo = self.home / "project"
        self.env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.python = [sys.executable, "-I", "-S", "-B", "-X", "utf8"]

    def exchange(self, *requests, cwd=None):
        data = "".join(json.dumps(dict(jsonrpc="2.0", **req)) + "\n" for req in requests)
        proc = subprocess.run([*self.python, SCRIPTS/"duet_mcp.py"], input=data,
                              text=True, capture_output=True, env=self.env,
                              cwd=cwd or self.repo, timeout=10)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return [json.loads(s) for s in proc.stdout.splitlines()]

    def call(self, tool, args, error=False, cwd=None):
        reply, = self.exchange(dict(id=1, method="tools/call",
                                    params=dict(name=tool, arguments=args)), cwd=cwd)
        self.assertEqual(reply["result"].get("isError", False), error, reply)
        return reply["result"]["content"][0]["text"]

    def test_stdio(self):
        init, listing, pong, bad = self.exchange(
            dict(id=0, method="initialize", params=dict(protocolVersion="2025-06-18")),
            dict(method="notifications/initialized"), dict(id=1, method="tools/list"),
            dict(id=2, method="ping"), dict(id=3, method="tools/delete"))
        self.assertEqual(init["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual([init["id"], listing["id"], pong["id"], bad["id"]], list(range(4)))
        self.assertEqual(bad["error"]["code"], -32601)
        self.assertEqual({t["name"] for t in listing["result"]["tools"]}, {"send","resume","list"})

    def test_roundtrip(self):
        args = dict(DRAFT, name="화면", base=0)
        self.assertIn("/relay resume 화면", self.call("send", args))
        def cli(*cmd):
            return subprocess.run([*self.python, SCRIPTS/"relay.py", *cmd], cwd=self.repo,
                                  input=json.dumps(dict(DRAFT, next="Claude proof")),
                                  text=True, capture_output=True, check=True, env=self.env).stdout
        self.assertIn("1판 · codex", cli("resume", "화면"))
        self.assertIn("$relay resume 화면", cli("send","화면","--agent","claude-code","--base","1"))
        self.assertIn("현재 2판", self.call("send", args, True))
        self.assertIn("2판 · claude-code", self.call("list", {}))
        self.assertIn("Claude proof", self.call("resume", {}))
        second = self.home/"second"
        subprocess.run(["git","init","-q",str(second)], check=True)
        self.assertNotIn("화면", self.call("list", {}, cwd=second))

    def test_rejects_invalid_input(self):
        args = dict(DRAFT, name="one", base=0)
        for extra in [dict(cwd="/"),dict(name="../x"),dict(name=None),dict(agent="claude-code"),
                      dict(next="password=abc"),dict(base=True),dict(base=-1),dict(files="")]:
            self.call("send", dict(args, **extra), True)
        for tool, data in [("list", {"path":"."}), ("restore",{}), ("resume", {"name":".."}),
                           ("send",DRAFT), ("send",[])]:
            self.call(tool, data, True)
        self.call("send", args, True, cwd=self.home)
        self.assertNotIn("one", self.call("list", {}))
        self.assertFalse(list(self.home.rglob("*.md")))


class Registration(unittest.TestCase):
    def setUp(self):
        import onboarding
        self.server = Path("/test/duet_mcp.py")
        self.entries = {"unrelated": {"command": "echo", "enabled": True, "args": []}}
        self.writes = []
        def rpc(method, params):
            if method == "config/read":
                layer = dict(name=dict(type="user", file=str(Path.home()/".codex/config.toml")),
                             version="rev1", config=dict(mcp_servers=self.entries))
                return dict(layers=[layer], config=layer["config"])
            self.assertEqual(method, "config/batchWrite")
            self.assertEqual(params["expectedVersion"], "rev1")
            edit, = params["edits"]
            self.assertEqual(edit["keyPath"], "mcp_servers.contextduet")
            self.writes.append(edit)
            if edit["value"] is None:
                self.entries.pop("contextduet")
            else:
                self.entries["contextduet"] = edit["value"]
        mock = patch.object(onboarding, "rpc", rpc)
        mock.start()
        self.addCleanup(mock.stop)
        self.manage = lambda action: onboarding.manage_mcp(action, self.server, lambda: None)

    def test_installer_only_manages_own_entry(self):
        self.manage("mcp-install")
        self.manage("mcp-install")
        self.assertEqual(len(self.writes), 1)
        self.entries["contextduet"]["cwd"] = "/wrong"
        for action in ("mcp-install", "mcp-remove"):
            with self.assertRaises(ValueError):
                self.manage(action)
        self.assertEqual(len(self.writes), 1)
        del self.entries["contextduet"]["cwd"]
        self.manage("mcp-remove")
        self.assertEqual(list(self.entries), ["unrelated"])

    def test_decline_or_concurrent_registration_does_not_write(self):
        with patch("builtins.input", return_value="n"):
            self.manage("install")
        def change(_):
            self.entries["contextduet"] = {"command": "another"}
            return "y"
        with patch("builtins.input", change), self.assertRaises(ValueError):
            self.manage("install")
        self.assertFalse(self.writes)

    def test_recheck_files_after_prompt(self):
        import onboarding
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp)/"server.py"
            script.write_text("reviewed")
            def verify():
                if script.read_text() != "reviewed":
                    raise ValueError("changed")
            def change(_):
                script.write_text("modified")
                return "y"
            with patch("builtins.input", change), self.assertRaisesRegex(ValueError, "changed"):
                onboarding.manage_mcp("install", script, verify)
            self.assertFalse(self.writes)

    def test_pending_hooks_still_report_mcp(self):
        import install
        import onboarding
        with patch.dict(os.environ, {"CODEX_HOME": str(Path.home()/".codex"),
                                    "CLAUDE_CONFIG_DIR": str(Path.home()/".claude")}), \
                patch.object(sys, "argv", ["install.py", "doctor"]), \
                patch.object(install, "changes", return_value=[]), \
                patch.object(install, "current"), \
                patch.object(onboarding, "review", side_effect=ValueError("hooks pending")), \
                patch.object(onboarding, "manage_mcp") as check:
            self.assertEqual(install.main(), 1)
            check.assert_called_once()
