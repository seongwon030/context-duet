"""Stale edits through isolated real hook subprocesses."""
import unittest
from concurrent.futures import ThreadPoolExecutor
import test_live


class GuardTests(unittest.TestCase):
    setUp = test_live.LiveTests.setUp
    git = test_live.LiveTests.git
    fire = test_live.LiveTests.fire
    pair = test_live.LiveTests.pair

    def start(self, auto=False):
        if auto:
            self.fire("cx", "$relay live auto on")
        else:
            self.pair()
        self.fire("cx", "시작")
        self.fire("cl", "진행")

    def write(self, agent, post=False, name="home.txt", patch=None, call="one", **kw):
        if agent == "cl":
            tool, args = "Write", {"file_path": str(self.root/name), "content": "PRIVATE_PATCH"}
        else:
            tool = "apply_patch"
            args = {"command": patch or f"*** Begin Patch\n*** Update File: {name}\n@@\n+PRIVATE_PATCH\n*** End Patch"}
        r = self.fire(agent, raw=True, kind="PostToolUse" if post else "PreToolUse",
                      tool_name=tool, tool_input=args, tool_use_id=call, **kw)
        decision = r.get("hookSpecificOutput", {})
        if "permissionDecision" in decision:
            self.assertFalse(post)
            self.assertEqual(decision["permissionDecision"], "deny")
            self.assertEqual(decision["hookEventName"], "PreToolUse")
            self.assertIn("ContextDuet guard", decision["permissionDecisionReason"])
            self.assertNotIn("PRIVATE_PATCH", str(r))
            return decision["permissionDecisionReason"]
        return ""

    def observe(self, who, content=None, name="home.txt", **kw):
        text = (self.root/name).read_text() if content is None else content
        if who == "cx":
            tool, args = "Bash", {"command": "cat " + name}
            response = {"stdout":text, "exit_code":0}
        else:
            tool, args = "Read", {"file_path": str(self.root/name)}
            response = {"type":"text", "file":{"content":text}}
        self.fire(who, raw=True, kind="PostToolUse", tool_name=tool, tool_input=args,
                  tool_response=response, **kw)

    def commit_change(self, who):
        self.observe(who)
        self.assertFalse(self.write(who))
        self.file.write_text("LATEST_PRIVATE\n")
        self.assertFalse(self.write(who, post=True))

    def test_default_deny_survives_stop_and_reread(self):
        self.start()
        self.observe("cx")
        self.commit_change("cl")
        self.fire("cl", "완료", "Stop", raw=True)
        self.assertIn("home.txt", self.write("cx"))
        self.assertTrue(self.write("cx", call="retry"))
        self.observe("cx", "old")
        self.assertTrue(self.write("cx", call="old-read"))
        self.observe("cx")
        self.assertFalse(self.write("cx", call="fresh"))
        state=next(self.store.rglob(".live")).read_text()
        for value in ("PRIVATE_PATCH", "LATEST_PRIVATE"):
            self.assertNotIn(value,state)

    def test_auto_blind_overwrite_and_new_session(self):
        self.start(auto=True)
        self.commit_change("cx")
        self.fire("cx", "종료", "Stop", raw=True)
        self.assertTrue(self.write("cl"))
        self.observe("cl")
        self.assertFalse(self.write("cl",call="retry"))
        self.fire("cl", "끝", "Stop", raw=True)
        self.fire("cl", "새 대화", session="new")
        self.assertTrue(self.write("cl", session="new"))

    def test_external_change_after_read_both_clients(self):
        self.start()
        for who in ("cl","cx"):
            self.observe(who)
            self.file.write_text("changed by " + who)
            self.assertTrue(self.write(who))

    def test_concurrent_pre_and_no_false_block_on_other_file(self):
        self.start()
        self.observe("cx")
        self.observe("cl")
        with ThreadPoolExecutor(2) as pool:
            results=list(pool.map(self.write, ["cx","cl"]))
        self.assertEqual(sum(map(bool,results)),1)
        self.assertFalse(self.write("cl", name="other.txt", call="other"))

    def test_no_partial_reservation_or_skipped_move_target(self):
        self.start()
        self.commit_change("cl")
        patch="*** Begin Patch\n*** Update File: other.py\n*** Move to: home.txt\n@@\n+PRIVATE_PATCH\n*** End Patch"
        self.assertTrue(self.write("cx",patch=patch))
        self.assertFalse(self.write("cl",name="other.py",call="other"))

    def test_warn_mode_switch(self):
        self.start()
        self.assertIn("guard",self.fire("cx","$relay live mode status"))
        self.assertIn("warn",self.fire("cx","$relay live mode warn"))
        self.commit_change("cl")
        self.assertFalse(self.write("cx"))
        self.assertIn("guard",self.fire("cl","/relay live mode guard"))
        self.assertTrue(self.write("cx",call="retry"))

    def test_same_session_can_edit_own_work(self):
        self.start()
        self.commit_change("cx")
        self.assertFalse(self.write("cx", call="more"))
        self.assertFalse(self.write("cl",session="stranger"))

    def test_scope(self):
        self.start()
        self.commit_change("cl")
        self.assertTrue(self.write("cx"))
        self.fire("cx", "$relay live off")
        self.assertFalse(self.write("cx"))
        self.pair()
        self.fire("cx", "다시", turn="new")
        self.assertTrue(self.write("cx",turn="new"))
        self.observe("cx",turn="new")
        self.assertFalse(self.write("cx",turn="new"))

    def test_changed_after_reread(self):
        self.start()
        self.commit_change("cl")
        self.observe("cx")
        self.file.write_text("newer still")
        self.assertTrue(self.write("cx"))
        self.assertTrue(self.write("cx", name="./home.txt"))

    def test_drop_late_pre_and_guard_against_delete(self):
        self.start()
        self.observe("cl")
        self.file.unlink()
        self.assertTrue(self.write("cl"))
        self.assertFalse(self.write("cl",turn="late"))

    def test_expired_incomplete_write_requires_a_verified_reread(self):
        import hashlib
        import json
        self.start()
        self.observe('cx')
        self.assertFalse(self.write('cx'))
        self.file.write_text('interrupted')
        self.observe('cl')
        self.assertTrue(self.write('cl'))
        path = next(self.store.rglob('.live'))
        state = json.loads(path.read_bytes())
        state.pop('checksum')
        for rec in state['rooms']['home']['guard_files'].values():
            rec['pending']['until'] = 0
        state['checksum'] = hashlib.sha256((json.dumps(state, sort_keys=True) + '\n').encode()).hexdigest()
        path.write_text(json.dumps(state))
        self.assertTrue(self.write('cl'))
        self.observe('cl')
        self.assertFalse(self.write('cl'))

    def test_auto_alone_rejects_stale_reads(self):
        self.fire("cx", "$relay live auto on")
        self.fire("cx", "시작")
        self.observe("cx")
        self.file.write_text("external")
        self.assertTrue(self.write("cx"))
        self.observe("cx")
        self.assertFalse(self.write("cx"))
        self.file.write_text("updated")
        self.write("cx", post=True)
        self.fire("cl", "시작")
        self.assertTrue(self.write("cl"))

    def test_large_write_still_checked(self):
        self.start()
        self.commit_change("cx")
        data = dict(file_path=str(self.file), content="x" * (1024 * 1024 + 10))
        out = self.fire('cl', raw=True, kind='PreToolUse', tool_name='Write', tool_input=data)
        self.assertEqual(out.get('hookSpecificOutput', {}).get('permissionDecision'), "deny")

    def test_atomic_replace_finishes_original_reservation(self):
        import json
        self.start()
        self.observe('cl')
        self.assertFalse(self.write('cl'))
        tmp = self.root/'other'
        tmp.write_text('new inode')
        tmp.replace(self.file)
        self.write('cl', post=True)
        records = json.loads(next(self.store.rglob('.live')).read_bytes())['rooms']['home']['guard_files']
        self.assertFalse(any('pending' in rec for rec in records.values()))

    def test_after_history_overflow_requires_read_for_unknown_file(self):
        import hashlib
        import json
        self.start()
        self.commit_change("cx")
        path = next(self.store.rglob(".live"))
        state = json.loads(path.read_bytes())
        state.pop("checksum")
        room = state["rooms"]["home"]
        files = room["guard_files"]
        for i in range(1024 - len(files)):
            files[str(i)] = {}
        state["checksum"] = hashlib.sha256((json.dumps(state, sort_keys=True) + "\n").encode()).hexdigest()
        path.write_text(json.dumps(state))
        other = self.root/"another.txt"
        other.write_text("other")
        self.observe("cl", name=other.name)
        self.assertTrue(self.write("cl"))
        self.observe("cl")
        self.assertFalse(self.write("cl"))
