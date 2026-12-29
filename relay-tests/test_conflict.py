"""Run installed-style hooks, including races, against isolated worktrees."""
import hashlib
import json
import unittest
from concurrent.futures import ThreadPoolExecutor

import test_live

PRE = "PreToolUse"
POST = "PostToolUse"


class ConflictTests(unittest.TestCase):
    setUp = test_live.LiveTests.setUp
    git = test_live.LiveTests.git
    fire = test_live.LiveTests.fire
    pair = test_live.LiveTests.pair

    def start(self, auto=False):
        if auto:
            self.fire("cx", "$relay live auto on")
        else:
            self.pair()
        self.fire("cx", "첫 작업")
        self.fire("cl", "다음 작업")
        self.assertIn("warn", self.fire("cx", "$relay live mode warn"))

    def edit(self, who, name="home.txt", kind=PRE, tool=None, body=None, **kw):
        if not tool:
            tool = "Edit" if who == "cl" else "apply_patch"
        if body is None:
            if tool == "apply_patch":
                body = {"command": f"*** Begin Patch\n*** Update File: {name}\n@@\n+PRIVATE_BODY\n*** End Patch"}
            else:
                body = {"file_path": str(name), "new_string": "PRIVATE_BODY"}
        result = self.fire(who, kind=kind, raw=True, tool_name=tool, tool_input=body, **kw)
        self.assertFalse(set(result) - {"hookSpecificOutput", "systemMessage"})
        hook = result.get("hookSpecificOutput", {})
        self.assertFalse(set(hook) - {"hookEventName", "additionalContext"})
        if hook:
            self.assertEqual(hook["hookEventName"], kind)
        warning = result.get("systemMessage", "")
        if warning:
            self.assertIn("충돌", warning)
            self.assertIn(warning, hook["additionalContext"])
            self.assertNotIn("PRIVATE_BODY", str(result))
        return warning

    def test_both_sides_no_repeated_warning_or_patch_storage(self):
        self.start()
        self.assertEqual("", self.edit("cx"))
        warning = self.edit("cl", self.file)
        self.assertIn("home.txt", warning)
        self.assertIn("Codex", warning)
        self.assertNotIn(str(self.home), warning)
        self.assertEqual("", self.edit("cl", kind=POST))
        self.assertEqual("", self.edit("cl"))
        result = self.fire("cx", kind=POST, raw=True, tool_name="Bash")
        self.assertIn("Claude", result["systemMessage"])
        self.assertIn("다음 작업", result["hookSpecificOutput"]["additionalContext"])
        self.assertEqual("", self.edit("cx"))
        for path in self.store.rglob("*"):
            if path.is_file():
                self.assertNotIn("PRIVATE_BODY", path.read_text())

    def test_auto_race_and_stop(self):
        self.start(auto=True)
        with ThreadPoolExecutor(max_workers=2) as pool:
            messages = list(pool.map(self.edit, ["cx", "cl"]))
        self.assertEqual(sum(bool(x) for x in messages), 1)
        winner = ("cx", "cl")[messages.index("")]
        result = self.fire(winner, "완료", "Stop", raw=True)
        self.assertEqual(set(result), {"systemMessage"})
        self.assertIn("home.txt", result["systemMessage"])

    def test_patch_targets_and_subdirectory(self):
        self.start()
        sub = self.root / "src"
        sub.mkdir()
        patch = ("*** Begin Patch\n*** Update File: old.py\n*** Move to: new.py\n@@\n+PRIVATE_BODY"
                 "\n*** Add File: one two.py\n+*** Delete File: fake.py\n*** Delete File: gone.py\n*** End Patch")
        self.edit("cx", cwd=sub, body={"command":patch})
        self.assertEqual("", self.edit("cl", sub / "fake.py"))
        for name in ("new.py", "old.py", "one two.py", "gone.py"):
            self.assertIn("src/" + name, self.edit("cl", sub / name, tool="Write"))

    def test_post_only_and_new_peer_turn(self):
        self.start()
        self.edit("cl", kind=POST)
        self.assertIn("home.txt", self.edit("cx", kind=POST))
        self.fire("cl", "끝", "Stop", raw=True)
        self.fire("cl", "다시", turn="2")
        self.assertIn("home.txt", self.edit("cl", turn="2"))

    def test_stop_new_prompt_and_late_event(self):
        self.start()
        self.edit("cx")
        self.fire("cx", "완료", "Stop")
        self.edit("cx")
        self.assertFalse(self.edit("cl"))
        self.fire("cl", "다음 입력", turn="next")
        self.assertFalse(self.edit("cl", turn="1"))
        self.fire("cx", "새 입력", turn="2")
        self.assertFalse(self.edit("cx", turn="2"))
        self.assertIn("home.txt", self.edit("cl", turn="next"))

    def test_aliases_and_outside_paths(self):
        self.start()
        (self.root / "alias").symlink_to(self.file)
        (self.root / "escape").symlink_to(self.home)
        self.edit("cx", "alias")
        self.assertIn("home.txt", self.edit("cl", self.file))
        self.assertIn("home.txt", self.edit("cx", "alias", POST))
        for name in ("../outside", "escape/secrets", ".git/config"):
            self.assertFalse(self.edit("cx", name))
            self.assertFalse(self.edit("cl", name))

    def test_scope_and_non_writes(self):
        self.start()
        for tool in ("Read", "Bash", "mcp__other__Write"):
            self.assertFalse(self.edit("cl", tool=tool))
        self.assertFalse(self.edit("cx"))
        self.assertFalse(self.edit("cl", "else.txt"))
        self.assertFalse(self.edit("cl", session="third"))
        self.assertFalse(self.edit("cl", agent_id="sub"))
        self.fire("cx", "$relay live off")
        self.assertFalse(self.edit("cl"))
        self.pair()
        self.fire("cl", "/relay live mode warn")
        self.fire("cl", "새 작업", turn="2")
        self.assertFalse(self.edit("cl", turn="2"))

    def test_hostile_names_and_confidential_prompts(self):
        self.start()
        self.edit("cx", ".env.secret")
        self.assertIn("경로 숨김", self.edit("cl", ".env.secret"))
        self.assertNotIn(".env.secret", next(self.store.rglob(".live")).read_text())
        self.fire("cl", "password=PRIVATE_BODY", turn="secret")
        self.edit("cx", "other.py")
        self.assertFalse(self.edit("cl", "other.py", turn="secret"))

    def test_branch_and_expiry(self):
        self.start()
        self.edit("cx")
        self.git("checkout", "-qb", "other")
        self.assertFalse(self.edit("cl"))
        self.git("checkout", "-q", "main")
        state = next(self.store.rglob(".live"))
        data = json.loads(state.read_text())
        data.pop("checksum")
        for item in data["rooms"]["home"]["editing"]["codex"]["files"].values():
            item["until"] = 0
        data["checksum"] = hashlib.sha256((json.dumps(data, sort_keys=True) + "\n").encode()).hexdigest()
        state.write_text(json.dumps(data))
        self.assertFalse(self.edit("cl"))

    def test_branch_change_revokes_claim(self):
        self.start(auto=True)
        self.edit("cx")
        self.git("checkout", "-qb", "other")
        self.fire("cx", kind=POST, tool_name="Bash")
        self.git("checkout", "-q", "main")
        self.assertFalse(self.edit("cl"))
