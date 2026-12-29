"""Read rules, independent merging, durable batch aborts and project recovery."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

import test_automatic as auto
import test_relay

sys.path.insert(0, str(test_relay.SCRIPT.parent))
import protect
import relay


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Safety(unittest.TestCase):
    git = auto.AutoTests.git
    call = auto.AutoTests.call
    fire = auto.AutoTests.fire
    observe = auto.AutoTests.observe
    route = auto.AutoTests.route
    rewrite = auto.AutoTests.rewrite
    invoke = auto.AutoTests.invoke
    write = auto.AutoTests.write
    pair = auto.AutoTests.pair
    start = auto.AutoTests.start

    def setUp(self):
        test_relay.RelayTests.setUp(self)
        self.root = self.root.resolve()
        self.file = self.root/"home.txt"
        self.addCleanup(self.release)

    def release(self):
        if list(self.store.glob("*/.protect")):
            self.call("protect", "off", ok=None)

    def terminal(self, command, *names, ok=True):
        expect = []
        for name in names:
            expect.extend(["--expect", name, sha((self.root/name).read_bytes())])
        return self.call("protect", "run", *expect, "--", "/bin/sh", "-c", command, ok=ok)

    def test_first_read_required_both_clients(self):
        self.start()
        for agent in ("cx", "cl"):
            self.assertTrue(self.write(agent))
        self.observe("cl")
        self.assertFalse(self.write("cl"))
        self.assertFalse(self.write("cx",name="new"))

    def test_unread_write_rejected_even_before_peer_arrives(self):
        self.call("protect","on")
        self.fire("cx","edit")
        self.assertIn("충돌", self.invoke(self.rewrite("echo lost > home.txt"),False))
        self.terminal("echo lost > home.txt",ok=False)
        self.assertEqual(self.file.read_text(),"start")
        self.terminal("echo changed > home.txt","home.txt")

    def test_reread_does_not_authorize_erasing_peer_addition(self):
        self.file.write_text("one\ntwo\n")
        self.call("protect","on")
        self.terminal("echo feature >> home.txt","home.txt")
        self.fire("cl","edit")
        self.observe("cl")
        self.assertIn("충돌", self.invoke(self.rewrite("printf 'new\\ntwo\\n' > home.txt","cl"),False))
        self.assertEqual(self.file.read_text(),"one\ntwo\nfeature\n")

    def test_snapshot_restore_refuses_drift_and_preserves_exclusions(self):
        (self.root/".env").write_text("not for the archive")
        self.call("protect","on")
        old=self.call("snapshot","save").split()[1]
        self.terminal("echo v2 > home.txt; echo added > added","home.txt")
        new=self.call("snapshot","status").split()[1]
        self.call("snapshot","restore",old,"--expect",old,ok=False)
        self.assertTrue((self.root/"added").exists())
        self.call("snapshot","restore",old,"--expect",new)
        self.assertFalse((self.root/"added").exists())
        self.assertEqual(self.file.read_bytes(),b"start")
        self.assertIn(new,self.call("snapshot","list"))
        self.assertFalse(any(b"not for the archive" in f.read_bytes()
                             for f in self.store.rglob("*") if f.is_file()))

    def test_independent_merge_and_conflicting_lines(self):
        import safety
        base=b"a\nb\nc\nd\n"
        self.assertEqual(safety.merge(base,b"A\nb\nc\nd\n",b"a\nb\nc\nD\n"),b"A\nb\nc\nD\n")
        with self.assertRaises(ValueError):
            safety.merge(base,b"A\nb\nc\nd\n",b"other\nb\nc\nd\n")

    def test_candidate_dependency_and_explicit_test(self):
        api=self.root/"api.py"
        api.write_text("VERSION = 1\n")
        (self.root/"client.py").write_text("from api import VERSION\n")
        self.call("protect","on")
        self.assertIn("client.py",self.terminal("echo 'NEW = 2' > api.py","api.py",ok=False))
        self.call("verify","set","--","python3","-c","from api import VERSION; assert VERSION == 3")
        self.terminal("echo 'VERSION = 2' > api.py","api.py",ok=False)
        self.assertEqual(api.read_text(),"VERSION = 1\n")
        self.terminal("echo 'VERSION = 3' > api.py","api.py")
        self.assertEqual(api.read_text(),"VERSION = 3\n")

    def test_interrupted_batch_recovered_by_another_process(self):
        import transaction
        self.call("protect","on")
        folder=next(self.store.glob("*/.protect")).parent
        change={"home.txt":(b"start",b"broken",0o644),"other":(None,b"new",0o600)}
        original=protect.apply
        def interrupt(*args,**kwargs):
            original(*args,**kwargs)
            raise SystemExit()
        with patch("protect.apply",interrupt), self.assertRaises(SystemExit):
            transaction.commit(self.root,folder,change)
        self.assertEqual(self.file.read_text(),"broken")
        self.terminal("touch something",ok=False)
        self.call("transaction","recover")
        self.assertEqual(self.file.read_text(),"start")
        self.assertFalse((folder/".transaction").exists())

    def test_restore_never_deletes_previously_excluded_file_or_hidden_state(self):
        config = self.root/"config.txt"
        config.write_text("password=fake-for-test")
        old = self.call("snapshot","save").split()[1]
        config.write_text("safe")
        hidden = self.root/".local-state"
        hidden.write_text("state")
        self.file.write_text("new")
        current = self.call("snapshot","status").split()[1]
        self.call("snapshot","restore",old,"--expect",current)
        self.assertEqual(self.file.read_text(),"start")
        self.assertEqual(config.read_text(),"safe")
        self.assertEqual(hidden.read_text(),"state")

    def test_repeated_and_single_line_contributions(self):
        self.call("protect","on")
        self.terminal("echo feature > home.txt","home.txt")
        self.fire("cx","first")
        self.observe("cx")
        self.invoke(self.rewrite("echo erased > home.txt"),False)
        self.terminal("echo second >> home.txt","home.txt")
        self.observe("cx")
        self.invoke(self.rewrite("echo second > home.txt"),False)
        self.invoke(self.rewrite("echo third >> home.txt"))
        self.assertEqual(self.file.read_text(),"feature\nsecond\nthird\n")

    def test_new_bad_import_and_invalid_python_rejected(self):
        import safety
        old={"api.py":b"v = 1\n"}
        for data in (b"from api import typo",b"return 1"):
            with self.assertRaises(ValueError):
                safety.dependencies(old, dict(old, **{"client.py":data}),{"client.py"})

    def test_transition_checks_content_even_when_inode_stays_same(self):
        original=protect.flag
        def mutate(root,name,expected,on):
            if name=="home.txt" and on:
                self.file.write_text("external")
            original(root,name,expected,on)
        state=self.home/"private"
        state.mkdir(mode=0o700)
        with patch.object(protect,"flag",mutate), self.assertRaises(ValueError):
            protect.activate(self.root,state)
        self.assertEqual(self.file.read_text(),"external")
        self.assertFalse((state/".protect").exists())

    def test_script_stop_during_project_tests_revokes_publication(self):
        self.call("protect","on")
        self.call("verify","set","--","python3","-c","import time;time.sleep(2.8)")
        self.fire("cx","request")
        self.observe("cx")
        args=self.rewrite("printf premature > home.txt")
        with subprocess.Popen(args,cwd=self.root,env=self.env,stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE,text=True) as process:
            import time
            time.sleep(1)
            self.fire("cx","end",kind="Stop",raw=True)
            process.communicate(timeout=8)
            self.assertNotEqual(process.returncode,0)
        self.assertEqual(self.file.read_text(),"start")

    def test_abort_never_reverts_a_later_unattempted_file(self):
        import transaction
        state=self.home/"private"
        state.mkdir(mode=0o700)
        other=self.root/"other"
        batch={"home.txt":(b"start",b"batch",0o644),"other":(None,b"new",0o600)}
        original=protect.apply
        def interrupt(*a,**kw):
            original(*a,**kw)
            other.write_bytes(b"new")
            raise SystemExit
        with patch.object(protect,"apply",interrupt), self.assertRaises(SystemExit):
            transaction.commit(self.root,state,batch)
        transaction.recover(self.root,state)
        self.assertEqual(self.file.read_text(),"start")
        self.assertEqual(other.read_bytes(),b"new")
