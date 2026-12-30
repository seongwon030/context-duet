"""Project auto pairing through the two real hook entry points in temporary repos."""
import hashlib
import json
import unittest
from concurrent.futures import ThreadPoolExecutor

import test_live

SUGGESTION = ("This is an app-generated request for a suggested next user message. "
              "The user did not write this message. Your suggestion will appear in the composer.")


class ProjectTests(unittest.TestCase):
    setUp = test_live.LiveTests.setUp
    git = test_live.LiveTests.git
    fire = test_live.LiveTests.fire
    call = test_live.LiveTests.call

    def enable(self):
        self.assertIn("ON", self.fire("cx", "$relay live auto on", turn="control"))

    def finish(self, agent, reply, **kw):
        self.fire(agent, reply, kind="Stop", **kw)

    def test_codex_suggestion_cannot_replace_chat_or_consume_peer_update(self):
        self.enable()
        self.fire("cx", "예약 확정")
        self.finish("cx", "좌석 여덟 개")
        self.assertEqual("", self.fire("cx", SUGGESTION, session="suggestion"))
        received = self.fire("cl", "알림 17분 전")
        self.assertIn("좌석 여덟 개", received)
        self.assertNotIn("app-generated", received)
        self.assertEqual("", self.fire("cx", " \n" + SUGGESTION, session="another"))
        self.finish("cx", "앱 제안", session="another")
        self.assertIn("알림 17분 전", self.fire("cx", "확인", turn="2"))
        self.assertNotIn("app-generated", self.call("recover", "--list"))
        self.assertEqual(2, len(list(self.store.glob("**/.drafts/*.json"))))

    def test_codex_suggestion_ignored_without_live_but_quoted_text_is_saved(self):
        self.call("auto", "on")
        self.fire("cx", SUGGESTION)
        self.assertFalse(list(self.store.glob("**/.drafts/*.json")))
        self.fire("cx", "이 문장을 설명해줘 " + SUGGESTION, turn="real")
        self.assertIn("이 문장을 설명해줘", self.call("recover"))
        self.fire("cl", SUGGESTION)
        self.assertIn("claude-code", self.call("recover", "--list"))

    def test_existing_unfinished_suggestion_neither_replays_nor_blocks_new_chat(self):
        self.enable()
        self.fire("cx", "placeholder", session="old")
        # Recreate the valid unfinished draft left by 4.3.0 before upgrading.
        path, = self.store.glob("**/.drafts/*.json")
        draft = json.loads(path.read_bytes())
        draft.pop("checksum")
        draft["turns"][-1]["request"] = SUGGESTION
        raw = (json.dumps(draft, sort_keys=True) + "\n").encode()
        draft["checksum"] = hashlib.sha256(raw).hexdigest()
        path.write_text(json.dumps(draft))
        self.assertEqual("", self.fire("cl", "예약 정보"))
        self.assertIn("예약 정보", self.fire("cx", "다시 연결", session="real"))
        self.assertIn("다시 연결", self.fire("cl", kind="PostToolUse"))

    def test_fresh_chats_each_way(self):
        self.call("auto", "on")
        self.fire("cx", "과거 발췌")
        self.finish("cx", "과거 답")
        self.enable()
        self.assertIn("ON", self.fire("cl", "/relay live auto status"))
        self.fire("cx", "주황색 결정", turn="2")
        self.finish("cx", "감귤", turn="2")
        out = self.fire("cl", "첫 요청")
        self.assertNotIn("과거", out)
        self.assertIn("주황색 결정", out)
        self.assertIn("감귤", out)
        self.finish("cl", "라임")
        self.assertIn("라임", self.fire("cx", "새 대화", session="new"))
        self.assertEqual("", self.fire("cx", kind="PostToolUse", session="new"))
        self.finish("cx", "블루", session="new")
        self.assertIn("블루", self.fire("cl", "다시 시작", session="next"))
        self.assertNotIn("블루", self.fire("cl", "이전 대화", turn="old"))
        self.assertIn("연결", self.fire("cx", "$relay live status", session="new"))

    def test_pending_blocks_takeover_until_next_input(self):
        self.enable()
        self.fire("cx", "작업 중")
        self.fire("cl", "상대 자료")
        blocked = self.fire("cx", "보류 요청", session="new")
        self.assertNotIn("상대 자료", blocked)
        self.assertIn("보류", blocked)
        self.assertIn("상대 자료", self.fire("cx", kind="PostToolUse"))
        self.assertNotIn("보류 요청", self.fire("cl", kind="PostToolUse"))
        self.finish("cx", "완료")
        self.assertEqual("", self.fire("cx", kind="PostToolUse", session="new"))
        self.assertIn("상대 자료", self.fire("cx", "다음 요청", session="new", turn="2"))
        out = self.fire("cl", kind="PostToolUse")
        self.assertIn("다음 요청", out)
        self.assertNotIn("보류 요청", out)

    def test_branch_boundary_and_detached_head(self):
        self.enable()
        self.fire("cx", "메인 기록", turn="done")
        self.finish("cx", "메인 완료", turn="done")
        self.fire("cx", "브랜치를 넘는 요청")
        self.fire("cl", "메인 질문")
        self.git("checkout", "-qb", "dev/second")
        self.assertEqual("", self.fire("cx", kind="PostToolUse"))
        self.finish("cl", "다른 브랜치에서 끝난 답")
        self.assertNotIn("메인", self.fire("cx", "다른 기록", session="branch"))
        out = self.fire("cl", "다른 질문", session="branch")
        self.assertIn("다른 기록", out)
        self.assertNotIn("메인 기록", out)
        self.git("checkout", "-q", "--detach")
        self.assertNotIn("다른 기록", self.fire("cl", "detached", session="d"))
        self.fire("cx", "분리된 기록", session="d")
        self.assertNotIn("분리된 기록", self.fire("cl", "detached2", session="d2"))
        self.git("checkout", "-q", "main")
        restored = self.fire("cl", "복귀", session="back")
        self.assertIn("메인 기록", restored)
        self.assertNotIn("브랜치를 넘는 요청", restored)
        self.assertNotIn("다른 브랜치에서 끝난 답", self.fire("cx", kind="PostToolUse"))

    def test_separate_worktrees(self):
        self.enable()
        other = self.home / "other"
        self.git("worktree", "add", "-q", "-b", "two", str(other))
        self.fire("cx", "외부 금지")
        self.assertIn("OFF", self.fire("cl", "/relay live auto status", cwd=other))
        self.assertEqual("", self.fire("cl", "다른 프로젝트", cwd=other))
        self.assertIn("외부 금지", self.fire("cl", "원본"))

    def test_controls_and_reset(self):
        self.assertIn("OFF", self.fire("cx", "$relay live auto status"))
        self.fire("cx", "$relay live auto on\nnot a command")
        self.assertFalse(any(self.store.rglob(".auto")))
        self.assertIn("ON", self.fire("cl", "/relay live auto on"))
        self.fire("cl", "초기 자료")
        self.assertIn("OFF", self.fire("cx", "$relay live auto off"))
        self.assertNotIn("초기 자료", self.fire("cx", "확인"))
        self.assertIn("ON", self.call("auto", "status"))
        self.enable()
        self.assertNotIn("초기 자료", self.fire("cx", "재개", turn="2"))
        self.call("auto", "off")
        self.assertNotIn("ON", self.fire("cl", "/relay live auto on"))
        self.call("auto", "on")
        self.assertIn("OFF", self.fire("cx", "$relay live auto status"))

    def test_named_sessions_separate(self):
        self.enable()
        self.fire("cx", "$relay live on weekly")
        self.fire("cl", "/relay live on weekly")
        self.fire("cx", "수동 전용")
        self.assertNotIn("수동 전용", self.fire("cl", "자동 전용", session="auto"))
        self.assertIn("자동 전용", self.fire("cx", "자동 확인", session="auto"))
        self.fire("cx", "$relay live auto off")
        self.assertIn("수동 전용", self.fire("cl", "수동 확인"))
        self.assertNotIn("자동 전용", self.fire("cx", kind="PostToolUse"))

    def test_live_off_and_privacy(self):
        self.enable()
        self.fire("cx", "password=FAKE-TANGO")
        self.finish("cx", "FAKE-TANGO")
        self.assertNotIn("FAKE-TANGO", self.fire("cl", "안녕"))
        self.assertIn("안녕", self.fire("cx", "연결 확인", turn="2"))
        self.assertIn("해제", self.fire("cx", "$relay live off"))
        self.fire("cx", "연결 해제 후", turn="3")
        self.assertNotIn("연결 해제 후", self.fire("cl", "상태", turn="2"))

    def test_concurrent_claim(self):
        self.enable()
        self.fire("cx", "한 곳으로만 전달")
        with ThreadPoolExecutor(max_workers=2) as pool:
            out = list(pool.map(lambda key: self.fire("cl", "동시 입력", session=key), ["A", "B"]))
        self.assertEqual(sum("한 곳으로만 전달" in x for x in out), 1)
        self.assertEqual(sum("보류" in x for x in out), 1)
        state = json.loads(next(self.store.rglob(".live")).read_text())
        self.assertNotIn("한 곳으로만 전달", json.dumps(state, ensure_ascii=False))

    def test_replacing_session_does_not_detach_another_branch(self):
        self.enable()
        self.fire("cx", "main choice")
        self.finish("cx", "main result")
        self.git("checkout", "-qb", "other")
        self.fire("cx", "second choice", turn="2")
        self.finish("cx", "second result", turn="2")
        self.fire("cx", "new chat", session="replacement")
        self.git("checkout", "-q", "main")
        result = self.fire("cl", "read")
        self.assertIn("main result", result)
        self.assertNotIn("second result", result)

    def test_sensitive_active_turn_holds_slot(self):
        self.enable()
        self.fire("cx", "first")
        self.finish("cx", "done")
        self.fire("cx", "password=FAKE-TEST", turn="2")
        self.assertIn("보류", self.fire("cx", "second", session="new"))
        self.finish("cx", "FAKE-TEST", turn="2")
        self.fire("cx", "after", session="new", turn="3")
        self.assertIn("after", self.fire("cl", "read"))

    def test_pending_on_another_branch_does_not_block(self):
        self.enable()
        self.fire("cx", "main start")
        self.finish("cx", "main finished")
        self.git("checkout", "-qb", "side")
        self.fire("cx", "side still running", turn="side")
        self.git("checkout", "-q", "main")
        self.assertNotIn("보류", self.fire("cx", "new main", session="fresh"))
        self.assertIn("new main", self.fire("cl", "read"))

    def test_path_reused_requires_new_opt_in(self):
        self.enable()
        self.fire("cx", "original worktree")
        self.finish("cx", "original secret")
        self.root.rename(self.home / "previous")
        self.root.mkdir()
        self.git("init", "-q", "-b", "main")
        self.assertNotIn("original", self.fire("cl", "new project"))
        self.assertIn("OFF", self.fire("cl", "/relay live auto status"))
        self.enable()
        self.assertNotIn("original", self.fire("cl", "after enable", turn="new"))

    def test_cross_branch_tool_revokes_late_reply(self):
        self.enable()
        self.fire("cx", "started in main")
        self.git("checkout", "-qb", "side")
        self.assertEqual("", self.fire("cx", kind="PostToolUse"))
        self.git("checkout", "-q", "main")
        self.finish("cx", "side-only data")
        self.assertNotIn("side-only data", self.fire("cl", "read"))

    def test_opt_in_outlives_idle_pair_without_replay(self):
        self.enable()
        self.fire("cx", "stale")
        self.finish("cx", "expired")
        path = next(self.store.rglob(".live"))
        state = json.loads(path.read_text())
        state.pop("checksum")
        for room in state["project"]["branches"].values():
            room["updated"] = 0
        state["checksum"] = hashlib.sha256((json.dumps(state, sort_keys=True) + "\n").encode()).hexdigest()
        path.write_text(json.dumps(state))
        self.assertIn("ON", self.fire("cl", "/relay live auto status"))
        self.assertEqual("", self.fire("cl", "start again"))
        self.assertIn("start again", self.fire("cx", "another session", session="new"))
