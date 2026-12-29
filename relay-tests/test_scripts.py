"""Real Bash hook payloads, local runtime files and isolated CLI executions."""
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import unittest

import test_shell


class ScriptTests(unittest.TestCase):
    setUp = test_shell.ShellTests.setUp
    git = test_shell.ShellTests.git
    call = test_shell.ShellTests.call
    fire = test_shell.ShellTests.fire
    pair = test_shell.ShellTests.pair
    start = test_shell.ShellTests.start
    shell = test_shell.ShellTests.shell
    observe = test_shell.ShellTests.observe
    write = test_shell.ShellTests.write
    commit_change = test_shell.ShellTests.commit_change

    def stale(self, commands):
        self.start()
        self.commit_change("cl")
        for cmd in commands:
            with self.subTest(cmd=cmd):
                self.assertTrue(self.shell("cx", cmd))

    def test_python_stale(self):
        self.stale([
            """python3 -c "open('home.txt','w').write('PRIVATE_BODY')" """,
            """python -B -c "from pathlib import Path; p=Path('home.txt'); p.write_text('x')" """,
            """python3.11 -c "import os; os.replace('a', 'home.txt')" """,
            """python -c "import shutil; shutil.copyfile('a','home.txt')" """,
            """python3 -c "open(file='home.txt',mode='r+')" """,
            """python3 - <<'PY'\nfrom pathlib import Path\nPath('home.txt').write_bytes(b'x')\nPY""",
            """python3 <<'PY'\nimport os\nos.remove('home.txt')\nPY""",
        ])

    def test_node_stale(self):
        self.stale([
            """node -e "require('node:fs').writeFileSync('home.txt','x')" """,
            """node --eval "const fs = require('fs'); fs.promises.appendFile('home.txt','x')" """,
            """node -e "const {writeFileSync} = require('fs'); writeFileSync('home.txt','x')" """,
            """node -e "const fs = require('fs'); fs.renameSync('home.txt','other')" """,
            """node -e "require('fs').copyFileSync('other','home.txt')" """,
            """node -e "require('fs').createWriteStream('home.txt')" """,
            """node -e "require('fs').openSync('home.txt','w')" """,
            """node --input-type=module - <<'JS'\nimport fs from 'node:fs/promises'; await fs.writeFile('home.txt','x');\nJS""",
        ])

    def test_script_from_disk_with_subdir_and_quoted_name(self):
        (self.root/"src").mkdir()
        (self.root/"src"/"job one.py").write_text("from pathlib import Path\nPath('home.txt').unlink()")
        (self.root/"script.mjs").write_text("import fs from 'node:fs'; const p='home.txt'; fs.writeFileSync(p,'ok');")
        (self.root/"run.cjs").write_text("require('fs').writeFileSync(require('path').join(__dirname,'home.txt'),'ok')")
        self.stale(["python3 'src/job one.py'","node script.mjs","node run.cjs"])

    def test_unresolved_known_writes_block_without_execution(self):
        self.start()
        for cmd in ["""python3 -c "open(sys.argv[1],'w')" home.txt""",
                    """node -e "require('fs').writeFileSync(process.argv[1],'x')" home.txt""",
                    """python -c "import os; os.chdir('src'); open('p','a')" """,
                    """python3 -c "from pathlib import Path; Path(input()).write_text('x')" """,
                    """node -e "require('fs').writeFileSync('home' + '.txt','x')" """]:
            with self.subTest(cmd=cmd):
                self.assertTrue(self.shell("cl", cmd))

    def test_fresh_or_non_writing_calls(self):
        self.start()
        self.commit_change("cl")
        for cmd in ["""python3 -c "print(open('home.txt').read())" """,
                    """node -e "require('fs').readFileSync('home.txt')" """,
                    """node -e "/* fs.writeFileSync('home.txt','x') */ console.log('writeFileSync()')" """,
                    """python3 -c "print(42) # open('home.txt','w')" """,
                    """python3 -c "open('other.txt','w')" """,
                    """python3 -m unittest discover""", "node --version"]:
            with self.subTest(cmd=cmd):
                self.assertFalse(self.shell("cx", cmd))
        self.observe("cx")
        self.assertFalse(self.shell("cx", """node -e "require('fs').writeFileSync('home.txt','ok')" """))

    def test_relay_home_invocation_and_readonly_calls(self):
        self.start()
        self.observe("cl")
        for command in [
                "python3 -B ~/.codex/skills/relay/scripts/relay.py backup -- home.txt",
                "python3 -B ~/.claude/skills/relay/scripts/relay.py isolate node task.js",
                """python -c "from pathlib import Path; p=Path('home.txt'); s=p.read_text(); p.write_text(s.replace('a','b'))" """,
                """node -e "require('fs').openSync(process.argv[1], 'r')" home.txt"""]:
            with self.subTest(command=command):
                self.assertFalse(self.shell("cl", command))

    def test_semicolonless_node_and_shadowing(self):
        (self.root/"plain.js").write_text("const p='unrelated.txt'\nrequire('fs').writeFileSync(p, 'x')")
        self.start()
        self.commit_change("cx")
        self.assertFalse(self.shell("cl","node plain.js"))
        self.assertTrue(self.shell("cl", """node -e "const p='home.txt'; fs.writeFileSync(p,'x'); {const p='else.txt';}" """))
        self.assertTrue(self.shell("cl", """python3 -c "p='else.txt'\ndef save(p): open(p,'w')\nsave('home.txt')" """))

    def test_path_replace_and_os_alias(self):
        self.stale([
            """python3 -c "from pathlib import Path; (Path('.') / 'home.txt').replace('dest')" """,
            """python3 -c "from os import replace; replace('src','home.txt')" """,
            """python3 -c "from os import replace as publish; publish('src','home.txt')" """,
            """python3 -c "from pathlib import Path as P; p=P('home.txt'); p.replace('dest')" """,
        ])

    def test_scope_and_warn(self):
        self.start()
        self.commit_change("cl")
        cmd = """node -e "require('fs').writeFileSync('home.txt','ok')" """
        self.assertFalse(self.shell("cx", cmd, session="stranger"))
        self.assertTrue(self.shell("cx", cmd))
        self.fire("cx", "$relay live mode warn")
        self.assertFalse(self.shell("cx", cmd))

    def test_inspection_never_runs_code(self):
        self.start()
        for script, code, runtime in [
            ("do.py", "open('marker','w').write('PRIVATE_BODY')", "python3"),
            ("do.js", "require('fs').writeFileSync('marker', 'PRIVATE_BODY')", "node")]:
            (self.root/script).write_text(code)
            self.assertFalse(self.shell("cl", f"{runtime} {script}"))
            self.assertFalse((self.root/"marker").exists())
            state = next(self.store.rglob(".live")).read_text()
            self.assertNotIn("PRIVATE_BODY", state)
            self.assertIn(hashlib.sha256(b"marker").hexdigest(), state)

    def test_backups_and_restore_real_runtimes(self):
        self.start(auto=True)
        for i, (runtime, script, code) in enumerate([
            (sys.executable,"job.py","open('home.txt','w').write('python')"),
            ("node","job.js","require('fs').writeFileSync('home.txt','node')")]):
            if not shutil.which(runtime):
                continue
            (self.root/script).write_text(code)
            cmd = shlex.join([runtime, script])
            old = self.file.read_bytes()
            self.observe("cx")
            self.assertFalse(self.shell("cx", cmd, who=str(i)))
            subprocess.run([runtime, script], cwd=self.root, env=self.env, check=True)
            self.shell("cx", cmd, post=True, who=str(i))
            current = self.file.read_bytes()
            self.assertNotEqual(old, current)
            listing = self.call("backup", "home.txt")
            for value in (old, current):
                self.assertIn(test_shell.sha(value), listing)
            self.call("restore", "home.txt", test_shell.sha(old), "--expect", test_shell.sha(current))
            self.assertEqual(self.file.read_bytes(), old)


