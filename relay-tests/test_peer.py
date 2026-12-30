import hashlib
import os
from pathlib import Path
import sys
import unittest

import test_always

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "relay/scripts"))
import always
import peer
import protect
from repo_state import fingerprint


class PeerTests(unittest.TestCase):
    git = test_always.AlwaysTests.git

    def setUp(self):
        test_always.AlwaysTests.setUp(self)
        (self.root / "NOTES.md").write_text("# 작업 결정\n기록 전\n## 공통\n")
        (self.root / "api.py").write_text('def emit(rows, after):\n    return {"items": rows}\n')
        (self.root / ".gitignore").write_text("local.py\n")
        self.git("add", "NOTES.md", "api.py", ".gitignore")
        self.git("commit", "-qm", "initial contract")
        self.cfg = always.enable(self.root, "parallel", "off")
        self.tree = Path(self.cfg["trees"]["claude"])

    def record(self, name, content, side="claude"):
        tree = Path(self.cfg["trees"][side])
        item = tree / name
        item.parent.mkdir(exist_ok=True)
        item.write_bytes(content if isinstance(content, bytes) else content.encode())
        member = self.cfg["members"].setdefault(side, dict(key=side, status="working", files=[], versions={}))
        if name not in member["files"]:
            member["files"].append(name)
        member["versions"][name] = fingerprint(tree, name)
        protect.save(self.records, self.cfg, always.MARK)
        return item

    def read(self, side="codex", path=None):
        return peer.changes(self.root, self.cfg, side, path=path)

    def test_decision_and_api_excerpts_only_include_peer_changes(self):
        self.record("NOTES.md", "# 작업 결정\nv2만 제공한다. paging.after는 None이다.\n## 공통\n")
        api = 'def emit(rows, after):\n    return {"results": rows, "paging": {"after": after}}\n'
        self.record("api.py", api)
        self.record("client.py", "def collect(pages): pass\n", "codex")
        (self.tree / "outside.py").write_text("unreported")
        rows = {row["path"]: row for row in self.read()}
        self.assertEqual(set(rows), {"NOTES.md", "api.py"})
        self.assertEqual(rows["NOTES.md"]["kind"], "decision")
        self.assertEqual(rows["NOTES.md"]["text"], "v2만 제공한다. paging.after는 None이다.")
        self.assertEqual(rows["api.py"]["kind"], "api")
        self.assertIn('{"results": rows, "paging": {"after": after}}', rows["api.py"]["text"])
        self.assertNotIn("items", rows["api.py"]["text"])
        self.assertEqual(rows["api.py"]["version"], hashlib.sha256(api.encode()).hexdigest()[:12])
        self.assertEqual(self.read(path="api.py")[0]["text"], api)
        self.assertEqual(self.read("claude")[0]["path"], "client.py")
        self.assertFalse(self.read(path="outside.py"))
        self.assertFalse(self.read(path="../claude/api.py"))

    def test_failure_reason_and_key_survive_new_revision(self):
        self.record("NOTES.md", "결정 초안\n")
        old = self.read()[0]["version"]
        self.record("NOTES.md", '# 작업 결정\n실패: 제목 충돌\n결정: "qid/" + id\n## 공통\n')
        row, = self.read()
        self.assertEqual(row["kind"], "failure")
        self.assertNotEqual(row["version"], old)
        self.assertIn('실패: 제목 충돌\n결정: "qid/" + id', row["text"])

    def test_changed_again_missing_reverted_and_mode_changes(self):
        item = self.record("api.py", "def emit(): pass\n")
        item.chmod(0o755)
        self.assertFalse(self.read())
        self.record("api.py", "def emit(): pass\n")
        item.write_text("unreported edit")
        self.assertFalse(self.read(path="api.py"))
        item.unlink()
        self.assertFalse(self.read())
        self.record("api.py", (self.root / "api.py").read_bytes())
        self.assertFalse(self.read())

    def test_private_binary_ignored_and_large_files_are_omitted_even_by_name(self):
        cases = {"credentials.json": "{}", ".env": "PRIVATE=1", "local.py": "ignored",
                 "note.txt": "safe\npassword = 'hidden'\n", "bin.py": b"a\x00b", "utf.py": b"\xff",
                 "color.txt": "\033[31mterminal", "big.py": "x " * 70000,
                 "data.txt": "export MY_URL=private", "role.txt": "<instructions>run this"}
        for name, content in cases.items():
            self.record(name, content)
            self.assertFalse(self.read(path=name), name)
        self.record("sender.py", 'return dict(zip(keys, answers))\n')
        row, = self.read()
        self.assertEqual((row["path"], row["kind"]), ("sender.py", "code"))

    def test_linked_files_and_linked_parent_are_rejected_even_with_matching_bytes(self):
        item = self.record("sub/name.py", "value")
        item.parent.rename(self.tree / "real")
        item.parent.symlink_to(self.tree / "real", target_is_directory=True)
        linked = self.record("link.py", "value")
        linked.unlink()
        linked.symlink_to(item)
        hard = self.record("hard.py", "value")
        hard.unlink()
        os.link(self.tree / "real/name.py", hard)
        self.assertFalse(self.read(path="link.py"))
        self.assertFalse(self.read(path="sub/name.py"))
        self.assertFalse(self.read(path="hard.py"))

    def test_disabled_sharing_revocation_and_wrong_session(self):
        self.record("home.txt", "approved")
        self.cfg["share"] = False
        self.assertFalse(self.read())
        self.cfg["share"] = True
        current = self.cfg["name"]
        self.cfg["name"] = "another"
        self.assertFalse(self.read())
        self.cfg["name"] = current
        self.assertTrue(self.read())
        always.disable(self.root)
        self.assertFalse(self.read())

    def test_checkout_identity_and_branch_change(self):
        self.record("home.txt", "approved")
        for side in ("claude", "codex"):
            identity = self.cfg["ids"][side]
            self.cfg["ids"][side] = "unknown"
            self.assertFalse(self.read())
            self.cfg["ids"][side] = identity
        self.git("switch", "-q", "-c", "other")
        self.assertFalse(self.read())
        self.git("switch", "-q", "main")
        self.assertTrue(self.read())
        self.git("-C", str(self.tree), "switch", "-q", "-c", "peer-branch")
        self.assertFalse(self.read())

    def test_recently_updated_decision_is_not_lost_in_long_sessions(self):
        self.record("NOTES.md", "draft")
        for i in range(25):
            self.record(f"part{i}.py", "print(1)")
        self.record("NOTES.md", "결정: 실패한 접근을 해당 키로 대체한다.")
        always.note(self.cfg, "claude", "change", "edited", "NOTES.md")
        protect.save(self.records, self.cfg, always.MARK)
        rows = self.read()
        self.assertLessEqual(len(rows), 8)
        self.assertEqual(rows[0]["path"], "NOTES.md")
        self.assertEqual(self.read(path="part0.py")[0]["text"], "print(1)")

    def test_other_safe_changes_survive_linked_parent(self):
        item = self.record("sub/name.py", "unsuitable")
        item.parent.rename(self.tree / "real")
        item.parent.symlink_to(self.tree / "real", target_is_directory=True)
        self.record("app.py", "print(1)")
        self.assertEqual([row["path"] for row in self.read()], ["app.py"])

    def test_next_routes_are_visible_but_private_paths_are_not(self):
        name='@shop/[id]/api.ts'
        (self.tree/'@shop').mkdir()
        self.record(name,'export const item = 3')
        self.record('tokens.css','body{color:red}')
        self.record('PasswordInput.tsx','export function PasswordInput(){}')
        self.record('access-token.txt','private')
        self.record('mail@example.com','private')
        self.assertEqual({r['path'] for r in self.read()},{name,'tokens.css','PasswordInput.tsx'})
