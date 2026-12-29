"""Exercise the writer protocol without asking the test runner for privileges."""
import base64
import hashlib
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import test_relay

sys.path.insert(0, str(test_relay.SCRIPT.parent))
import writer_service as service
import protect
import relay


class WriterTests(unittest.TestCase):
    git = test_relay.RelayTests.git
    call = test_relay.RelayTests.call

    def setUp(self):
        test_relay.RelayTests.setUp(self)
        self.fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, self.fd)
        self.rows = {".": service.row(self.root.stat()), "home.txt": service.row(self.file.stat())}
        self.writer = service.Writer(self.fd, self.rows, os.getuid())
        self.msg = dict(name="home.txt", expected=hashlib.sha256(b"start").hexdigest(),
                        body=base64.b64encode(b"next").decode())

    def test_compare_before_replace_and_replay(self):
        with self.file.open() as old:
            self.writer.publish(self.msg)
            self.assertEqual(old.read(), "start")
        self.assertEqual(self.file.read_bytes(), b"next")
        with self.assertRaises(ValueError):
            self.writer.publish(self.msg)
        self.assertEqual(self.file.read_bytes(), b"next")

    def test_delete_and_recreate_only_when_missing(self):
        self.writer.publish(dict(self.msg, body=None))
        self.assertFalse(self.file.exists())
        with self.assertRaises(ValueError):
            self.writer.publish(self.msg)
        self.writer.publish(dict(self.msg, expected="missing"))
        self.assertEqual(self.file.read_bytes(), b"next")

    def test_reject_out_of_scope_and_links(self):
        (self.root/"alias").symlink_to(self.file)
        for name in ("alias", "../outside", "/absolute", "./home.txt", ".git/config",
                     "a//b", ".relay-writer", ".claude/config", "other"):
            with self.subTest(name=name), self.assertRaises((ValueError, OSError)):
                self.writer.publish(dict(self.msg, name=name))
        os.link(self.file, self.root/"hard")
        with self.assertRaises(ValueError):
            self.writer.publish(self.msg)
        self.assertEqual(self.file.read_bytes(), b"start")

    def test_failed_replace_leaves_no_temporary(self):
        before = set(self.root.iterdir())
        with patch("writer_service.os.replace", side_effect=OSError):
            with self.assertRaises(OSError):
                self.writer.publish(self.msg)
        self.assertEqual(set(self.root.iterdir()), before)
        self.assertEqual(self.file.read_bytes(), b"start")

    def test_unavailable_service_never_uses_legacy_release(self):
        with patch("pathlib.Path.home",return_value=self.home):
            folder = relay.storage(self.root.resolve(), create=True)
            protect.save(folder, dict(service=True, phase="starting"))
        self.call("protect", "off", ok=False)
        self.assertTrue((folder/".protect").exists())
        self.assertEqual(self.file.read_text(), "start")

    def test_opt_in(self):
        self.assertIn("OFF", self.call("service", "status"))
        self.assertIn("OFF", self.call("protect", "status"))

    def test_client_refuses_an_unpinned_helper(self):
        import writer
        self.assertEqual(hashlib.sha256(Path(service.__file__).read_bytes()).hexdigest(), writer.HELPER)
        with patch("writer.HELPER", "changed"), patch("writer.subprocess.run") as auth:
            with self.assertRaises(ValueError):
                writer.authorize(self.root, self.store, {"generation":"test"}, "start")
            auth.assert_not_called()

    def test_unavailable_service_does_not_fall_back_to_direct_writes(self):
        state = dict(service=True, generation="test")
        with patch("protect.active", return_value=state), patch("writer.rpc", side_effect=ConnectionError):
            self.store.mkdir(mode=0o700)
            protect.save(self.store, state)
            with self.assertRaisesRegex(ValueError, "응답 중단"):
                protect.apply(self.root, self.store, "home.txt", b"other", 0o600, lambda: None)
        self.assertEqual(self.file.read_text(), "start")

    def test_cannot_publish_under_unregistered_or_swapped_directory(self):
        sub = self.root / "sub"
        sub.mkdir()
        msg = dict(self.msg, name="sub/new", expected="missing")
        with self.assertRaises(ValueError):
            self.writer.publish(msg)
        self.rows["sub"] = service.row(sub.stat())
        sub.rename(self.root/"previous")
        sub.mkdir()
        with self.assertRaises(ValueError):
            self.writer.publish(msg)
        self.assertFalse((sub/"new").exists())

    def test_does_not_accept_wrong_owner_or_invalid_content(self):
        wrong = service.Writer(self.fd, self.rows, os.getuid() + 1)
        with self.assertRaises(ValueError):
            wrong.publish(self.msg)
        for body in [b"\0", b"\xff", b"a" * (service.LIMIT + 1)]:
            with self.assertRaises(ValueError):
                self.writer.publish(dict(self.msg, body=base64.b64encode(body).decode()))
        self.assertEqual(self.file.read_text(), "start")

    def test_partial_release_skips_unsealed_subtree(self):
        marker = self.root/service.JOURNAL
        marker.touch()
        self.rows["missing"] = [99, 0, 0o755, True, os.getgid()]
        state = dict(rows=self.rows, uid=os.getuid(), client=os.getuid()+1)
        with patch("writer_service.os.fchown") as change:
            service.release(self.fd, state)
            self.assertTrue(change.called)
        self.assertFalse(marker.exists())

    def test_terminal_does_not_auto_enable_or_replace_other_mode(self):
        with patch("pathlib.Path.home", return_value=self.home):
            folder = relay.storage(self.root.resolve(), create=True)
            protect.save(folder, dict(phase="active"))
        self.call("service", "start", ok=False)
        self.call("service", "stop", ok=False)
        self.assertEqual(protect.load(folder), dict(phase="active"))

    def test_stop_interruption_retains_recovery_state(self):
        import writer
        self.store.mkdir(mode=0o700)
        state = dict(service=True, phase="active", generation="fixture",
                     locks={".":protect.identity(self.root.stat())})
        marker = self.root/service.JOURNAL
        marker.touch()
        with patch("writer.rpc", side_effect=ConnectionRefusedError), patch("writer.authorize") as auth:
            with self.assertRaisesRegex(ValueError, "recover"):
                writer.stop(self.root, self.store, state, False)
            self.assertEqual(protect.load(self.store)["phase"], "stopping")
            auth.assert_not_called()
            auth.side_effect = lambda *args: marker.unlink()
            writer.stop(self.root, self.store, state, True)
            auth.assert_called_once_with(self.root, self.store, state, "recover")
            self.assertIsNone(protect.load(self.store))

    def test_local_socket_denial_reports_no_delivery(self):
        import writer
        with patch("writer.socket.socket.connect", side_effect=PermissionError):
            with self.assertRaisesRegex(ValueError, "요청을 보내지 않았습니다"):
                writer.rpc(self.root, dict(generation="fixture"), "status")
