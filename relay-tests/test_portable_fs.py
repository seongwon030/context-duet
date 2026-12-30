"""Native filesystem and hook contracts. Use only disposable profiles."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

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
