import json
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "relay/scripts/relay.py"
NOTE = dict(goal="홈 화면 개선", changes="첫 설계", decisions="A안 확정", limits="기록 유지",
            done="웹 구현", attempts="없음", files="home.txt", tests="웹 통과, 기기 미검증",
            next="아이폰 확인")


class RelayTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.root = self.home / "repo space"
        self.root.mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(HOME=str(self.home), USERPROFILE=str(self.home), GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        self.store = self.home / ".relay"
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "relay@example.invalid")
        self.git("config", "user.name", "Relay")
        self.file = self.root / "home.txt"
        self.file.write_text("start")
        self.git("add", "home.txt")
        self.git("commit", "-qm", "start")

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root, env=self.env)

    def call(self, *args, data=None, cwd=None, ok=True):
        p = subprocess.run([sys.executable, "-B", str(SCRIPT), *args], cwd=cwd or self.root,
                           env=self.env, text=True, input=json.dumps(data, ensure_ascii=False),
                           capture_output=True)
        if ok is not None:
            self.assertEqual(p.returncode == 0, ok, p.stderr + p.stdout)
            self.assertNotIn("Traceback", p.stderr)
        return p.stdout + p.stderr if ok is not None else p

    def send(self, name="home", agent="codex", base=0, note=NOTE, **kwargs):
        return self.call("send", *([name] if name else []), "--agent", agent,
                         "--base", str(base), data=note, **kwargs)

    def test_both_directions(self):
        for first, second, cmd in [("codex", "claude-code", "/relay"), ("claude-code", "codex", "$relay")]:
            name = "task-" + first
            self.assertIn(f"{cmd} resume {name}", self.send(name, first))
            self.assertIn("A안 확정", self.call("resume", name))
            note = dict(NOTE, decisions="A안 폐기, B안 확정", changes="B로 전환",
                        refs=["00000000-0000-4000-8000-000000000001:20"])
            self.send(name, second, 1, note)
            result = self.call("resume", name)
            self.assertIn("B안 확정", result)
            self.assertNotIn("A안 확정", result)
            self.assertIn(note["refs"][0], result)
            self.assertIn("2판", result)
        self.assertEqual(len(list(self.store.rglob("*.md"))), 4)

    def test_list_autoname_and_choice(self):
        self.assertIn("없", self.call("list"))
        self.assertFalse(self.store.exists())
        self.assertIn("/relay resume ", self.send(None))
        self.assertIn("A안 확정", self.call("resume"))
        self.send("기록-2")
        menu = self.call("resume", ok=False)
        self.assertIn("기록-2", menu)
        self.assertIn("홈 화면 개선", menu)
        self.assertNotIn("A안 확정", menu)
        self.assertIn("codex", self.call("list"))

    def test_worktree_and_subdir(self):
        self.send()
        subdir = self.root / "sub"
        subdir.mkdir()
        self.assertIn("홈 화면", self.call("resume", cwd=subdir))
        other = self.home / "other"
        self.git("worktree", "add", "-q", "-b", "other", str(other))
        self.assertNotIn("홈 화면", self.call("list", cwd=other))
        self.send(cwd=other, note=dict(NOTE, goal="다른 작업"))
        self.assertNotIn("다른 작업", self.call("resume"))
        self.assertIn("Git", self.call("list", cwd=self.home, ok=False))

    def test_stale_and_racing(self):
        self.send()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda x: self.send(base=1, note=dict(NOTE, changes=x),
                                                        ok=None), ["둘", "셋"]))
        self.assertEqual(sum(p.returncode == 0 for p in results), 1)
        self.assertEqual(len(list(self.store.rglob("*.md"))), 2)
        error = self.send(base=1, ok=False)
        self.assertIn("2판", error)
        self.assertRegex(error, "둘|셋")
        self.assertIn("resume", self.send(ok=False))

    def test_invalid_data_and_private_storage(self):
        for bad in ["../escape", "bad name", "a/b", "a\nb", "."]:
            self.send(bad, ok=False)
        for data in [{}, dict(NOTE, goal=""), dict(NOTE, refs=["guess"]),
                     dict(NOTE, tests="Authorization: Bearer abcdef123456789")]:
            self.send(note=data, ok=False)
        self.send()
        path = next(self.store.rglob("*.md"))
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
        path.write_text("broken")
        self.call("resume", ok=False)
        self.send(base=1, ok=False)

    def test_unsafe_store(self):
        self.store.symlink_to(self.root, target_is_directory=True)
        self.assertIn(".relay", self.send(ok=False))
        self.assertFalse(list(self.root.rglob("*.md")))

    def test_read_only(self):
        self.file.write_text("not committed")
        self.git("add", "home.txt")
        before = self.git("status", "--porcelain")
        index = (self.root / ".git/index").read_bytes()
        self.send()
        self.call("resume")
        self.call("list")
        self.assertEqual(index, (self.root / ".git/index").read_bytes())
        self.assertEqual(before, self.git("status", "--porcelain"))
        self.assertEqual(self.file.read_text(), "not committed")

    def test_git_content_and_ignored(self):
        (self.root / ".git/info/exclude").write_text("skip\n")
        (self.root / "skip").write_text("ignored")
        other = self.root / "다음 작업.txt"
        other.write_text("abcd")
        self.file.write_text("1234")
        self.send()
        (self.root / "skip").write_text("changed")
        self.assertIn("변경 없음", self.call("resume"))
        other.write_text("efgh")
        self.file.write_text("4321")
        out = self.call("resume")
        self.assertIn("home.txt", out.split("--- 이전")[0])
        self.assertIn("다음 작업.txt", out)
        self.assertNotIn("skip", out)
        self.assertNotIn("abcd", next(self.store.rglob("*.md")).read_text().split("\n", 1)[1])

    def test_staged_only(self):
        self.file.write_text("stage 1")
        self.git("add", "home.txt")
        self.file.write_text("final")
        self.send()
        self.file.write_text("stage 2")
        self.git("add", "home.txt")
        self.file.write_text("final")
        self.assertIn("home.txt", self.call("resume").split("--- 이전")[0])

    def test_new_commit_and_branch(self):
        self.send()
        self.git("switch", "-qc", "feature")
        self.assertIn("feature", self.call("resume"))
        (self.root / "committed.txt").write_text("update")
        self.git("add", "committed.txt")
        self.git("commit", "-qm", "update")
        out = self.call("resume")
        self.assertIn("HEAD", out)
        self.assertIn("committed.txt", out)

    def test_unreadable_type(self):
        with self.file.open("wb") as f:
            f.truncate(70 * 1024 * 1024)
        self.send()
        self.assertIn("확인 불가", self.call("resume"))

    def test_unborn_and_deleted(self):
        empty = self.home / "fresh"
        empty.mkdir()
        self.git("init", "-q", str(empty))
        self.send(cwd=empty)
        self.assertIn("변경 없음", self.call("resume", cwd=empty))
        self.send()
        self.file.unlink()
        self.assertIn("home.txt", self.call("resume").split("--- 이전")[0])
        self.send(base=1)
        self.assertIn("변경 없음", self.call("resume"))

    def test_replaced_parent_never_follows_link(self):
        d = self.root / "dir"
        d.mkdir()
        path = d / "secret"
        path.write_text("inside")
        self.git("add", "dir/secret")
        self.git("commit", "-qm", "dir")
        d.rename(self.home / "outside")
        d.symlink_to(self.home / "outside", target_is_directory=True)
        self.send()
        path.write_text("outside changed")
        self.assertNotIn("dir/secret", self.call("resume").split("--- 이전")[0])

    def test_truncated_and_malformed(self):
        self.send()
        path = next(self.store.rglob("*.md"))
        head, body = path.read_text().split("\n", 1)
        path.write_text(head + "\n# 홈 화면 개선\n")
        self.call("resume", ok=False)
        self.send(base=1, ok=False)
        self.send("other")
        raw = json.loads(head[5:-4])
        raw["time"] = 7
        path.write_text("<!-- " + json.dumps(raw) + " -->\n" + body)
        self.call("list", ok=False)

    def test_hidden_changes(self):
        self.git("update-index", "--assume-unchanged", "home.txt")
        self.send()
        self.file.write_text("user update")
        self.assertIn("확인 불가", self.call("resume"))
