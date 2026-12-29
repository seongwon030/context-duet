"""Real hook processes and real CLI restores in temporary Git worktrees."""
import hashlib
import os
import re
import unittest

import test_guard
import test_live


def sha(data):
    return hashlib.sha256(data).hexdigest()


class ShellTests(unittest.TestCase):
    setUp = test_live.LiveTests.setUp
    git = test_live.LiveTests.git
    call = test_live.LiveTests.call
    fire = test_live.LiveTests.fire
    pair = test_live.LiveTests.pair
    start = test_guard.GuardTests.start
    observe = test_guard.GuardTests.observe
    write = test_guard.GuardTests.write
    commit_change = test_guard.GuardTests.commit_change

    def shell(self, agent, cmd, post=False, who="one", **kwargs):
        result = self.fire(agent, kind="PostToolUse" if post else "PreToolUse", raw=True,
                           tool_name="Bash", tool_use_id=who, tool_input={"command": cmd}, **kwargs)
        hook = result.get("hookSpecificOutput", {})
        self.assertIn(hook.get("permissionDecision"), (None, "deny"))
        if hook.get("permissionDecision"):
            self.assertFalse(post)
            self.assertIn("ContextDuet guard", hook["permissionDecisionReason"])
            self.assertNotIn("PRIVATE_BODY", str(hook))
            return True
        return False

    def test_stale_shell_writes(self):
        self.start()
        self.commit_change("cl")
        for cmd in ["echo PRIVATE_BODY >home.txt", "cat > home.txt <<'EOF'\nx\nEOF",
                    "echo z >> 'home.txt'", "printf x | tee -a home.txt",
                    "sed -i '' 's/home/ok/g' home.txt", "sed -i.bak -e 's/x/y/' home.txt",
                    "cp ./x ./home.txt", "mv home.txt ./b", "mv ./b home.txt",
                    "rm -f -- home.txt", "git restore -- home.txt", "git checkout HEAD -- home.txt",
                    "true && /bin/echo test > home.txt", "cd a; echo x > ../home.txt",
                    "echo x > $TARGET", "rm *.txt", "git restore .", "truncate -s 0 home.txt"]:
            with self.subTest(cmd=cmd):
                self.assertTrue(self.shell("cx", cmd))

    def test_readonly_and_unpaired(self):
        self.start()
        self.commit_change("cx")
        for cmd in ["echo 'x > home.txt'", "git status", "cat home.txt", "grep 'a>b' home.txt",
                    "echo x 2>&1", "sed -n '2p' home.txt", "git checkout main", "ls >/dev/null",
                    "cat home.txt > other.txt", "cp home.txt elsewhere", "echo 'rm home.txt'"]:
            with self.subTest(cmd=cmd):
                self.assertFalse(self.shell("cl", cmd))
        self.assertFalse(self.shell("cl", "echo x >home.txt", session="stranger"))

    def test_shell_changes_feed_both_guards_and_recovery(self):
        self.start(auto=True)
        self.observe("cl")
        self.observe("cx")
        command = "printf new > home.txt"
        self.assertFalse(self.shell("cx", command))
        self.file.write_bytes(b"new")
        self.shell("cx", command, True)
        self.fire("cx", "끝", "Stop", raw=True)
        self.assertTrue(self.write("cl"))
        self.assertTrue(self.shell("cl", "echo stale > home.txt"))
        self.observe("cl")
        self.assertFalse(self.shell("cl", "echo ok > home.txt"))

    def test_quoted_path_and_alias(self):
        self.start()
        spaced = self.root / "file name.txt"
        spaced.write_text("old")
        (self.root/"link").symlink_to(spaced)
        self.observe("cl", name=spaced.name)
        spaced.write_text("different")
        for cmd in ["echo 1 > 'file name.txt'", "echo 1 > file\\ name.txt", "echo 1 >link"]:
            self.assertTrue(self.shell("cl", cmd))

    def test_batch_denial_does_not_reserve(self):
        self.start()
        self.commit_change("cx")
        self.assertTrue(self.shell("cl", "echo abc > other; rm home.txt"))
        self.assertFalse(self.shell("cx", "echo def > other", who="second"))

    def test_backup_both_sides_and_restore_with_precondition(self):
        self.start()
        self.commit_change("cl")
        old, new = sha(b"start"), sha(self.file.read_bytes())
        listing = self.call("backup", "home.txt")
        self.assertIn(old, listing)
        self.assertIn(new, listing)
        self.assertNotIn("LATEST_PRIVATE", listing)
        self.file.write_bytes(b"external")
        self.call("restore", "home.txt", old, "--expect", new, ok=False)
        self.assertEqual(self.file.read_bytes(), b"external")
        self.call("restore", "home.txt", new, "--expect", sha(b"external"))
        self.assertEqual(self.file.read_bytes(), b"LATEST_PRIVATE\n")
        self.assertIn(sha(b"external"), self.call("backup", "home.txt"))
        self.call("restore", "home.txt", sha(b"external"), "--expect", new)
        self.assertEqual(self.file.read_bytes(), b"external")

    def test_missing_restore_scope_and_tampering(self):
        self.start()
        self.observe("cl")
        self.shell("cl", "rm home.txt")
        self.file.unlink()
        self.shell("cl", "rm home.txt", True)
        ver = sha(b"start")
        self.git("switch", "-q", "-c", "elsewhere")
        self.call("restore", "home.txt", ver, "--expect", "missing", ok=False)
        self.assertFalse(self.file.exists())
        self.git("switch", "-q", "main")
        self.call("restore", "home.txt", ver, "--expect", "missing")
        self.assertEqual(self.file.read_bytes(), b"start")
        backup = next(self.store.rglob("*.bak"))
        self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
        backup.write_bytes(b"damaged")
        self.file.write_bytes(b"safe")
        self.call("restore", "home.txt", ver, "--expect", sha(b"safe"), ok=False)
        self.assertEqual(self.file.read_bytes(), b"safe")

    def test_exclusions_and_retention(self):
        self.start()
        (self.root/".gitignore").write_text("ignored.txt\n")
        for i, name in enumerate([".env.local","ignored.txt","key.pem","secret.json","config.txt","binary.txt"]):
            f = self.root/name
            f.write_bytes([b"private", b"ignore", b"key", b"secret", b"password=abc", b"\x00"][i])
            self.shell("cl", "rm "+name, who=name)
        self.assertFalse(list(self.store.rglob("*.bak")))
        self.observe("cx")
        for i in range(7):
            self.shell("cx", "echo x >home.txt", who=str(i))
            self.file.write_text(str(i))
            self.shell("cx", "echo x >home.txt", True, who=str(i))
        self.assertEqual(len(list(self.store.rglob("*.bak"))), 5)
        self.assertNotIn(sha(b"start"), self.call("backup","home.txt"))
        self.assertIn(sha(b"6"), self.call("backup","home.txt"))

    def test_unlinked_and_redacted_create_no_backups(self):
        self.fire("cl", "/relay live auto on")
        self.fire("cl", "password=excluded")
        self.shell("cl", "echo abc >home.txt")
        self.assertFalse(list(self.store.rglob("*.bak")))

    def test_restore_rejects_live_reservation_and_symlink(self):
        self.start()
        self.observe("cx")
        self.shell("cx", "echo z >home.txt")
        ver = sha(b"start")
        self.assertIn(ver, self.call("backup", "home.txt"))
        self.file.write_text("z")
        self.call("restore", "home.txt", ver, "--expect", sha(b"z"), ok=False)
        self.shell("cx", "echo z >home.txt", True)
        outside = self.home / "outside"
        outside.write_bytes(b"z")
        self.file.unlink()
        self.file.symlink_to(outside)
        self.call("restore", "home.txt", ver, "--expect", sha(b"z"), ok=False)
        self.assertEqual(outside.read_bytes(), b"z")
        self.assertTrue(self.file.is_symlink())

    def test_quoting_redirections_and_git_pathspecs(self):
        self.start()
        self.commit_change("cx")
        for cmd in ["cp foo home.txt 2>/dev/null", "cp foo home.txt </dev/null", "git restore -- :/",
                    "git restore -- :!ignored.txt", "git checkout '*.txt'", "git -c color.ui=false restore -- home.txt",
                    "git checkout --pathspec-from-file=paths", "if true; then rm home.txt; fi"]:
            with self.subTest(cmd=cmd):
                self.assertTrue(self.shell("cl", cmd))
        self.assertFalse(self.shell("cl", "cat <<'EOF'\nrm home.txt\nEOF"))
        self.assertFalse(self.shell("cl", "cat > sample.txt <<'EOF'\nIt's fine\nEOF"))

    def test_private_json_and_sensitive_alias_never_copied(self):
        self.start()
        for i, field in enumerate(["password", "api_key", "access_token"]):
            name = f"config{i}.json"
            (self.root/name).write_text('{"' + field + '":"p"}')
            self.shell("cx", "rm "+name, who=name)
        (self.root/".env").symlink_to(self.file)
        self.shell("cl", "echo x > .env")
        self.assertFalse(list(self.store.rglob("*.bak")))

    def test_sed_backup_suffix(self):
        self.start()
        path = self.root/"home.txt.bak"
        path.write_text("old")
        self.observe("cl",name=path.name)
        path.write_text("peer updated")
        self.assertTrue(self.shell("cl", "sed -i.bak 's/a/b/' home.txt"))

    def test_restore_rejects_parent_traversal(self):
        self.start()
        self.commit_change("cl")
        (self.root/"link").symlink_to(self.home)
        self.call("restore", "link/../home.txt", sha(b"start"), "--expect", sha(self.file.read_bytes()), ok=False)
        self.assertEqual(self.file.read_bytes(), b"LATEST_PRIVATE\n")
