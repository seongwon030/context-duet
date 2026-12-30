"""Local security contracts, using disposable Git worktrees and synthetic data."""
import json
import os
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

import test_automatic
import test_relay as base
import test_mcp

sys.path.insert(0, str(base.SCRIPT.parent))
import auto_isolate
import autosave
import backups
import snapshots
import relay


class Records(unittest.TestCase):
    setUp = base.RelayTests.setUp
    call = base.RelayTests.call
    send = base.RelayTests.send
    git = base.RelayTests.git
    fire = test_automatic.AutoTests.fire
    pair = test_automatic.AutoTests.pair
    start = test_automatic.AutoTests.start
    route = test_automatic.AutoTests.route
    rewrite = test_automatic.AutoTests.rewrite

    def test_replaced_checkout_no_history_or_consent(self):
        self.send()
        self.pair()
        self.fire("cx", "first-only")
        self.root.rename(self.home/"old")
        self.root.mkdir()
        self.git("init", "-q", "-b", "main")
        self.assertIn("OFF", self.call("auto", "status"))
        self.assertNotIn("홈 화면", self.call("list"))
        self.assertNotIn("first-only", self.call("recover", "--list"))
        self.send(note=dict(base.NOTE, goal="second"))
        self.assertNotIn("first-only", self.fire("cl", "second-only"))
        self.root.rename(self.home/"other")
        (self.home/"old").rename(self.root)
        self.assertIn("홈 화면", self.call("resume", "home"))

    def test_legacy_requires_named_confirmation_without_consent(self):
        self.send()
        legacy = next(self.store.iterdir())
        source = next(self.store.rglob("000001.md")).parent
        if source.parent != legacy:
            source.rename(legacy/"home")
        self.assertNotIn("홈 화면", self.call("list"))
        self.call("history", "import", "home", ok=False)
        self.call("history", "import", "home", "--confirm")
        self.assertIn("홈 화면", self.call("resume", "home"))
        self.assertIn("OFF", self.call("auto", "status"))
        self.call("history", "import", "home", "--confirm", ok=False)
        self.assertTrue((legacy/"home/000001.md").is_file())

    def test_auto_status_prunes_expired_only(self):
        self.call("auto", "on")
        self.fire("cx", "one")
        expired = next(self.store.rglob("*.json"))
        self.fire("cl", "two")
        stamp = time.time()-8*86400
        os.utime(expired, (stamp, stamp))
        self.call("auto", "status")
        self.assertFalse(expired.exists())
        self.assertIn("two", self.call("recover"))

    def test_off_takes_effect_even_when_cleanup_cannot_read_a_draft(self):
        self.start()
        draft = next(self.store.rglob("*.json"))
        draft.unlink()
        draft.symlink_to(self.file)
        self.assertIn("OFF",self.call("auto","off"))
        self.assertFalse(list(self.store.rglob(".live")))
        self.assertEqual(self.file.read_text(),"start")
        self.assertTrue(draft.is_symlink())

    def test_selective_removal_checks_target_and_confirmation(self):
        self.send()
        self.send(name="keep")
        self.fire("cx", "one")
        draft = next(self.store.rglob("*.json"))
        self.assertIn(draft.stem, self.call("history", "status"))
        self.call("history", "delete-auto", draft.stem, ok=False)
        self.assertTrue(draft.exists())
        self.call("history", "delete-auto", draft.stem, "--confirm")
        self.assertFalse(draft.exists())
        self.call("history", "delete", "../keep", "--confirm", ok=False)
        self.call("history", "delete", "home", "--confirm")
        self.assertNotIn("home ·", self.call("list"))
        self.assertIn("keep ·", self.call("list"))
        self.assertEqual(self.file.read_text(), "start")

    def test_common_privacy(self):
        for value in ("demo@example.invalid", "Cookie: demo_value", "X-API-Key: test123"):
            with self.subTest(value=value):
                self.assertNotIn(value, self.send(note=dict(base.NOTE, next=value), ok=False))
                self.assertEqual(autosave.excerpt(value, 100), autosave.REDACTED)
                self.file.write_text(value)
                with self.assertRaises(ValueError):
                    backups.read_file(self.root, self.file.name)
                self.assertNotIn(self.file.name, snapshots.capture(self.root)[0]["rows"])
        self.file.write_text("MAX_ROWS = 12\n")
        self.assertIn(self.file.name, snapshots.capture(self.root)[0]["rows"])

    def test_import_auto_never_revives_old_live_or_extends_lifetime(self):
        self.start()
        source = next(f for f in self.store.rglob("*.json") if json.loads(f.read_bytes())["agent"]=="codex")
        old = next(self.store.iterdir()) / ".drafts"
        old.mkdir(mode=0o700)
        target = old / source.name
        source.rename(target)
        before = target.stat().st_mtime_ns
        self.call("auto","off")
        self.assertNotIn(source.stem, self.call("history", "status"))
        self.assertIn(source.stem, self.call("history", "legacy", "--confirm"))
        self.call("history","import-auto",source.stem,"--confirm")
        self.assertIn("시작", self.call("recover",source.stem))
        self.assertNotIn("link", json.loads(source.read_bytes())["turns"][-1])
        self.assertEqual(source.stat().st_mtime_ns, before)
        self.assertIn("OFF", self.call("auto","status"))

    def test_corrupt_consent_cannot_disable_guard(self):
        self.start()
        next(self.store.rglob(".auto")).write_text("invalid")
        self.assertEqual(self.route("echo changed > home.txt").get("permissionDecision"), "deny")

    def test_private_material_not_written_at_backup_boundary(self):
        folder = self.home/"versions"
        with self.assertRaises(ValueError):
            backups.save(folder,"a"*64,b"user@example.invalid")
        self.assertFalse(list(folder.glob("*.bak")))

    def test_secret_not_repeated_in_dynamic_rewrite(self):
        self.start()
        result = self.route("""python3 -c "exec('print(1)')" --token fake_value""")
        self.assertNotIn("fake_value", str(result))
        self.assertEqual(result.get("permissionDecision"),"deny")

    def test_live_omits_private_turn_and_reply(self):
        self.start()
        self.fire("cx", "demo@example.invalid",turn="secret")
        self.fire("cx", "reply-of-private",kind="Stop",turn="secret")
        update = self.fire("cl", "check",turn="read")
        self.assertNotIn("demo@example.invalid",update)
        self.assertNotIn("reply-of-private",update)
        self.assertFalse(any("demo@example.invalid" in f.read_text() for f in self.store.rglob("*.json")))

    def test_legacy_damaged_later_revision_is_not_partially_imported(self):
        self.send()
        self.send(base=1)
        old = next(self.store.iterdir())/"home"
        next(self.store.rglob("000001.md")).parent.rename(old)
        (old/"000002.md").write_text("invalid")
        self.call("history","import","home","--confirm",ok=False)
        self.assertNotIn("home ·",self.call("list"))

    def test_verify_does_not_persist_secret_args(self):
        self.call("verify","set","--","/usr/bin/true")
        config = next(self.store.rglob(".verify"))
        before = config.read_bytes()
        for args in (["--token","demo_value"], ["--password=demo_value"], ["Cookie: demo_value"]):
            result = self.call("verify","set","--","/usr/bin/true", *args, ok=False)
            self.assertNotIn("demo_value", result)
            self.assertEqual(config.read_bytes(), before)

    def test_nested_approval_does_not_echo_args(self):
        self.start()
        args = self.rewrite("""python3 -c "exec('print(987654)')" """)
        old = os.getcwd()
        self.addCleanup(os.chdir, old)
        os.chdir(self.root)
        with patch.dict(os.environ, self.env), patch.object(auto_isolate.isolate, "SANDBOX", "/usr/bin/false"):
            with self.assertRaises(ValueError) as failure:
                auto_isolate.main(*args[5:])
        self.assertIn("승인", str(failure.exception))
        self.assertNotIn("987654", str(failure.exception))
        self.assertIn(args[7][:8], str(failure.exception))

    def test_guard_damaged_draft_denies_only_linked_session(self):
        self.start()
        draft = next(f for f in self.store.rglob("*.json") if json.loads(f.read_bytes())["agent"]=="codex")
        draft.write_text("PRIVATE_DAMAGE")
        decision = self.route("echo changed > home.txt")
        self.assertEqual(decision.get("permissionDecision"), "deny")
        self.assertNotIn("PRIVATE_DAMAGE", str(decision))
        self.assertFalse(self.route("echo unrelated", session="unpaired"))

    def test_failed_hook_has_private_diagnostic(self):
        self.call("auto","on")
        self.fire("cx","initial")
        next(self.store.rglob("*.json")).write_text("PRIVATE_DAMAGE")
        self.fire("cx","PRIVATE_PROMPT",turn="2",raw=True)
        status = self.call("auto","status")
        self.assertIn("UserPromptSubmit", status)
        self.assertNotIn("PRIVATE",status)


class Stdio(unittest.TestCase):
    setUp = test_mcp.Desktop.setUp
    exchange = test_mcp.Desktop.exchange
    call = test_mcp.Desktop.call

    def test_large_frame_is_discarded_before_next_request(self):
        err, pong = self.exchange(dict(id=1, method="ping", params=dict(extra="x"*262144)),
                                  dict(id=2, method="ping"))
        self.assertIn("error", err)
        self.assertEqual(pong["result"], {})

    def test_listing_has_bounded_pages(self):
        for i in range(3):
            self.call("send", dict(test_mcp.DRAFT, name="note"+str(i), base=0))
        first = self.call("list", dict(limit=2))
        self.assertEqual(first.count("1판"),2)
        self.assertIn("offset=2", first)
        self.assertEqual(self.call("list", dict(offset=2)).count("1판"),1)
        for args in [dict(offset=-1),dict(limit=0),dict(limit=51),dict(limit=True)]:
            self.call("list",args,True)

    def test_mcp_rejects_private_input(self):
        value = "test@example.invalid"
        self.assertNotIn(value,self.call("send",dict(test_mcp.DRAFT, name="task", base=0, next=value),True))
        self.assertFalse(list(self.home.rglob("*.md")))
