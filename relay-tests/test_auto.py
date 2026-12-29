import json
import os
import re
import subprocess
import sys
import time
import test_relay as base


class AutoTests(base.unittest.TestCase):
    setUp = base.RelayTests.setUp
    call = base.RelayTests.call
    git = base.RelayTests.git
    send = base.RelayTests.send

    def hook(self, event="UserPromptSubmit", text="철새-129 제목순", session="abc", agent="codex",
             turn="1", cwd=None, **extra):
        data = dict(hook_event_name=event, session_id=session, cwd=str(cwd or self.root))
        data["turn_id" if agent=="codex" else "prompt_id"] = turn
        data["prompt" if event=="UserPromptSubmit" else "last_assistant_message"] = text
        data.update(extra)
        p = subprocess.run([sys.executable, "-B", str(base.SCRIPT.with_name("autosave.py")), agent],
                           cwd=self.home, input=json.dumps(data), text=True, env=self.env,
                           capture_output=True, timeout=4)
        self.assertEqual((p.returncode,p.stdout,p.stderr), (0,"",""))

    def test_scope_manual_and_off(self):
        self.hook()
        self.assertFalse(self.store.exists())
        self.send()
        note = next(self.store.rglob("*.md"))
        original = note.read_bytes()
        self.hook()
        self.assertIn("철새-129",self.call("recover"))
        self.assertIn("미완료",self.call("recover"))
        self.hook("Stop","최신순 전환")
        self.assertIn("최신순 전환",self.call("recover"))
        self.assertNotIn("최신순 전환",self.call("resume"))
        self.assertEqual(note.read_bytes(),original)
        self.call("auto","off")
        self.hook(text="덮어쓰지마",turn="2")
        self.assertNotIn("덮어쓰지마",self.call("recover"))
        self.assertIn("OFF", self.call("auto","status"))

    def test_isolation_and_choice(self):
        self.call("auto","on")
        self.hook()
        self.hook(agent="claude-code",text="다른 세션")
        menu = self.call("recover", ok=False)
        ids = re.findall(r"\b[0-9a-f]{12}\b",menu)
        self.assertEqual(len(ids),2,menu)
        one,two = [self.call("recover",i) for i in ids]
        self.assertNotEqual("다른 세션" in one,"다른 세션" in two)
        self.assertIn("철새-129", one+two)
        other=self.home/"two"
        self.git("worktree","add","-q","-b","branch",str(other))
        self.assertNotIn("철새-129",self.call("recover","--list",cwd=other))
        self.assertIn("codex",self.call("recover","--list"))

    def test_interrupt_and_late_stop(self):
        self.call("auto","on")
        self.hook()
        self.hook("Stop","1차 응답")
        self.hook(text="B로 교체",turn="2")
        self.hook("Stop","잘못된 과거 응답",turn="1")
        self.file.write_text("mid-edit")
        out = self.call("recover")
        for expected in ("미완료","1차 응답","B로 교체","home.txt"):
            self.assertIn(expected,out)
        self.assertNotIn("잘못된 과거 응답",out)
        self.hook("Stop","2차 응답",turn="2")
        self.hook(text="$relay recover",turn="3")
        self.hook("Stop","복구 반복 금지",turn="3")
        out=self.call("recover")
        self.assertIn("2차 응답",out)
        self.assertNotIn("복구 반복 금지",out)
        self.assertEqual("mid-edit",self.file.read_text())

    def test_private_bounded(self):
        self.call("auto","on")
        for i in range(6):
            self.hook(text=f"발화번호{i}",turn=str(i))
            self.hook("Stop","답변",turn=str(i))
        self.hook(text="비밀번호: HIDDEN_123",turn="6")
        self.hook("Stop","secret@example.org",turn="6")
        self.hook(text="api_key=HIDDEN_123",turn="7")
        self.hook("Stop","TOKEN=HIDDEN_123",turn="7")
        out=self.call("recover")
        self.assertNotIn("발화번호0",out)
        self.assertIn("발화번호5",out)
        for p in self.store.rglob("*.json"):
            self.assertEqual(p.stat().st_mode & 0o777,0o600)
            for s in ["HIDDEN_123","secret@example.org","발화번호0"]:
                self.assertNotIn(s,p.read_text())

    def test_expire_and_links(self):
        self.call("auto","on")
        self.hook()
        record=next(self.store.rglob("*.json"))
        past=time.time()-8*86400
        os.utime(record,(past,past))
        self.assertNotIn("철새-129",self.call("recover","--list"))
        self.hook(text="교체",session="next")
        self.assertFalse(record.exists())
        file=next(self.store.rglob("*.json"))
        file.unlink()
        file.symlink_to(self.file)
        self.hook(session="next")
        self.assertEqual(self.file.read_text(),"start")

    def test_relay_commands_and_invalid_input(self):
        self.call("auto","on")
        self.hook(text="/relay resume foo",agent="claude-code")
        self.hook("Stop","출력",agent="claude-code")
        self.hook(session="",text="unknown")
        self.hook(agent_id="subagent")
        self.hook(cwd=self.home)
        self.assertFalse(list(self.store.rglob("*.json")))

    def test_unpaired_stop(self):
        self.call("auto","on")
        self.hook(turn="1")
        self.hook(text="2차 요청",turn="2")
        self.hook("Stop","예전 답변",turn="")
        self.assertNotIn("예전 답변",self.call("recover"))
        self.hook(text="실제 미완료",turn="")
        self.hook(text="/relay recover",turn="")
        self.hook("Stop","다른 요청의 답변",turn="")
        self.assertNotIn("다른 요청의 답변",self.call("recover"))

    def test_incomplete_snapshot(self):
        self.call("auto","on")
        for i in range(105):
            (self.root/f"untracked-{i}").write_text("a")
        self.hook()
        out=self.call("recover")
        self.assertIn("확인 불가",out)
        self.assertNotIn("변경 경로",out)

    def test_unknown_bound(self):
        self.call("auto","on")
        for i in range(155):
            (self.root/f"hidden-{i}").write_text("a")
        self.git("add",".")
        self.git("update-index","--assume-unchanged",*[f"hidden-{i}" for i in range(155)])
        self.hook()
        data=json.loads(next(self.store.rglob("*.json")).read_bytes())
        self.assertLessEqual(len(data["git"]["unknown"]),101)

    def test_cli_sensitive(self):
        self.call("auto","on")
        for idx,example in enumerate(["mysql --password testvalue","curl -u demo:testvalue https://example.invalid",
                                      "export DB_PASS=testvalue"]):
            self.hook(text=example,turn=str(idx))
        self.assertNotIn("testvalue",self.call("recover"))

    def test_git_deadline_preserves_request(self):
        from unittest.mock import patch
        sys.path.insert(0,str(base.SCRIPT.parent))
        self.addCleanup(sys.path.pop,0)
        import autosave
        self.call("auto","on")
        event=dict(hook_event_name="UserPromptSubmit",session_id="test",cwd=str(self.root),prompt="소중한 요청")
        with patch.dict(os.environ,self.env),patch("repo_state.git",side_effect=autosave.timeout):
            autosave.capture("codex",event)
        out=self.call("recover")
        self.assertIn("소중한 요청",out)
        self.assertIn("시간 초과",out)

    def test_slow_git_on_explicit_recovery(self):
        self.call("auto","on")
        self.hook()
        import shutil
        git = shutil.which("git")
        bin_dir = self.home / "slow"
        bin_dir.mkdir()
        wrapper = bin_dir / "git"
        wrapper.write_text('#!/bin/sh\nif [ "$2" = rev-parse ]; then sleep 3.1; fi\nexec "' + git + '" "$@"\n')
        wrapper.chmod(0o700)
        self.env["PATH"]=str(bin_dir)+os.pathsep+self.env["PATH"]
        self.assertIn("철새-129",self.call("recover"))
