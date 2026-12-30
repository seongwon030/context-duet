"""Exercise the two detached worktrees and the original checkout independently."""
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

import test_relay

sys.path.insert(0, str(test_relay.SCRIPT.parent))
import duet_merge
import protect
import safety


class DuetMerge(unittest.TestCase):
    git = test_relay.RelayTests.git
    call = test_relay.RelayTests.call

    def setUp(self):
        test_relay.RelayTests.setUp(self)
        self.enter_env = patch.dict(os.environ, self.env, clear=True)
        self.enter_env.start()
        self.addCleanup(self.enter_env.stop)
        self.home = self.home.resolve()
        self.root = self.root.resolve()
        self.folder = self.home / "session"
        self.folder.mkdir(mode=0o700)
        self.file = self.root / "home.txt"
        self.file.write_text("one\ntwo\nthree\n")
        (self.root / ".gitignore").write_text("ignored\n")
        self.git("add", ".")
        self.git("commit", "-qm", "baseline")
        self.base = self.git("rev-parse", "HEAD").decode().strip()
        self.trees = {side: self.home / side for side in ("codex", "claude")}
        for tree in self.trees.values():
            self.git("worktree", "add", "--detach", "-q", str(tree), self.base)
        self.a = self.trees["codex"] / "home.txt"
        self.b = self.trees["claude"] / "home.txt"

    def scan(self):
        return duet_merge.scan(self.root, self.base, self.trees)

    def publish(self, revision=None, **choices):
        return duet_merge.merge(self.root, self.base, self.trees, self.folder,
                                 revision or self.scan()["revision"], choices)

    def undo(self):
        duet_merge.undo(self.root, self.folder)

    def test_independent_edits_committed_and_uncommitted(self):
        self.a.write_text("ONE\ntwo\nthree\n")
        subprocess.check_call(["git", "commit", "-qam", "one"], cwd=self.a.parent)
        self.b.write_text("one\ntwo\nTHREE\n")
        row, = self.scan()["files"]
        self.assertEqual(row["path"], "home.txt")
        self.assertFalse(row["conflict"])
        self.assertIn("+ONE", row["codex"])
        self.assertIn("+THREE", row["claude"])
        self.assertEqual(self.publish(), {"count": 1, "tested": False})
        self.assertEqual(self.file.read_text(), "ONE\ntwo\nTHREE\n")
        self.assertEqual(self.git("diff", "--cached"), b"")
        self.undo()
        self.assertEqual(self.git("status", "--porcelain"), b"")

    def test_sides_change_independently_even_for_shared_files(self):
        self.a.write_text("first")
        previous = self.scan()["sides"]
        self.b.write_text("other")
        current = self.scan()["sides"]
        self.assertEqual(previous["codex"], current["codex"])
        self.assertNotEqual(previous["claude"], current["claude"])

    def test_worker_edit_during_publication_rolls_back_entire_batch(self):
        self.a.write_text("worker")
        (self.b.parent / "added").write_text("other")
        apply = protect.apply

        def drift(*args, **kwargs):
            apply(*args, **kwargs)
            self.a.write_text("late")

        with patch.object(protect, "apply", drift), self.assertRaises(ValueError):
            self.publish()
        self.assertEqual(self.git("status", "--porcelain"), b"")
        self.assertEqual(self.a.read_text(), "late")
        with self.assertRaises(ValueError):
            self.undo()

    def test_conflict_needs_exact_choices_and_revision(self):
        self.a.write_text("first")
        self.b.write_text("second")
        preview = self.scan()
        self.assertTrue(preview["files"][0]["conflict"])
        for choices in ({}, {"home.txt": "both"}, {"home.txt": "codex", "other": "claude"}):
            with self.assertRaises(ValueError):
                self.publish(preview["revision"], **choices)
        self.a.write_text("later")
        with self.assertRaises(ValueError):
            self.publish(preview["revision"], **{"home.txt": "codex"})
        self.assertEqual(self.file.read_text(), "one\ntwo\nthree\n")
        self.publish(**{"home.txt": "claude"})
        self.assertEqual(self.file.read_text(), "second")
        self.assertEqual(self.a.read_text(), "later")

    def test_same_addition_deletion_and_ignored_metadata(self):
        self.a.unlink()
        for tree in self.trees.values():
            (tree / "new" / "nested").mkdir(parents=True)
            (tree / "new/nested/empty").touch()
            (tree / "ignored").write_text("local")
            (tree / ".omc").mkdir()
            (tree / ".omc/runtime").write_text("private")
        rows = {r["path"]: r for r in self.scan()["files"]}
        self.assertEqual(set(rows), {"home.txt", "new/nested/empty"})
        self.assertFalse(rows["home.txt"]["claude"])
        self.assertTrue(rows["new/nested/empty"]["claude"])
        self.publish()
        self.assertFalse(self.file.exists())
        self.assertEqual((self.root / "new/nested/empty").read_bytes(), b"")
        self.assertFalse((self.root / "ignored").exists())
        self.assertFalse((self.root / ".omc").exists())
        self.undo()
        self.assertFalse((self.root / "new").exists())
        self.assertEqual(self.git("status", "--porcelain"), b"")

    def test_delete_edit_conflict_and_new_file_conflict(self):
        self.a.unlink()
        self.b.write_text("kept")
        (self.a.parent / "added").write_text("a")
        (self.b.parent / "added").write_text("b")
        self.assertEqual([row["path"] for row in self.scan()["files"] if row["conflict"]],
                         ["added", "home.txt"])
        self.publish(**{"home.txt": "codex", "added": "claude"})
        self.assertFalse(self.file.exists())
        self.assertEqual((self.root / "added").read_text(), "b")

    def test_stale_base_and_dirty_original_rejected(self):
        self.a.write_text("worker")
        revision = self.scan()["revision"]
        user = self.root / "unrelated"
        user.write_text("user edit")
        with self.assertRaises(ValueError):
            self.publish(revision)
        self.git("add", ".")
        with self.assertRaises(ValueError):
            self.publish(revision)
        self.git("commit", "-qm", "moved")
        with self.assertRaises(ValueError):
            self.publish(revision)
        self.assertEqual(self.file.read_text(), "one\ntwo\nthree\n")

    def test_undo_never_erases_a_later_edit_or_staging(self):
        self.a.write_text("worker")
        (self.b.parent / "added").write_text("other")
        self.publish()
        self.git("add", "home.txt")
        with self.assertRaises(ValueError):
            self.undo()
        self.git("restore", "--staged", "home.txt")
        self.file.write_text("user")
        with self.assertRaises(ValueError):
            self.undo()
        self.assertEqual(self.file.read_text(), "user")
        self.assertEqual((self.root / "added").read_text(), "other")

    def test_verify_command_runs_on_the_combined_candidate(self):
        self.a.write_text("wrong")
        (self.b.parent / "added").write_text("other")
        self.call("verify", "set", "--", "python3", "-c",
                  "assert open('home.txt').read() == 'right' and open('added').read() == 'other'")
        with self.assertRaisesRegex(ValueError, "테스트 실패"):
            self.publish()
        self.assertEqual(self.git("status", "--porcelain"), b"")
        self.a.write_text("right")
        self.assertTrue(self.publish()["tested"])

    def test_merge_ignores_only_untracked_omc_runtime_churn(self):
        self.a.write_text("worker")
        (self.b.parent / "new.txt").write_text("second")
        job = self.root / ".omc/state/session-end-jobs/discovery.json"
        job.parent.mkdir(parents=True)
        job.write_text("{}")
        session = self.root / ".omc/sessions/active.json"
        session.parent.mkdir()
        validate = safety.validate

        def churn(*args, **kwargs):
            verify = validate(*args, **kwargs)
            job.write_text('{"done":true}')
            session.write_text("{}")
            return verify

        with patch.object(safety, "validate", churn):
            self.assertEqual(self.publish()["count"], 2)
        self.assertEqual(self.file.read_text(), "worker")
        self.undo()
        self.assertEqual(job.read_text(), '{"done":true}')
        self.assertEqual(session.read_text(), "{}")

    def test_merge_scope_keeps_tracked_metadata_and_nonruntime_files(self):
        job = self.root / ".omc/state/record.json"
        job.parent.mkdir(parents=True)
        job.write_text("{}")
        self.git("add", "--", ".omc/state/record.json")
        store = safety.relay.storage(self.root, True)
        for target in (job, self.file, self.root / ".omc/rules.md", self.root / "another.txt"):
            verify = safety.validate(self.root, store, {}, duet=True)
            target.write_text("changed")
            with self.assertRaisesRegex(ValueError, "프로젝트 변경"):
                verify()

    def test_non_duet_checks_still_protect_runtime_state(self):
        job = self.root / ".omc/state/record.json"
        job.parent.mkdir(parents=True)
        job.write_text("{}")
        verify = safety.validate(self.root, safety.relay.storage(self.root, True), {})
        job.write_text("changed")
        with self.assertRaisesRegex(ValueError, "프로젝트 변경"):
            verify()

    def test_preflight_rechecks_both_sources_after_validation(self):
        self.a.write_text("worker")
        validate = safety.validate
        for target in (self.a, self.root / "elsewhere"):
            def drift(*args, **kwargs):
                verify = validate(*args, **kwargs)
                target.write_text("late")
                return verify
            with patch.object(safety, "validate", drift), self.assertRaises(ValueError):
                self.publish()
            self.assertEqual(self.file.read_text(), "one\ntwo\nthree\n")

    def test_staged_deletion_and_untracked_replacement_are_ambiguous(self):
        subprocess.check_call(["git", "rm", "-q", "home.txt"], cwd=self.a.parent)
        self.a.write_text("replacement")
        with self.assertRaises(ValueError):
            self.scan()

    def test_runtime_state_changes_do_not_revoke_worker_confirmation(self):
        self.a.write_text("worker")
        revision = self.scan()["revision"]
        state = self.a.parent / ".omc"
        state.mkdir()
        (state / "events").write_text("local")
        os.mkfifo(state / "stream")
        self.assertEqual(self.scan()["revision"], revision)
        self.publish(revision)
        self.assertEqual(self.file.read_text(), "worker")

    def test_unsupported_files_never_reach_dashboard(self):
        for name, content in [(".env", b"private"), ("image", b"a\0b"),
                              ("data", b"password=private")]:
            file = self.a.parent / name
            file.write_bytes(content)
            with self.assertRaises(ValueError):
                self.scan()
            file.unlink()
        self.a.unlink()
        self.a.symlink_to(self.file)
        with self.assertRaises(ValueError):
            self.scan()

    def test_syntax_failure_does_not_leave_a_directory(self):
        (self.a.parent / "new").mkdir()
        (self.a.parent / "new/bad.py").write_text("return 1")
        with self.assertRaises(ValueError):
            self.publish()
        self.assertFalse((self.root / "new").exists())


if __name__ == "__main__":
    unittest.main()
