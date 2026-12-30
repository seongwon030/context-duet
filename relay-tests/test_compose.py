"""Real detached worktrees, registered checks and a single reversible publication."""
import os
import sys
import unittest
from unittest.mock import patch

import test_relay

sys.path.insert(0, str(test_relay.SCRIPT.parent))
import duet
import duet_merge
import compose
import protect
import safety


PREFIX = '''def charge(raw, loyal, coupon, fast):
    if raw < 0 or coupon < 0:
        raise ValueError("amount")
'''
SUFFIX = '\n\ndef unchanged():\n    return 123\n'
BASE = PREFIX + '    return raw\n' + SUFFIX
NET = '''    rebate = raw // 10 if loyal else 0
    return max(0, raw - rebate - coupon)
'''
EXTRA = '''    fee = 0 if raw >= 500 else 30
    if fast:
        fee += 7
    return raw + fee
'''
CHECK = '''from rates import charge, unchanged
assert unchanged() == 123
assert charge(501, True, 8, True) == 450
assert charge(499, False, 600, False) == 30
assert charge(500, True, 0, False) == 450
assert charge(110, True, 10, True) == 126
'''


class Composition(unittest.TestCase):
    git = test_relay.RelayTests.git
    call = test_relay.RelayTests.call

    def setUp(self):
        test_relay.RelayTests.setUp(self)
        env = patch.dict(os.environ, self.env, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.root = self.root.resolve()
        self.file = self.root / "rates.py"
        self.file.write_text(BASE)
        self.git("add", "rates.py")
        self.git("commit", "-qm", "rates")
        self.session = duet.Session(self.root, "compose")
        self.addCleanup(self.session.close)
        self.base = self.session.data["base"]
        self.trees = self.session.trees
        self.a, self.b = (self.trees[key] / "rates.py" for key in duet.SIDES)
        self.a.write_text(PREFIX + NET + SUFFIX)
        self.b.write_text(PREFIX + EXTRA + SUFFIX)

    def register(self, check=CHECK):
        self.call("verify", "set", "--", "python3", "-c", check)

    def scan(self):
        return duet_merge.scan(self.root, self.base, self.trees)

    def publish(self, preview, **choices):
        return duet_merge.merge(self.root, self.base, self.trees, self.session.folder,
                                preview["revision"], choices)

    def finish(self):
        for who in duet.SIDES:
            stamp = self.session.state()["agents"][who]["stamp"]
            self.session.action(dict(action="done", who=who, stamp=stamp))
        self.session.join(15)
        return self.session.state()

    def test_preview_then_automatic_tested_merge_and_undo(self):
        self.register()
        row, = self.scan()["files"]
        self.assertFalse(row["conflict"])
        self.assertTrue(row["composed"])
        self.assertIn("rebate", row["candidate"])
        self.assertIn("fee", row["candidate"])
        self.assertEqual(self.file.read_text(), BASE)
        state = self.finish()
        self.assertEqual(state["phase"], "merged", state["message"])
        self.assertTrue(state["tested"])
        self.assertTrue(any(row["reason"] and row["reason"] in e["text"] for e in state["events"]))
        self.assertIn("fee", self.file.read_text())
        self.assertIn("rebate", self.file.read_text())
        self.session.action({"action": "undo"})
        self.session.join(15)
        self.assertEqual(self.file.read_text(), BASE)
        self.assertEqual(self.a.read_text(), PREFIX + NET + SUFFIX)
        self.assertEqual(self.b.read_text(), PREFIX + EXTRA + SUFFIX)

    def test_swapped_workers_with_branch_assignments_and_returned_local(self):
        self.register()
        self.a.write_text(PREFIX + '''    if raw < 500:
        delivery = 30
    else:
        delivery = 0
    return raw + (delivery + (7 if fast else 0))
''' + SUFFIX)
        self.b.write_text(PREFIX + '''    amount = max(0, raw - (raw // 10 if loyal else 0) - coupon)
    return amount
''' + SUFFIX)
        preview = self.scan()
        self.assertFalse(preview["files"][0]["conflict"])
        self.assertTrue(self.publish(preview)["tested"])

    def test_unregistered_or_wrong_scope_requires_manual_choice(self):
        self.assertTrue(self.scan()["files"][0]["conflict"])
        self.register()
        store = self.session.store
        config = protect.load(store, safety.CONFIG)
        protect.save(store, dict(config, scope="another"), safety.CONFIG)
        preview = self.scan()
        self.assertTrue(preview["files"][0]["conflict"])
        self.assertFalse(preview["files"][0].get("candidate"))
        self.publish(preview, **{"rates.py": "claude"})
        self.assertEqual(self.file.read_text(), self.b.read_text())

    def test_changing_or_disabling_registered_command_invalidates_review(self):
        self.register()
        preview = self.scan()
        self.register("pass")
        with self.assertRaises(ValueError):
            self.publish(preview)
        self.assertNotEqual(preview["revision"], self.scan()["revision"])
        self.call("verify", "off")
        with self.assertRaises(ValueError):
            self.publish(preview)
        self.assertEqual(self.file.read_text(), BASE)

    def test_scope_drift_only_during_validation_cannot_skip_registered_check(self):
        self.register("raise SystemExit(4)")
        preview = self.scan()
        validate = safety.validate

        def temporary_switch(*args, **kwargs):
            with patch.object(safety.backups, "scope", return_value="another"):
                return validate(*args, **kwargs)

        with patch.object(safety, "validate", temporary_switch), self.assertRaises(ValueError):
            self.publish(preview)
        self.assertEqual(self.file.read_text(), BASE)

    def test_failed_check_preserves_original_entire_batch_and_both_workers(self):
        self.register("raise SystemExit(3)")
        (self.a.parent / "other").write_text("new file")
        state = self.finish()
        self.assertEqual(state["phase"], "failed")
        self.assertIn("테스트 실패", state["message"])
        self.assertEqual(self.git("status", "--porcelain"), b"")
        self.assertEqual(self.a.read_text(), PREFIX + NET + SUFFIX)
        self.assertEqual(self.b.read_text(), PREFIX + EXTRA + SUFFIX)
        self.assertFalse((self.session.folder / duet_merge.UNDO).exists())

    def test_failed_candidate_reopens_manual_review_and_retests_the_selection(self):
        self.register("from rates import charge; assert charge(50, False, 5, True) == 45")
        state = self.finish()
        self.assertEqual(state["phase"], "failed")
        self.assertTrue(state["files"][0]["conflict"])
        self.session.action(dict(action="merge", revision=state["revision"],
                                 choices={"rates.py": "codex"}))
        self.session.join(15)
        self.assertEqual(self.session.state()["phase"], "merged")
        self.assertEqual(self.file.read_text(), self.a.read_text())


class Analysis(unittest.TestCase):
    def candidate(self, a, b=EXTRA):
        return compose.candidate(BASE.encode(), (PREFIX+a+SUFFIX).encode(), (PREFIX+b+SUFFIX).encode())

    def test_only_the_returned_local_operand_is_replaced(self):
        fee = EXTRA.replace("return raw + fee", "total = raw + fee\n    return total")
        result = self.candidate(NET, fee)
        self.assertIsNotNone(result)
        self.assertIn(b"raw >= 500", result)
        self.assertIn(b"total = (max(0, raw - rebate - coupon)) + fee", result)

    def test_ambiguous_order_side_effects_and_unrelated_edits_remain_conflicts(self):
        for edit in [
                "    return raw + coupon\n",
                "    value = raw + coupon\n    return value\n",
                "    return raw * 2\n",
                "    return max(0, raw - fee)\n",
                "    fee = coupon\n    return raw - fee\n",
                "    return max(0, raw - (10 if fast else 0))\n",
                "    print(raw)\n" + NET,
                "    return charge(raw, loyal, coupon, fast)\n",
                "    raw -= coupon\n    return raw\n",
                "    return coupon\n",
                NET + "\nextra = 1\n",
                "    return (raw - coupon\n",
        ]:
            with self.subTest(edit=edit):
                self.assertIsNone(self.candidate(edit))
