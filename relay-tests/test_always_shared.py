"""A shared dashboard reports only observed changes in the original checkout."""
import json
import os
import sys
import time
import unittest
from unittest.mock import patch

import test_live
import test_relay

sys.path.insert(0, str(test_relay.SCRIPT.parent))
import always
import always_service
from always_shared import Shared


class SharedTests(unittest.TestCase):
    git = test_relay.RelayTests.git
    fire = test_live.LiveTests.fire

    def setUp(self):
        test_relay.RelayTests.setUp(self)
        env = patch.dict(os.environ, self.env)
        env.start()
        self.addCleanup(env.stop)
        self.root = self.root.resolve()
        self.file.write_text("existing edit")
        self.before = self.git("status", "--short")
        self.session = Shared(self.root, "pair")
        self.addCleanup(self.session.close)

    def feed(self, kind, path=None, who="codex", text=""):
        self.session.feed(dict(who=who, kind=kind, text=text, path=path, time=time.time()))
        return self.session.state()

    def test_dirty_checkout_stays_read_only(self):
        self.assertEqual(self.session.state()["always"], "shared")
        self.assertEqual(self.session.trees, {})
        self.assertIsNotNone(self.session.fd)
        for action in ("run", "cancel", "merge", "done", "undo"):
            with self.assertRaises(ValueError):
                self.session.action(dict(action=action))
        self.session.close()
        self.assertIsNone(self.session.fd)
        self.assertEqual(self.git("status", "--short"), self.before)
        self.assertEqual(self.git("worktree", "list", "--porcelain").count(b"worktree "), 1)

    def test_only_post_edit_changes_show_one_shared_diff_against_head(self):
        self.assertEqual(self.feed("read", "home.txt")["files"], [])
        self.assertEqual(self.feed("edit", "home.txt")["files"], [])
        (self.root / "unrelated.txt").write_text("private notes")
        self.git("add", "home.txt")
        self.file.write_text("actual")
        state = self.feed("change", "home.txt")
        self.assertNotIn("private notes", json.dumps(state))
        row, = state["files"]
        self.assertEqual(row["observed"], ["codex"])
        self.assertIn("-start", row["shared"])
        self.assertIn("+actual", row["shared"])
        self.assertFalse(row["codex"] or row["claude"] or row["conflict"])
        revised = self.feed("change", "home.txt", "claude")
        self.assertNotEqual(revised["revision"], state["revision"])
        self.assertCountEqual(revised["files"][0]["observed"], ["codex", "claude"])
        self.file.write_text("start")
        self.assertEqual(self.feed("change", "home.txt")["files"], [])

    def test_new_and_deleted_files(self):
        (self.root / "added file").write_text("new")
        self.assertIn("+new", self.feed("change", "added file")["files"][0]["shared"])
        self.file.unlink()
        diffs = {f["path"]: f["shared"] for f in self.feed("change", "home.txt")["files"]}
        self.assertIn("-start", diffs["home.txt"])

    def test_status_survives_other_agent_and_resets_on_new_work(self):
        state = self.feed("edit", "home.txt")
        self.assertIn("home.txt", state["agents"]["codex"]["task"])
        self.assertEqual(state["agents"]["codex"]["path"], str(self.root))
        self.feed("done")
        self.assertTrue(self.feed("error", who="claude")["agents"]["codex"]["done"])
        state = self.feed("working")
        self.assertFalse(state["agents"]["codex"]["done"])
        self.assertNotIn("home.txt", state["agents"]["codex"]["task"])
        self.assertEqual(state["agents"]["claude"]["status"], "오류")
        self.assertFalse(state["canMerge"])

    def test_private_files_and_old_secret_deleted_from_head_are_never_exposed(self):
        self.file.write_text("password = 'hidden123'")
        self.git("commit", "-qam", "old secret")
        self.file.write_text("safe now")
        (self.root / ".gitignore").write_text("ignored.txt\n")
        (self.root / "link").symlink_to(self.file)
        for name in (".env.local", "ignored.txt", "payload.key", "binary", "large", "config"):
            (self.root / name).write_bytes({"binary": b"\0", "large": b"x"*1048577,
                                           "config": b"token=hidden123"}.get(name, b"private"))
        for name in (".env.local", "ignored.txt", "payload.key", "binary", "large", "link",
                     "config", "home.txt", "../outside", ":/"):
            state = self.feed("change", name, text="token=hidden123")
            self.assertEqual(state["files"], [], name)
            self.assertNotIn("hidden123", json.dumps(state))
        self.assertNotIn(".env.local", json.dumps(state))

    def test_branch_switch_does_not_expose_work(self):
        self.feed("change", "home.txt")
        self.git("switch", "-qc", "other")
        self.file.write_text("other-branch-value")
        state = self.feed("change", "home.txt")
        self.assertEqual(state["files"], [])
        self.assertFalse(state["events"])
        self.assertTrue(state["scanError"])

    def test_commit_clears_previous_head_comparison(self):
        self.assertTrue(self.feed("change", "home.txt")["files"])
        self.git("commit", "-qam", "published")
        self.assertEqual(self.session.state()["files"], [])

    def test_hook_to_dashboard_does_not_replay_conversation_or_tool_output(self):
        cfg = always.enable(self.root, "shared", "off")
        _, records = always.coordinates(self.root)
        runtime = always_service.Runtime(self.root, records, cfg)
        self.addCleanup(runtime.close)
        self.fire("cl", "private conversation")
        edit = dict(tool_name="Edit", tool_input={"file_path": str(self.file)})
        self.fire("cl", kind="PreToolUse", raw=True, **edit)
        runtime.sync()
        self.assertEqual(runtime.state()["files"], [])
        self.file.write_text("observed edit")
        self.fire("cl", kind="PostToolUse", raw=True, tool_response="private output", **edit)
        self.fire("cl", "private answer", "Stop", raw=True)
        runtime.sync()
        state = runtime.state()
        for phrase in ("private conversation", "private output", "private answer"):
            self.assertNotIn(phrase, json.dumps(state))
        self.assertTrue(state["agents"]["claude"]["done"])
        self.assertIn("+observed edit", state["files"][0]["shared"])
