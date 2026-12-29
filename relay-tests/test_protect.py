"""Protected worktree tests. All immutable flags are confined to disposable files."""
import hashlib
import os
from pathlib import Path
import shlex
import stat
import subprocess
import sys
import unittest
from unittest import mock

import test_automatic as auto
import test_relay


def sha(data):
    return hashlib.sha256(data).hexdigest()


@unittest.skipUnless(sys.platform == "darwin", "macOS user immutable flags")
class ProtectionTests(unittest.TestCase):
    git = auto.AutoTests.git
    call = auto.AutoTests.call
    fire = auto.AutoTests.fire
    observe = auto.AutoTests.observe
    route = auto.AutoTests.route
    rewrite = auto.AutoTests.rewrite
    invoke = auto.AutoTests.invoke
    write = auto.AutoTests.write

    def setUp(self):
        test_relay.RelayTests.setUp(self)
        self.addCleanup(self.cleanup)

    def cleanup(self):
        for p in [self.root, *self.root.rglob("*")]:
            if not p.is_symlink() and p.stat().st_flags & stat.UF_IMMUTABLE:
                os.chflags(p, p.stat().st_flags & ~stat.UF_IMMUTABLE, follow_symlinks=False)

    def on(self):
        self.assertIn("ON", self.call("protect", "on"))
        self.assertIn("ON", self.call("protect", "status"))

    def terminal(self, cmd, *args, ok=True):
        return self.call("protect", "run", *args, "--", "/bin/sh", "-c", cmd, ok=ok)

    def blocked(self):
        for cmd in ("printf bad > home.txt","mv home.txt moved", "touch surprise"):
            p=subprocess.run(["/bin/zsh","-fc",cmd],cwd=self.root,env=self.env,capture_output=True)
            self.assertNotEqual(p.returncode,0,cmd)

    def test_raw_terminal_and_reversible_permissions(self):
        sub=self.root/"sub"
        sub.mkdir()
        other=sub/"notes"
        other.write_text("text")
        self.file.chmod(0o751)
        before = {p:(p.stat().st_flags,p.stat().st_mode) for p in (sub,other,self.root,self.file)}
        self.assertIn("OFF",self.call("protect","status"))
        self.on()
        self.blocked()
        self.assertRaises(PermissionError,other.write_text,"bad")
        self.assertEqual(self.file.read_text(),"start")
        self.assertIn("OFF",self.call("protect","off"))
        self.assertEqual(before,{p:(p.stat().st_flags,p.stat().st_mode) for p in before})
        other.write_text("allowed")

    def test_terminal_publishes_and_restores_without_live(self):
        self.on()
        self.assertIn("반영 2",self.terminal("printf next > home.txt && printf added > added", "--expect", "home.txt", sha(b"start")))
        self.assertEqual(self.file.read_bytes(),b"next")
        self.blocked()
        self.assertRaises(PermissionError,(self.root/"added").write_text,"oops")
        self.assertIn(sha(b"start"),self.call("backup","home.txt"))
        self.call("restore","home.txt",sha(b"start"),"--expect",sha(b"next"))
        self.assertEqual(self.file.read_bytes(),b"start")
        self.blocked()
        self.call("protect","off")
        self.assertFalse((self.root/"added").stat().st_flags & stat.UF_IMMUTABLE)

    def test_app_and_terminal_conflicts_without_chat_sharing(self):
        self.on()
        for who in ("cx","cl"):
            self.fire(who,"ordinary")
        self.assertTrue(self.write("cl"))
        self.observe("cx")
        self.terminal("printf terminal > home.txt", "--expect", "home.txt", sha(b"start"))
        for who in ("cx","cl"):
            cmd="printf stale > home.txt"
            self.assertIn("충돌",self.invoke(self.rewrite(cmd,who),False))
        self.observe("cl")
        self.invoke(self.rewrite("echo >> home.txt; printf claude >> home.txt","cl"))
        self.assertEqual(self.file.read_bytes(),b"terminal\nclaude")
        self.assertIn("충돌",self.terminal("printf bad > home.txt",ok=False))
        self.terminal("printf bad > home.txt","--expect","home.txt",sha(b"stale"),ok=False)
        self.terminal("printf terminal2 > home.txt","--expect","home.txt",sha(b"terminal\nclaude"))
        self.observe("cx")
        self.invoke(self.rewrite("echo >> home.txt; printf codex >> home.txt"))
        self.assertEqual(self.file.read_bytes(),b"terminal2\ncodex")
        self.blocked()
        self.assertFalse(list(self.store.rglob(".live")))
        self.assertFalse(list(self.store.rglob(".drafts")))

    def test_preexisting_flags_and_links_are_never_taken_over(self):
        other=self.root/"original"
        other.write_text("private")
        os.chflags(other,other.stat().st_flags | stat.UF_IMMUTABLE)
        self.call("protect","on",ok=False)
        self.assertTrue(other.stat().st_flags & stat.UF_IMMUTABLE)
        self.file.write_text("allowed")
        os.chflags(other,other.stat().st_flags & ~stat.UF_IMMUTABLE)
        os.link(other,self.root/"alias")
        self.call("protect","on",ok=False)
        self.file.write_text("still allowed")

    def test_removal_restore_replay_and_session_end(self):
        self.on()
        self.fire("cx","ordinary")
        args=self.rewrite("printf wrong > home.txt")
        self.fire("cx","done",kind="Stop",raw=True)
        self.invoke(args,False)
        self.assertEqual(self.file.read_bytes(),b"start")
        self.terminal("rm home.txt", "--expect", "home.txt", sha(b"start"))
        self.assertFalse(self.file.exists())
        self.call("restore","home.txt",sha(b"start"),"--expect","missing")
        self.blocked()
        self.fire("cl","ordinary")
        args=self.rewrite("touch unwanted","cl")
        self.call("protect","off")
        self.invoke(args,False)
        self.assertFalse((self.root/"unwanted").exists())

    def test_last_nested_file_delete_and_restore(self):
        folder = self.root/"source"
        folder.mkdir()
        target = folder/"last"
        target.write_bytes(b"original")
        self.on()
        self.terminal("rm source/last", "--expect", "source/last", sha(b"original"))
        self.assertIn("ON", self.call("protect","status"))
        self.call("restore","source/last",sha(b"original"),"--expect","missing")
        self.assertEqual(target.read_bytes(), b"original")
        self.assertRaises(PermissionError,target.write_text,"bad")

    def test_failed_script_and_branch_switch_leave_flags_intact(self):
        self.on()
        self.terminal("echo failed > home.txt; false",ok=False)
        self.git("symbolic-ref","HEAD","refs/heads/other")
        self.terminal("echo failed > home.txt",ok=False)
        self.assertEqual(self.file.read_text(),"start")
        self.blocked()
        self.call("protect","off")
        self.file.write_text("released")

    def test_stop_even_after_switch_and_reused_turn_id(self):
        self.on()
        self.fire("cx","first")
        args = self.rewrite("printf bad > home.txt")
        self.git("symbolic-ref","HEAD","refs/heads/other")
        self.fire("cx","done",kind="Stop",raw=True)
        self.git("symbolic-ref","HEAD","refs/heads/main")
        self.invoke(args,False)
        self.fire("cx","next")
        self.invoke(args,False)
        self.assertEqual(self.file.read_text(),"start")

    def test_transfer_flags_and_validate_before_restore(self):
        os.chflags(self.file, self.file.stat().st_flags | stat.UF_HIDDEN)
        self.on()
        self.terminal("printf next > home.txt", "--expect", "home.txt", sha(b"start"))
        self.assertTrue(self.file.stat().st_flags & stat.UF_HIDDEN)
        next(self.store.glob("*/.protect-room")).write_text("{}")
        self.call("restore","home.txt",sha(b"start"),"--expect",sha(b"next"),ok=False)
        self.assertEqual(self.file.read_bytes(),b"next")
        self.call("protect","off")
        self.assertTrue(self.file.stat().st_flags & stat.UF_HIDDEN)

    def test_activation_detects_new_paths_and_rolls_back(self):
        sys.path.insert(0,str(test_relay.SCRIPT.parent))
        try:
            import protect
            import autosave
        finally:
            sys.path.pop(0)
        folder=self.home/"storage"
        folder.mkdir(mode=0o700)
        original=protect.flag
        def add_file(root,name,expected,enable):
            if enable and name==".":
                (root/"arrived.txt").write_text("new")
            original(root,name,expected,enable)
        with mock.patch.object(protect,"flag",add_file):
            with self.assertRaises(ValueError):
                protect.activate(self.root.resolve(),folder)
        self.file.write_text("free")
        self.assertFalse((folder/".protect").exists())

    def test_only_validate_under_lock_and_recover_relock_error(self):
        sys.path.insert(0,str(test_relay.SCRIPT.parent))
        try:
            import protect
            import autosave
        finally:
            sys.path.pop(0)
        self.on()
        folder=next(self.store.glob("*/.protect")).parent
        def validate():
            self.assertTrue(self.file.stat().st_flags & stat.UF_IMMUTABLE)
            self.assertTrue(self.root.stat().st_flags & stat.UF_IMMUTABLE)
        original=protect.flag
        def fail(root,name,expected,enable):
            if enable and name=="home.txt":
                raise OSError("simulated relock failure")
            original(root,name,expected,enable)
        with mock.patch.object(protect,"flag",fail):
            with self.assertRaisesRegex(ValueError,"복구"):
                protect.apply(self.root.resolve(),folder,"home.txt",b"next",0o600,validate)
        self.call("protect","status",ok=False)
        self.call("protect","off")
        self.file.write_text("released")
