"""Native filesystem and hook contracts. Use only disposable profiles."""
import json
import ntpath
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "relay/scripts"
sys.path.insert(0, str(SCRIPTS))
import backups
import relay
import repo_state


class Portable(unittest.TestCase):
    def setUp(self):
        profile = tempfile.TemporaryDirectory()
        self.addCleanup(profile.cleanup)
        self.home = Path(profile.name).resolve()
        self.state = self.home / "개인 기록"
        relay.checked(self.state, directory=True, create=True)
        self.root = self.home / "테스트 작업"
        self.root.mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(HOME=str(self.home), USERPROFILE=str(self.home),
                        GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=self.root, env=self.env, check=True)

    def test_windows_default_owner_is_limited_to_current_token(self):
        import portable_fs
        user, stranger, admins = "S-1-5-21-1001", "S-1-5-21-1002", "S-1-5-32-544"
        self.assertTrue(portable_fs.matches_windows_owner(user, user, admins))
        self.assertTrue(portable_fs.matches_windows_owner(admins, user, admins))
        self.assertFalse(portable_fs.matches_windows_owner(admins, user, user))
        self.assertFalse(portable_fs.matches_windows_owner(stranger, user, admins))
        self.assertFalse(portable_fs.matches_windows_owner(stranger, user, stranger))

    @unittest.skipUnless(os.name == "nt", "requires native Windows security descriptors")
    def test_windows_default_owner_and_inherited_private_acl(self):
        path = self.state / "new.txt"
        path.write_bytes(b"private")
        self.assertTrue(relay.checked(path))
        subprocess.run(["icacls", str(path), "/grant", "*S-1-1-0:(R)"],
                       check=True, stdout=subprocess.DEVNULL)
        with self.assertRaises(ValueError):
            relay.checked(path)

    def test_private_worktree_creation_never_reuses_an_existing_directory(self):
        import portable_fs
        folder = self.state / "always-test"
        portable_fs.mkdir_private(folder, exist_ok=False)
        self.assertTrue(relay.checked(folder, directory=True))
        with self.assertRaises(FileExistsError):
            portable_fs.mkdir_private(folder, exist_ok=False)

    def test_hardlinked_record_is_not_private(self):
        file = self.state / "private"
        backups.atomic(file, b"data", 0o600)
        self.assertTrue(relay.checked(file))
        os.link(file, self.home / "alias")
        with self.assertRaises(ValueError):
            relay.checked(file)

    def test_lock_contention_shared_readers_and_close(self):
        import portable_fs
        fd = portable_fs.lock_folder(self.state, shared=True)
        try:
            os.close(portable_fs.lock_folder(self.state, shared=True, blocking=False))
            with self.assertRaises(BlockingIOError):
                portable_fs.lock_folder(self.state, blocking=False)
            result = subprocess.run([sys.executable, "-B", "-c", """
import os, portable_fs, sys
try:
    os.close(portable_fs.lock_folder(sys.argv[1], blocking=False))
except BlockingIOError:
    sys.exit(7)
""", str(self.state)], cwd=SCRIPTS, timeout=5, env=self.env)
            self.assertEqual(result.returncode, 7)
        finally:
            os.close(fd)
        os.close(portable_fs.lock_folder(self.state, blocking=False))

    def test_nested_git_and_atomic_new_file(self):
        folder = self.root / "하위 폴더"
        folder.mkdir()
        self.assertEqual(relay.repository(folder), self.root)
        file = folder / "파일.txt"
        backups.atomic(file, b"hello\n", 0o600, create_only=True)
        with self.assertRaises(FileExistsError):
            backups.atomic(file, b"changed", 0o600, create_only=True)
        name = "하위 폴더/파일.txt"
        self.assertEqual(backups.read_file(self.root, name), (b"hello\n", 0o600))
        self.assertEqual(repo_state.snapshot(self.root)["files"][name][1][1],
                         backups.digest(b"hello\n"))
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=folder, env=self.env, check=True)
        self.assertEqual(relay.repository(folder), folder)
        self.assertFalse(backups.eligible(self.root, name))

    def test_hook_power_shell_denied_in_guarded_room(self):
        def hook(agent, **event):
            payload = dict(cwd=str(self.root), session_id=agent, turn_id="1", prompt_id="1",
                           hook_event_name="UserPromptSubmit")
            payload.update(event)
            out = subprocess.check_output(
                [sys.executable, "-I", "-S", "-B", str(SCRIPTS/"autosave.py"), agent],
                cwd=self.root, env=self.env, input=json.dumps(payload).encode(), timeout=5)
            return json.loads(out or b"{}").get("hookSpecificOutput", {})

        request = dict(hook_event_name="PreToolUse", tool_name="PowerShell",
                       tool_input={"command":"Set-Content file.txt changed"})
        self.assertEqual(hook("codex", **request), {})
        hook("codex", prompt="$relay live on pair")
        hook("claude-code", prompt="/relay live on pair")
        hook("codex", prompt="시작")
        self.assertEqual(hook("codex", **request).get("permissionDecision"), "deny")

        import portable_fs
        fd = portable_fs.lock_folder(next((self.home / ".relay").iterdir()))
        try:
            result = hook("codex", **request)
            self.assertEqual(result["permissionDecision"], "deny")
            self.assertIn("보호 상태 확인 실패", result["permissionDecisionReason"])
            error = next((self.home / ".relay").rglob(".hook-error"))
            self.assertEqual(json.loads(error.read_bytes())["category"], "timeout")
        finally:
            os.close(fd)

    @unittest.skipUnless(os.name == "nt", "requires Windows ACLs and junctions")
    def test_windows_acl_and_junction(self):
        self.assertTrue(relay.checked(self.state, directory=True))
        subprocess.run(["icacls", str(self.state), "/grant", "*S-1-1-0:(R)"],
                       check=True, stdout=subprocess.DEVNULL)
        with self.assertRaises(ValueError):
            relay.checked(self.state, directory=True)
        link = self.root / "linked"
        subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/j", str(link), str(self.state)],
                       check=True, stdout=subprocess.DEVNULL)
        try:
            with self.assertRaises((ValueError, OSError)):
                backups.read_file(self.root, "linked/child")
        finally:
            link.rmdir()

    def test_windows_path_aliases(self):
        from portable_fs import valid_windows_relative
        self.assertTrue(valid_windows_relative("폴더/파일.txt"))
        for path in ("C:other", "/outside", r"\root", r"safe\..\other", "file:stream",
                     "dir./file", "aux.txt", "COM1", ".git /config", "a/NUL"):
            self.assertFalse(valid_windows_relative(path), path)

    def test_windows_alias_cannot_bypass_pending_guard_or_backup(self):
        import conflicts
        import protect
        records = relay.history(self.root, self.state, create=True)
        with patch.object(os.path, "normcase", ntpath.normcase):
            target = conflicts.identify(self.root, self.root, "Src/Title.txt")
            pending = {"scope:" + target[0]: {"pending": {"until": time.time() + 120}}}
            protect.save(records, {"rooms": {"task": {"guard_files": pending}}}, ".live")
            self.assertTrue(backups.busy(self.root, self.state, "src/title.txt"))
            self.assertFalse(backups.busy(self.root, self.state, "src/other.txt"))
            self.assertEqual(backups.key("scope", "src/title.txt"), backups.key("scope", r"SRC\Title.Txt"))
        if os.name != "nt":
            self.assertNotEqual(backups.key("scope", "x"), backups.key("scope", "X"))

    def test_fingerprint_uses_the_mode_checked_by_peer(self):
        import portable_fs
        name = "script.py"
        path = self.root / name
        path.write_bytes(b"print(42)")
        path.chmod(0o644)
        with patch.object(portable_fs, "mode", return_value=0o600):
            mark = repo_state.fingerprint(self.root, name)
            data, mode = backups.read_file(self.root, name)
            self.assertEqual(mark, [stat.S_IFREG | mode, backups.digest(data)])

    def test_isolated_script_uses_posix_argv(self):
        import script_targets
        (self.root / "src").mkdir()
        (self.root / "src/entry.py").write_text("exec('print(42)')", encoding="utf-8")
        with patch.object(os.path, "relpath", return_value=r"src\entry.py"), patch.object(os, "sep", "\\"):
            with self.assertRaises(script_targets.Isolate) as exc:
                script_targets.inspect("python", ["src/entry.py"], self.root, self.root)
        self.assertEqual(exc.exception.args[0], ["python", "src/entry.py"])
        self.assertEqual(exc.exception.args[1], "src/entry.py")

    def test_history_import_preserves_age_and_closes_before_publication(self):
        import autosave
        import history
        folder = self.state / ".drafts"
        relay.checked(folder, directory=True, create=True)
        records = relay.history(self.root, self.state, create=True)
        key = "abcde1234567"
        source = folder / (key + ".json")
        data = dict(agent="codex", key=key, turns=[dict(request="hello", link="private")])
        data["checksum"] = relay.checksum(data, "")
        autosave.replace(source, json.dumps(data))
        old = int(time.time()) - 3600
        os.utime(source, (old, old))
        opened = []
        make_temp, utime = tempfile.NamedTemporaryFile, os.utime

        def track(*args, **kwargs):
            opened.append(make_temp(*args, **kwargs))
            return opened[-1]

        def exclusive_utime(path, *args, **kwargs):
            if any(str(path) == f.name and not f.closed for f in opened):
                raise PermissionError("Windows sharing violation")
            return utime(path, *args, **kwargs)

        with patch.object(tempfile, "NamedTemporaryFile", track), patch.object(os, "utime", exclusive_utime):
            history.import_auto(self.state, records, key)
        dest = records / ".drafts" / source.name
        self.assertEqual(dest.stat().st_mtime_ns, source.stat().st_mtime_ns)
        self.assertEqual(autosave.read(dest)["turns"], [{"request": "hello"}])
        self.assertTrue(source.exists())
        with self.assertRaises(ValueError):
            history.import_auto(self.state, records, key)
