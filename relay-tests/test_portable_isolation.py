"""Portable verification boundaries and optional local-engine smoke tests."""
from contextlib import redirect_stdout
from io import StringIO
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import test_relay

sys.path.insert(0, str(test_relay.SCRIPT.parent))
import backups
import isolate
import protect
import safety
import webcheck
import writer


class Isolation(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="duet 한글 ")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve() / "repo"
        self.root.mkdir()
        self.base = self.root.parent / "작업 폴더"
        self.copy = self.base / "project"
        self.copy.mkdir(parents=True)

    def run_shell(self, command):
        args = SimpleNamespace(runtime="/bin/sh", arguments=["-c", command])
        isolate.launch(self.root, self.base, self.copy, "/bin/sh", args, quiet=True)

    def test_no_engine_never_runs_command(self):
        for system in ("linux", "win32"):
            with self.subTest(system), patch.object(sys, "platform", system), patch("shutil.which", return_value=None):
                with self.assertRaisesRegex(ValueError, "Docker|Bubblewrap"):
                    self.run_shell("echo failed > escaped")
                self.assertFalse((self.copy / "escaped").exists())

    def test_static_checks_without_engine_and_no_unverified_publish(self):
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=self.root, check=True)
        source = self.root / "src" / "한 글.py"
        source.parent.mkdir()
        source.write_bytes(b"value = 1")
        changes = {"src/한 글.py": (b"value = 1", b"value = 2", 0o644)}
        with patch.object(sys, "platform", "win32"), patch("shutil.which", return_value=None):
            safety.validate(self.root, self.base, changes)()
            with self.assertRaisesRegex(ValueError, "구문"):
                safety.validate(self.root, self.base, {"src/한 글.py": (b"value = 1", b"value =", 0o644)})
            with self.assertRaisesRegex(ValueError, "Docker"):
                safety.validate(self.root, self.base, {"edit.js": (None, b"let ok = true", 0o644)})
            config = {"scope": backups.scope(self.root), "argv": ["python3", "-m", "unittest"]}
            with patch.object(protect, "load", return_value=config), self.assertRaisesRegex(ValueError, "Docker"):
                safety.validate(self.root, self.base, changes)
        self.assertEqual(source.read_bytes(), b"value = 1")

    def test_lock_verification_accepts_only_clean_crlf_checkout_and_retains_original(self):
        def git(*args):
            return subprocess.check_output(["git", *args], cwd=self.root)

        git("init", "-q", "-b", "main")
        name = "package-lock.json"
        path = self.root / name
        crlf = b'{\r\n  "packages": {}\r\n}\r\n'
        path.write_bytes(crlf)
        (self.root / ".gitattributes").write_bytes(b"package-lock.json text eol=crlf\n")
        git("add", ".")
        git("-c", "user.name=Fixture", "-c", "user.email=test@example.invalid",
            "-c", "commit.gpgSign=false", "commit", "-qm", "lock")
        self.assertEqual(git("show", "HEAD:" + name), b'{\n  "packages": {}\n}\n')
        self.assertEqual(git("status", "--porcelain", "--", name), b"")
        changes = {"package.json": (b"{}", b'{"version":"2.0.0"}', 0o644)}
        generated = b'{"version":"2.0.0","packages":{}}\n'

        def generate(root, base, copy, executable, args, quiet):
            (copy / name).write_bytes(generated)

        with patch.object(isolate, "launch", side_effect=generate):
            webcheck.prepare_lock(self.root, changes)
        self.assertEqual(changes[name][:2], (crlf, generated))
        self.assertEqual(path.read_bytes(), crlf)

        # Even if porcelain hides a change, compare the actual candidate to HEAD.
        git("update-index", "--assume-unchanged", name)
        for drift in (crlf.replace(b"packages", b"changed"), crlf.replace(b"\r\n", b"\n", 1)):
            path.write_bytes(drift)
            self.assertEqual(git("status", "--porcelain", "--", name), b"")
            with self.assertRaisesRegex(ValueError, "원본 package-lock"):
                webcheck.prepare_lock(self.root, {"package.json": changes["package.json"]})

    def test_mac_only_commands_never_report_on(self):
        with patch.object(sys, "platform", "win32"):
            with self.assertRaisesRegex(ValueError, "macOS"):
                writer.run(self.root, self.base, "start")
            with self.assertRaisesRegex(ValueError, "macOS"):
                protect.run(self.root, self.base, SimpleNamespace(action="on"))
            with redirect_stdout(StringIO()) as out:
                writer.run(self.root, self.base, "status")
                protect.run(self.root, self.base, SimpleNamespace(action="status"))
            self.assertEqual(out.getvalue().count("OFF"), 2)

    def test_linux_does_not_mount_repo_or_home(self):
        with patch.object(sys, "platform", "linux"), patch("shutil.which", return_value=str(self.base / "bwrap")), \
                patch("subprocess.Popen") as popen:
            popen.return_value.__enter__.return_value.wait.return_value = 0
            self.run_shell("true")
            argv = popen.call_args.args[0]
            self.assertEqual(argv[0], str(self.base / "bwrap"))
            self.assertIn("--unshare-all", argv)
            self.assertNotIn(str(self.root), argv)
            self.assertNotIn(str(Path.home()), argv)
            self.assertIn(str(self.base), argv)

    def test_windows_uses_local_offline_container(self):
        with patch.object(sys, "platform", "win32"), patch("shutil.which", return_value=str(self.base / "docker.exe")), \
                patch("subprocess.Popen") as popen:
            popen.return_value.__enter__.return_value.wait.return_value = 0
            self.run_shell("echo ok")
            argv = popen.call_args.args[0]
            self.assertIn("--network=none", argv)
            self.assertIn("--pull=never", argv)
            self.assertIn("--cap-drop=ALL", argv)
            self.assertIn("--read-only", argv)
            self.assertIn("--security-opt=no-new-privileges", argv)
            self.assertIn("npipe:////./pipe/docker_engine", argv)
            self.assertNotIn(str(self.root), " ".join(argv))
            self.assertEqual(argv[-3:], ["/bin/sh", "-c", "echo ok"])

    @unittest.skipUnless(os.getenv("DUET_TEST_ENGINE"), "requires a local Linux container or bwrap")
    def test_real_engine(self):
        with patch.object(sys, "platform", "win32" if os.name == "nt" else "linux"):
            (self.root / "private").write_text("invisible")
            self.run_shell(f'test ! -e "{self.root}/private" && python3 -c "print(42)" && echo ok > result')
            self.assertEqual((self.copy / "result").read_text().strip(), "ok")
            (self.copy / "result").unlink()
            (self.root / "node_modules/local").mkdir(parents=True)
            (self.root / "node_modules/local/index.js").write_text("module.exports=1")
            (self.copy / "index.js").write_text("import local from 'local'")
            files = {"index.js": b"import local from 'local'"}
            changes = {"index.js": (None, files["index.js"], 0o644)}
            packages = webcheck.verify(self.root, self.copy, files, changes)
            args = SimpleNamespace(runtime="/bin/sh", command=["node", "-e",
                "require('fs').writeFileSync(require.resolve('local'),'changed')"], packages=packages)
            with self.assertRaisesRegex(ValueError, "프로젝트"):
                isolate.launch(self.root, self.base, self.copy, "/bin/sh", args, quiet=True)
            self.assertEqual((self.root / "node_modules/local/index.js").read_text(), "module.exports=1")
            (self.copy / "node_modules").rmdir()
            (self.copy / "index.js").write_text("import bad from './missing'")
            with self.assertRaisesRegex(ValueError, "의존성"):
                webcheck.verify(self.root, self.copy, files, changes)
