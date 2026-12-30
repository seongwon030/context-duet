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
        with patch.object(sys, "platform", "linux"), patch("shutil.which", return_value="/usr/bin/bwrap"), \
                patch("subprocess.Popen") as popen:
            popen.return_value.__enter__.return_value.wait.return_value = 0
            self.run_shell("true")
            argv = popen.call_args.args[0]
            self.assertEqual(argv[0], "/usr/bin/bwrap")
            self.assertIn("--unshare-all", argv)
            self.assertNotIn(str(self.root), argv)
            self.assertNotIn(str(Path.home()), argv)
            self.assertIn(str(self.base), argv)

    def test_windows_uses_local_offline_container(self):
        with patch.object(sys, "platform", "win32"), patch("shutil.which", return_value="/bin/docker.exe"), \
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
        with patch.object(sys, "platform", "linux"):
            (self.root / "private").write_text("invisible")
            self.run_shell(f'test ! -e "{self.root}/private" && python3 -c "print(42)" && echo ok > result')
            self.assertEqual((self.copy / "result").read_text().strip(), "ok")
            (self.copy / "result").unlink()
            (self.root / "node_modules/local").mkdir(parents=True)
            (self.root / "node_modules/local/index.js").write_text("module.exports=1")
            (self.copy / "index.js").write_text("import local from 'local'")
            files = {"index.js": b"import local from 'local'"}
            webcheck.verify(self.root, self.copy, files, {"index.js": (None, files["index.js"], 0o644)})
            (self.copy / "index.js").write_text("import bad from './missing'")
            with self.assertRaisesRegex(ValueError, "의존성"):
                webcheck.verify(self.root, self.copy, files, {"index.js": (None, files["index.js"], 0o644)})
