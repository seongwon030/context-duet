"""End-to-end shell routing and publish checks in disposable Git worktrees."""
import hashlib
import fcntl
import os
import json
from pathlib import Path
import shlex
import shutil
import sys
import unittest

import test_automatic as auto
import test_relay


@unittest.skipUnless(sys.platform == "darwin", "macOS sandbox-exec")
class StrictTests(unittest.TestCase):
    setUp = auto.AutoTests.setUp
    git = auto.AutoTests.git
    call = auto.AutoTests.call
    fire = auto.AutoTests.fire
    pair = auto.AutoTests.pair
    start = auto.AutoTests.start
    observe = auto.AutoTests.observe
    write = auto.AutoTests.write
    commit_change = auto.AutoTests.commit_change
    route = auto.AutoTests.route
    rewrite = auto.AutoTests.rewrite
    invoke = auto.AutoTests.invoke

    def strict(self, project=False):
        self.start(auto=project)
        self.assertIn("strict", self.fire("cx", "$relay live mode strict"))
        self.assertIn("strict", self.fire("cl", "/relay live mode status"))

    def test_mode_is_shared_scoped_and_optional(self):
        self.start()
        self.assertIn("guard", self.fire("cx", "$relay live mode status"))
        self.assertNotIn("updatedInput", self.route("python3 -m builder"))
        self.assertIn("strict", self.fire("cl", "/relay live mode strict"))
        self.assertNotIn("updatedInput", self.route("python3 -m builder",session="other"))
        args = self.rewrite("python3 -m builder")
        self.assertIn("warn", self.fire("cx", "$relay live mode warn"))
        self.assertNotIn("updatedInput", self.route("npm run build"))
        self.fire("cl", "/relay live mode strict")
        self.assertIn("반영 중단", self.invoke(args, False))
        self.assertIn("guard", self.fire("cl", "/relay live mode guard"))
        self.assertNotIn("updatedInput", self.route("npm run build"))

    def test_everything_except_literal_reads_is_routed(self):
        self.strict()
        for cmd in ("cat home.txt", "/bin/cat -- home.txt", "pwd", "ls"):
            result = self.route(cmd)
            self.assertNotEqual(result.get("permissionDecision"), "deny")
            self.assertNotIn('auto_isolate.py',str(result))
        for cmd in ("cat home.txt > copy", "cat $(echo home.txt)", "cat home.txt\ntrue",
                    "ls | tee x", "pwd; echo ok", "cat <(ls)", "ls && touch one",
                    "python3 -m job", "npm run build", "./run", "git status", "env X=1 sh run"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.rewrite(cmd)[-3:], ["/bin/sh", "-c", cmd])
        self.assertNotIn("npm run build", next(self.store.rglob(".live")).read_text())
        self.assertEqual(self.route("").get("permissionDecision"),"deny")

    def test_only_exact_ticket_may_reenter(self):
        self.strict()
        self.observe("cx")
        args = self.rewrite("printf 'one' > home.txt")
        cmd = shlex.join(args)
        self.assertFalse(self.route(cmd))
        for forged in (cmd+"; touch extra", cmd.replace("one","two"), cmd+" $(touch extra)"):
            result = self.route(forged)
            self.assertTrue(result.get("permissionDecision")=="deny" or result.get("updatedInput"))
        self.invoke(args)
        self.assertEqual(self.file.read_text(),"one")
        self.assertEqual(self.route(cmd).get("permissionDecision"),"deny")

    def test_strict_native_edits_and_unlinked_prompt(self):
        self.strict()
        self.commit_change("cl")
        self.assertTrue(self.write("cx"))
        self.fire("cx", "token="+"a"*50, turn="private")
        response = self.route("sh run",turn="private")
        self.assertEqual(response.get("permissionDecision"),"deny")
        self.assertNotIn("a"*50, str(response))

    def test_indirect_python_module_conflict_apply_and_restore(self):
        self.strict(True)
        self.observe("cx")
        self.commit_change("cl")
        (self.root/"entry.py").write_text("import helper\n")
        (self.root/"helper.py").write_text("open('home.txt','a').write('ok')\nopen('other','w').write('side')")
        cmd = "python3 -m entry"
        self.assertIn("충돌", self.invoke(self.rewrite(cmd),False))
        self.assertFalse((self.root/"other").exists())
        self.assertEqual(self.file.read_bytes(),b"LATEST_PRIVATE\n")
        self.observe("cx")
        self.assertIn("반영 2",self.invoke(self.rewrite(cmd)))
        self.assertEqual(self.file.read_text(),"LATEST_PRIVATE\nok")
        self.assertTrue(self.write("cl"))
        previous = hashlib.sha256(b"LATEST_PRIVATE\n").hexdigest()
        self.call("restore","home.txt",previous,"--expect",hashlib.sha256(b"LATEST_PRIVATE\nok").hexdigest())
        self.assertEqual(self.file.read_bytes(),b"LATEST_PRIVATE\n")

    @unittest.skipUnless(shutil.which("npm") and shutil.which("node"),"npm and node")
    def test_npm_indirect_write(self):
        self.strict()
        self.commit_change("cx")
        (self.root/"package.json").write_text(json.dumps({"scripts":{"build":"node index.cjs"}}))
        (self.root/"index.cjs").write_text("require('./other.cjs')")
        (self.root/"other.cjs").write_text("require('fs').appendFileSync('home.txt','from npm')")
        self.assertIn("충돌",self.invoke(self.rewrite("npm run build","cl"),False))
        self.assertEqual(self.file.read_bytes(),b"LATEST_PRIVATE\n")
        self.observe("cl")
        self.invoke(self.rewrite("npm run build","cl"))
        self.assertEqual(self.file.read_text(),"LATEST_PRIVATE\nfrom npm")

    def test_executable_and_compound_failure(self):
        self.strict()
        job = self.root/"tool"
        job.write_text("#!/bin/sh\nprintf done > home.txt\n")
        job.chmod(0o700)
        self.invoke(self.rewrite("./tool && false"),False)
        self.assertEqual(self.file.read_text(),"start")
        self.observe("cx")
        self.invoke(self.rewrite("./tool"))
        self.assertEqual(self.file.read_text(),"done")
        self.invoke(self.rewrite("printf overwrite > "+shlex.quote(str(self.file))),False)
        self.assertEqual(self.file.read_text(),"done")

    def test_strict_damaged_draft_and_lock_contention_fail_closed(self):
        self.strict()
        store = next(self.store.rglob(".live")).parent
        fd = os.open(store.parent,os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            self.assertEqual(self.route("sh run",turn="control").get("permissionDecision"),"deny")
        finally:
            os.close(fd)
        for draft in (store/".drafts").glob("*.json"):
            draft.write_bytes(b"bad")
        self.assertEqual(self.route("sh run").get("permissionDecision"),"deny")

    def test_branch_switch_cannot_drop_strict_mid_turn(self):
        self.strict(True)
        self.git("switch","-q","-c","next")
        for _ in range(2):
            self.assertEqual(self.route("sh run").get("permissionDecision"),"deny")
        self.fire("cx", "new branch",turn="new")
        self.assertFalse(self.route("sh run",turn="new"))

    def test_relay_control_and_recovery_under_strict(self):
        self.strict()
        cli = Path(test_relay.SCRIPT).resolve()
        prefix = f'python3 -B "{cli}" '
        for sub in ("list", "resume", "isolate python3 test.py", "recover --list", "auto status",
                    "send demo --base 0 --agent codex <<'RELAY_JSON'\n{}\nRELAY_JSON"):
            result = self.route(prefix+sub, turn="control")
            self.assertIn("updatedInput",result)
            self.assertNotIn("auto_isolate.py", str(result))
        self.assertEqual(self.route("cat 'home.txt'")["updatedInput"]["command"],"/bin/cat home.txt")
        self.assertEqual(self.route(prefix+"list; echo oops",turn="control").get("permissionDecision"),"deny")
        self.commit_change("cl")
        previous = hashlib.sha256(b"start").hexdigest()
        current = hashlib.sha256(self.file.read_bytes()).hexdigest()
        for sub in ("backup -- 'home.txt'",f"restore --expect {current} -- home.txt {previous}"):
            result = self.route(prefix+sub,turn="control")
            argv = shlex.split(result["updatedInput"]["command"])
            self.assertEqual(argv[:5],[sys.executable,"-I","-S","-B",str(cli)])
            self.assertIn(previous,self.invoke(argv))
        self.assertEqual(self.file.read_text(),"start")

    def test_move_to_discarded_location_is_not_a_deletion(self):
        self.strict()
        self.invoke(self.rewrite('mv home.txt "$HOME"/outside'),False)
        self.assertEqual(self.file.read_text(),"start")

    def test_solo_auto_and_mode_change_during_execution(self):
        self.fire("cx", "$relay live auto on")
        self.fire("cx", "start")
        self.assertIn("strict", self.fire("cx", "$relay live mode strict"))
        args = self.rewrite("echo ready; sleep 1; echo wrong > home.txt")
        import subprocess
        with subprocess.Popen(args,cwd=self.root,env=self.env,stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE,text=True) as p:
            self.assertEqual(p.stdout.readline().strip(),"ready")
            self.fire("cx","$relay live mode guard")
            self.fire("cx","$relay live mode strict")
            p.communicate(timeout=10)
            self.assertNotEqual(p.returncode,0)
        self.assertEqual(self.file.read_text(),"start")
