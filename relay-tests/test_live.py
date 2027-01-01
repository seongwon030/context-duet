"""Real hook process tests using unrelated temporary Git worktrees."""
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
import test_relay as base

class LiveTests(base.unittest.TestCase):
    setUp = base.RelayTests.setUp
    git = base.RelayTests.git
    call = base.RelayTests.call
    send = base.RelayTests.send

    def fire(self, agent, text="", kind="UserPromptSubmit", turn="1", session=None, cwd=None, raw=False, **extra):
        agent = "claude-code" if agent == "cl" else "codex"
        data = dict(session_id=session or agent, cwd=str(cwd or self.root), hook_event_name=kind)
        data["prompt_id" if agent=="claude-code" else "turn_id"]=turn
        if kind=="UserPromptSubmit":
            data["prompt"]=text
        elif kind=="Stop":
            data["last_assistant_message"]=text
        data.update(extra)
        p = subprocess.run([sys.executable,"-I","-S","-B","-X","utf8",str(base.SCRIPT.with_name("autosave.py")),agent],
                           cwd=self.home,env=self.env,input=json.dumps(data),text=True,
                           capture_output=True,timeout=20 if kind=="Stop" else 4)
        self.assertEqual((p.returncode,p.stderr),(0,""))
        if raw:
            return json.loads(p.stdout) if p.stdout else {}
        if not p.stdout:
            return ""
        obj=json.loads(p.stdout)
        if "systemMessage" in obj:
            self.assertIn("공유 차단", obj["systemMessage"])
            self.assertIn(obj.pop("systemMessage"), obj["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(list(obj),["hookSpecificOutput"])
        output=obj["hookSpecificOutput"]
        self.assertEqual(output["hookEventName"],kind)
        return output["additionalContext"]

    def pair(self):
        self.assertIn("대기",self.fire("cx","$relay live on home",turn="a"))
        self.assertIn("연결",self.fire("cl","/relay live on home",turn="b"))

    def test_bidirectional(self):
        self.pair()
        self.fire("cx","기준은 귤색")
        self.fire("cx","변경 완료","Stop")
        first=self.fire("cl","무엇이 바뀌었지?")
        self.assertIn("기준은 귤색",first)
        self.assertIn("변경 완료",first)
        self.assertIn("codex",first)
        self.assertNotIn("무엇이 바뀌었지",first)
        self.assertEqual("",self.fire("cl",kind="PostToolUse"))
        self.fire("cl","다음 후보는 라임","Stop")
        self.assertIn("다음 후보는 라임",self.fire("cx","다음은?",turn="2"))
        self.assertIn("연결",self.fire("cx","$relay live status",turn="3"))

    def test_mid_turn_and_no_echo(self):
        self.pair()
        self.fire("cx","먼저 진행",turn="x")
        self.fire("cl","버튼 위치 검토 중",turn="y")
        mid=self.fire("cx",kind="PostToolUse",turn="x",tool_response="raw_tool_value")
        self.assertIn("버튼 위치 검토 중",mid)
        self.assertIn("미완료",mid)
        self.fire("cl","왼쪽 확정","Stop",turn="y")
        out=self.fire("cx",kind="PostToolUse",turn="x")
        self.assertIn("왼쪽 확정",out)
        self.assertNotIn("버튼 위치 검토 중",out)
        for path in self.store.rglob("*"):
            if path.is_file():
                self.assertNotIn("raw_tool_value",path.read_text())

    def test_not_retroactive(self):
        self.send()
        self.fire("cx","이전 대화",turn="pre")
        self.fire("cx","이전 답변","Stop",turn="pre")
        self.fire("cx","$relay live on home",turn="cmd")
        self.fire("cx","상대 연결 전",turn="early")
        self.fire("cl","/relay live on home",turn="join")
        self.fire("cx","늦은 답변","Stop",turn="early")
        self.assertEqual("",self.fire("cl","확인"))
        self.fire("cx","현재 대화",turn="current")
        out=self.fire("cl","지금",turn="check")
        self.assertIn("현재 대화",out)
        self.assertNotIn("이전 대화",out)
        self.assertNotIn("늦은 답변",out)

    def test_scope_busy_and_off(self):
        self.pair()
        self.fire("cx","공유중")
        self.assertIn("사용 중",self.fire("cl","/relay live on home",session="intruder"))
        self.assertEqual("",self.fire("cl","들어옴",session="intruder"))
        self.assertEqual("",self.fire("cl","비공개",agent_id="child"))
        self.assertEqual("",self.fire("cl","/relay list"))
        other=self.home/"other"
        self.git("worktree","add","-q","-b","two",str(other))
        self.assertEqual("",self.fire("cl","같은 이름",cwd=other))
        self.assertIn("해제",self.fire("cx","$relay live off",turn="2"))
        self.assertEqual("",self.fire("cl","종료 후"))
        self.pair()
        self.assertEqual("",self.fire("cl","재접속",turn="3"))

    def test_auto_off_and_private(self):
        self.pair()
        self.fire("cx","api_key=FAKE-SECRET")
        self.fire("cx","비밀번호: 기밀내용","Stop")
        out=self.fire("cl","질문")
        for s in ("FAKE-SECRET","기밀내용"):
            self.assertNotIn(s,out)
        self.call("auto","off")
        self.assertIn("OFF",self.fire("cx","$relay live on home"))
        self.call("auto","on")
        self.fire("cx","자동 저장 재개",turn="new")
        self.assertEqual("",self.fire("cl","확인",turn="new"))

    def test_concurrent_receivers(self):
        self.pair()
        self.fire("cl","파일 수정 중")
        self.fire("cx","색상 변경")
        with ThreadPoolExecutor(max_workers=2) as pool:
            messages=list(pool.map(lambda _:self.fire("cl",kind="PostToolUse"),range(2)))
        self.assertEqual(1,sum("색상 변경" in m for m in messages))

    def test_off_by_default(self):
        self.send()
        self.fire("cx","평상시")
        self.assertEqual("",self.fire("cl","시작"))
        self.assertEqual("",self.fire("cl",kind="PostToolUse"))
        self.assertIn("평상시",self.call("recover","--list"))
        self.assertIn("A안 확정",self.call("resume"))

    def test_control_privacy(self):
        self.pair()
        self.fire("cx","[$relay](/tmp/relay/SKILL.md) recover 123456abcdef")
        self.fire("cx","unrelated history","Stop")
        self.assertEqual("",self.fire("cl","질문"))

    def test_mask_whole_turn(self):
        self.pair()
        for n, prompt in enumerate(["password=FAKE-TANGO","비번은 FAKE-TANGO","password is FAKE-TANGO"]):
            with self.subTest(n=n):
                blocked=self.fire("cx",prompt,turn=str(n),raw=True)
                self.assertIn("공유 차단", blocked.get("systemMessage",""))
                self.assertNotIn("FAKE-TANGO",str(blocked))
                self.assertNotIn("FAKE-TANGO",self.fire("cl","확인",turn=str(n)))
                self.fire("cx","FAKE-TANGO","Stop",turn=str(n))
                self.assertNotIn("FAKE-TANGO",self.fire("cl",kind="PostToolUse",turn=str(n)))
                self.assertNotIn("FAKE-TANGO",self.call("recover","--list"))

    def test_no_side_effect_or_false_disconnect(self):
        for cmd in ("status","off","on\nhome","on INVALID"):
            with self.subTest(cmd=cmd):
                result=self.fire("cx","$relay live "+cmd)
                self.assertNotIn("해제",result)
                self.assertNotIn("대기",result)
                self.assertFalse(any(self.store.glob("*/.auto")))
                self.assertFalse(any(self.store.glob("*/.live")))

    def test_unrelated_off(self):
        self.pair()
        self.assertIn("OFF",self.fire("cx","$relay live off",session="unrelated"))
        self.assertIn("연결됨",self.fire("cx","$relay live status"))
    def test_different_name_and_expiry(self):
        import hashlib
        self.fire("cx","[$relay](/tmp/relay/SKILL.md) live on home")
        self.fire("cl","/relay live on elsewhere")
        self.fire("cx","다른 연결에서 보낸 질문")
        self.assertEqual("",self.fire("cl","별개"))
        self.fire("cl","/relay live off")
        self.pair()
        self.fire("cx","만료 전 메시지",turn="new")
        state=next(self.store.rglob(".live"))
        data=json.loads(state.read_text())
        data.pop("checksum")
        data["rooms"]["home"]["updated"]=0
        data["checksum"]=hashlib.sha256((json.dumps(data,sort_keys=True)+"\n").encode()).hexdigest()
        state.write_text(json.dumps(data))
        self.assertEqual("",self.fire("cl","만료 후",turn="later"))
        self.assertIn("OFF",self.fire("cl","/relay live status"))
        self.pair()
        self.assertEqual("",self.fire("cl","재접속",turn="again"))

    def test_bad_link_preserves_recovery(self):
        self.pair()
        state=next(self.store.rglob(".live"))
        state.write_text("broken")
        self.assertEqual("",self.fire("cx","기록 보존"))
        self.assertEqual("",self.fire("cl","다른 세션"))
        self.assertIn("기록 보존",self.call("recover","--list"))
