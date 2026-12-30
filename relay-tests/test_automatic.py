"""Exercise real hook routing, isolated execution, and live conflict checks."""
import fcntl
import hashlib
import os
import shlex
import shutil
import subprocess
import sys
import time
import unittest

import test_shell


class AutoTests(unittest.TestCase):
    setUp = test_shell.ShellTests.setUp
    git = test_shell.ShellTests.git
    call = test_shell.ShellTests.call
    fire = test_shell.ShellTests.fire
    pair = test_shell.ShellTests.pair
    start = test_shell.ShellTests.start
    observe = test_shell.ShellTests.observe
    write = test_shell.ShellTests.write
    commit_change = test_shell.ShellTests.commit_change

    def route(self, cmd, who="cx", **kw):
        out = self.fire(who, raw=True, kind="PreToolUse", tool_name="Bash",
                        tool_input={"command":cmd}, tool_use_id="test", **kw)
        return out.get("hookSpecificOutput", {})

    def rewrite(self, cmd, who="cx"):
        result = self.route(cmd, who)
        self.assertIn("updatedInput",result)
        if who == "cl":
            self.assertNotIn("permissionDecision", result)
        else:
            self.assertEqual(result.get("permissionDecision"), "allow")
        args = shlex.split(result["updatedInput"]["command"])
        self.assertTrue(any(x.endswith("/auto_isolate.py") for x in args))
        return args

    def invoke(self, args, success=True):
        r = subprocess.run(args, cwd=self.root, env=self.env, text=True,
                           capture_output=True, timeout=12)
        self.assertEqual(r.returncode == 0, success, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def test_dynamic_inline_files_and_scope(self):
        self.start()
        for cmd in [
            """python3 -c "exec('print(42)')" """,
            """python -c "from subprocess import run as go; go(['true'])" """,
            """python3 - <<'PY'\nimport os\nos.system('true')\nPY""",
            """node -e "new Function('return 1')()" """,
            """node -e "require('child_process').execSync('true')" """,
            """node -e "eval('1+1')" """,
        ]:
            with self.subTest(cmd=cmd):
                self.rewrite(cmd, "cl")
        cmd = """python3 -c "eval('1+1')" """
        self.assertNotIn("updatedInput", self.route(cmd, session="stranger"))
        self.assertEqual(self.route("echo x && "+cmd).get("permissionDecision"),"deny")
        self.assertEqual(self.route(cmd+" > other.txt").get("permissionDecision"),"deny")
        self.assertNotIn("updatedInput",self.route("""python -c "print('exec(42)')" """))
        self.assertNotIn("updatedInput",self.route("""node -e "console.log('eval(42)')" """))
        self.assertNotIn("updatedInput",self.route("""python3 -c "open('a','w')" """))

    def test_no_hook_execution_or_script_leak(self):
        self.start()
        (self.root/"work.py").write_text("""exec("open('marker','w').write('PRIVATE_BODY')")""")
        self.observe("cx")
        args=self.rewrite("python3 work.py")
        self.assertFalse((self.root/"marker").exists())
        self.assertNotIn("PRIVATE_BODY", next(self.store.rglob(".live")).read_text())
        self.invoke(args+["extra"],False)
        self.fire("cx","$relay live off")
        self.invoke(args,False)
        self.assertFalse((self.root/"marker").exists())

    def test_automatic_solo_and_runtime(self):
        self.fire("cx", "$relay live auto on")
        self.fire("cx", "시작")
        cmd = """python3 -c "import os; os.spawnvp(0,'true',['true'])" """
        self.assertEqual(self.route("true && "+cmd).get("permissionDecision"), "deny")
        self.assertIn("/usr/bin/python3", self.rewrite("/usr/bin/"+cmd))

    def test_warn_keeps_static_backup_and_revokes_job(self):
        self.start()
        cmd = """python3 -c "import subprocess; subprocess.run(['true']); open('home.txt','w')" """
        args = self.rewrite(cmd)
        self.fire("cl", "/relay live mode warn")
        self.assertNotIn("updatedInput", self.route(cmd))
        self.assertIn(hashlib.sha256(b"start").hexdigest(), self.call("backup","home.txt"))
        self.invoke(args, False)
        self.assertEqual(self.file.read_text(), "start")

    def test_busy_live_lock_does_not_run_dynamic_script(self):
        self.start()
        fd = os.open(next(self.store.rglob(".live")).parent.parent, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            self.assertEqual(self.route("""python3 -c "exec('print(1)')" """).get("permissionDecision"), "deny")
        finally:
            os.close(fd)

    @unittest.skipUnless(sys.platform == "darwin", "macOS")
    def test_ticket_consumed_on_error_and_incomplete_tree_rejected(self):
        self.start()
        args = self.rewrite("""python3 -c "exec('print(12345)'); exit(1)" """)
        self.assertIn('12345', self.invoke(args, False))
        self.assertNotIn('12345', self.invoke(args, False))
        for suffix in ("os.mkdir('.git')", "os.mkdir('hidden'); os.chmod('hidden',0)"):
            (self.root/'job.py').write_text("""import os
exec("open('home.txt','w').write('bad')")
""" + suffix)
            self.invoke(self.rewrite('python3 job.py'),False)
            self.assertEqual(self.file.read_text(), "start")

    @unittest.skipUnless(sys.platform == "darwin", "macOS")
    def test_dynamic_exec_apply_then_restore_and_no_replay(self):
        self.start(auto=True)
        (self.root/"job.py").write_text("""exec("open('home.txt','w').write('updated')")""")
        self.observe("cx")
        args=self.rewrite("python3 job.py")
        self.assertIn("반영",self.invoke(args))
        self.assertEqual(self.file.read_bytes(),b"updated")
        self.invoke(args,False)
        self.assertTrue(self.write("cl"))
        self.call("restore","home.txt",hashlib.sha256(b"start").hexdigest(),
                  "--expect",hashlib.sha256(b"updated").hexdigest())
        self.assertEqual(self.file.read_bytes(),b"start")

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("node"), "macOS node")
    def test_node_child_stale_rejected_then_fresh_allowed(self):
        self.start()
        self.observe('cl')
        self.commit_change('cx')
        (self.root/'job.cjs').write_text("""require('node:child_process').execFileSync(process.execPath, ['-e', "require('fs').appendFileSync('home.txt','node')"])""")
        msg = self.invoke(self.rewrite("node job.cjs","cl"),False)
        self.assertIn("충돌", msg)
        self.assertEqual(self.file.read_bytes(),b"LATEST_PRIVATE\n")
        self.observe('cl')
        self.invoke(self.rewrite("node job.cjs","cl"))
        self.assertEqual(self.file.read_bytes(),b"LATEST_PRIVATE\nnode")

    @unittest.skipUnless(sys.platform == "darwin", "macOS")
    def test_race_holds_whole_batch(self):
        self.start()
        (self.root/'job.py').write_text("""import time
print('ready',flush=True)
time.sleep(.8)
exec("open('a.txt','w').write('do not apply')")
open('home.txt','w').write('updated')
""")
        self.observe("cx")
        args=self.rewrite("python3 job.py")
        with subprocess.Popen(args, cwd=self.root, env=self.env, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True) as proc:
            self.assertEqual(proc.stdout.readline().strip(), "ready")
            self.file.write_text("external")
            out,err=proc.communicate(timeout=10)
            self.assertNotEqual(proc.returncode,0)
            self.assertIn("충돌",out+err)
        self.assertFalse((self.root/'a.txt').exists())
        self.assertEqual(self.file.read_text(),"external")

    @unittest.skipUnless(sys.platform == "darwin", "macOS")
    def test_failed_child_or_unsafe_target_holds_all(self):
        self.start()
        for suffix in ("raise RuntimeError('fail')", "open('.env','w').write('private')",
                       "import os; os.symlink('home.txt','link')"):
            (self.root/'job.py').write_text("""exec("open('home.txt','w').write('bad')")\n"""+suffix)
            self.invoke(self.rewrite("python3 job.py"),False)
            self.assertEqual(self.file.read_text(),'start')
        self.assertFalse((self.root/'.env').exists())

    @unittest.skipUnless(sys.platform == "darwin", "macOS")
    def test_create_and_remove_with_backup(self):
        self.start()
        (self.root/'job.py').write_text("""import subprocess,sys
subprocess.run([sys.executable,'-c',"import os; os.unlink('home.txt'); open('new.txt','w').write('new')"],check=True)
""")
        self.observe("cx")
        self.invoke(self.rewrite("python3 job.py"))
        self.assertFalse(self.file.exists())
        self.assertEqual((self.root/'new.txt').read_text(),'new')
        self.call("restore","home.txt",hashlib.sha256(b"start").hexdigest(),"--expect","missing")
        self.assertEqual(self.file.read_text(),"start")