class IsolationTests(unittest.TestCase):
    setUp = test_shell.ShellTests.setUp
    git = test_shell.ShellTests.git
    call = test_shell.ShellTests.call

    def test_invalid_runtime_fails_closed(self):
        self.call("isolate", "sh", "-c", "echo x >home.txt", ok=False)
        self.assertEqual(self.file.read_text(), "start")

    @unittest.skipUnless(sys.platform == "darwin", "macOS only")
    def test_disposable_preview(self):
        (self.root/"alias").symlink_to(self.file)
        (self.root/".env").write_text("private")
        (self.root/".gitignore").write_text("ignored\n")
        (self.root/"ignored").write_text("private")
        for runtime, code in [
            ("python3", "from pathlib import Path; assert not any(map(Path.exists,map(Path,['alias','.env','ignored','.git']))); Path('home.txt').write_text('edited')"),
            ("node", "require('fs').writeFileSync('home.txt','edited')")]:
            if not shutil.which(runtime):
                continue
            output = self.call("isolate", runtime, "-c" if runtime=="python3" else "-e", code)
            self.assertIn("home.txt", output)
            self.assertEqual(self.file.read_text(), "start")
            self.assertNotIn("edited", output)

    @unittest.skipUnless(sys.platform == "darwin", "macOS only")
    def test_absolute_path_is_denied(self):
        for runtime, code in [
            ("python3", f"open({str(self.file)!r},'w').write('bad')"),
            ("node", f"require('fs').writeFileSync({json.dumps(str(self.file))},'bad')")]:
            if not shutil.which(runtime):
                continue
            result = self.call("isolate", runtime, "-c" if runtime=="python3" else "-e", code, ok=None)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("PermissionError" if runtime == "python3" else "EPERM", result.stderr)
            self.assertIn("격리 실행 실패", result.stderr)
            self.assertEqual(self.file.read_text(), "start")
