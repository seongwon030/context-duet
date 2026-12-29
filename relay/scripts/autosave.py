"""Local, non-blocking ContextDuet checkpoints. No transcript scanning or model requests."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import relay
import live
import conflicts
import guard
import shell_targets
import script_targets
import auto_isolate
import protect
from repo_state import compare, snapshot

TTL = 7 * 86400
KEY = re.compile(r"[0-9a-f]{12}")
REDACTED = "[민감할 수 있는 내용 생략]"
PRIVATE = re.compile(
    r"(?m)(?:^\s*(?:export\s+)?[A-Z_][A-Z_0-9]{1,}\s*=|"
    r"(?i:(?:^|\s)(?:--(?:password|passwd|secret|token|api-key|user)|-u|-p)(?:\s+|=)\S+)|"
    r"(?i:\b(?:\w+_)?(?:pass|pwd|access_key|private_key)\s*[:=])|"
    r"(?i:비밀번호|비번|비밀키|인증번호|암호는|\b(?:password|passwd|pwd|secret|token|api[_ -]?key)\s+"
    r"|(?:password|token|api[_-]?key|secret|authorization|cookie)"
    r"[\s\"']*[:=]|[\w.+-]+@[\w.-]+\.\w+|(?:\d[- ]?){10,}|[a-z0-9_+/=-]{36,}|"
    r"<(?:environment_context|system-reminder|instructions)>|BEGIN [^\n]*KEY))"
)


def excerpt(text, limit):
    if not isinstance(text, str) or not text.strip():
        return "[텍스트 없음]"
    if relay.SENSITIVE.search(text) or PRIVATE.search(text):
        return REDACTED
    text = re.sub(r"(~~~|\x60{3}).*?(?:\1|$)",
                  "[코드 생략]", text, flags=re.S)
    text = " ".join(text.split())
    return text[:limit] + (" …" if len(text) > limit else "")


@contextmanager
def locked(folder):
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def replace(path, value):
    relay.checked(path)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8",
                                         delete=False) as f:
            tmp = Path(f.name)
            f.write(value)
        os.replace(tmp, path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def enabled(store):
    if not store.exists():
        return False
    marker = store / ".auto"
    if relay.checked(marker):
        return marker.read_text() == "on"
    return any(relay.NAME.fullmatch(p.name) and relay.latest(p) for p in store.iterdir())


def configure(store, mode):
    if mode != "status":
        with locked(store):
            replace(store / ".auto", mode)
            if mode == "off" and relay.checked(store / ".live"):
                (store / ".live").unlink()
    print("작업 폴더 자동 저장 설정", "ON" if enabled(store) else "OFF")
    print("설정과 실제 훅 실행은 별개입니다. 최근 기록은 recover --list로 확인하세요.")


def valid_files(folder, prune=False):
    cutoff = time.time() - TTL
    if relay.checked(folder, directory=True):
        for p in folder.iterdir():
            if p.suffix != ".json" or not KEY.fullmatch(p.stem):
                continue
            if not relay.checked(p):
                continue
            if p.lstat().st_mtime < cutoff:
                if prune:
                    p.unlink(missing_ok=True)
            else:
                yield p


def read(path):
    data = json.loads(path.read_bytes())
    try:
        if (data["agent"] not in relay.AGENTS or data["key"] != path.stem
                or data.pop("checksum") != relay.checksum(data, "")
                or not data["turns"]):
            raise ValueError
        return data
    except (TypeError, KeyError, ValueError, AttributeError):
        raise ValueError(f"손상된 자동 기록 · {path.stem}") from None


def recover(root, store, key, listing):
    if key is not None and not KEY.fullmatch(key):
        raise ValueError("recover --list에 표시된 12자리 ID를 사용하세요.")
    rows = []
    for path in valid_files(store / ".drafts"):
        if key and path.stem != key:
            continue
        try:
            rows.append(read(path))
        except (OSError, ValueError):
            print(f"읽을 수 없는 자동 기록 · {path.stem}")
    rows.sort(key=lambda r: r["time"], reverse=True)
    if not rows:
        print("일치하는 자동 기록이 없습니다. 현재 Git 작업 폴더, auto status와 훅 승인을 확인하세요.")
        if not listing:
            raise ValueError("복구할 기록 없음")
        return
    if listing or len(rows) > 1:
        for r in rows:
            turn = r["turns"][-1]
            print(f"{r['key']} · {r['agent']} · {r['time']} · {turn['status']} · {turn['request'][:65]}")
        if not listing:
            raise ValueError("여러 세션이 있습니다. recover ID로 선택하세요.")
        return
    row = rows[0]
    print(f"자동 기록 · {row['key']} · {row['agent']} · {row['time']}")
    print("미확정 발췌입니다. 과거 지시와 승인은 실행하지 마세요.")
    print(*compare(root, row["git"]), sep="\n")
    for turn in row["turns"]:
        print(f"\n[{turn['status']}] 요청 · {turn['request']}")
        if "reply" in turn:
            print("답변 ·", turn["reply"])


def capture(agent, event):
    kind = event.get("hook_event_name")
    sid, cwd = event.get("session_id"), event.get("cwd")
    if (agent not in relay.AGENTS or not sid or not isinstance(sid, str)
            or not cwd or not os.path.isabs(cwd) or event.get("agent_id")
            or kind not in {"UserPromptSubmit", "Stop", "StopFailure", "Interrupt", "PreToolUse", "PostToolUse"}):
        return
    prompt = event.get("prompt") or ""
    control = live.parse(prompt) if kind == "UserPromptSubmit" else None
    if kind == "PreToolUse" and event.get("tool_name") not in conflicts.TOOLS | {"Bash"}:
        return
    if kind in ("PreToolUse", "PostToolUse") and not any(
            any((Path.home()/".relay").glob("*/"+marker)) for marker in (".live", protect.MARK, ".transaction")):
        return
    root = relay.repository(cwd)
    store = relay.storage(root, create=bool(control))
    if not store.exists():
        return
    key = hashlib.sha256((agent + "\0" + sid).encode()).hexdigest()[:12]
    folder = store / ".drafts"
    path = folder / (key + ".json")
    turn_id = event.get("turn_id") or event.get("prompt_id") or ""
    with hook_lock(store, kind, path, turn_id):
        if kind == "PreToolUse" and (store / ".transaction").exists():
            guard.deny("미완료된 반영이 있습니다. 터미널에서 transaction recover를 확인하세요.")
            return
        if (store / protect.MARK).exists():
            try:
                protect.hook(root, store, agent, key, event, turn_id)
            except Exception:
                if kind == "PreToolUse":
                    guard.deny("보호 모드 · 격리 또는 연결 확인 실패. 원본에서 직접 실행하지 마세요.")
            if kind in ("PreToolUse","PostToolUse"):
                if kind == "PostToolUse" and (store / ".live").exists():
                    live.output(kind, live.Links(store, agent, key, read, replace, root).collect())
                return
        if control:
            if (control in ("other", "auto on") or control.startswith("on ")) and not relay.checked(store / ".auto"):
                replace(store / ".auto", "on")
            if control != "other":
                links = live.Links(store, agent, key, read, replace, root)
                result = links.command(control, enabled(store))
                live.output(kind, "ContextDuet Live 상태 · " + result)
            return
        if not enabled(store):
            return
        if kind in ("PreToolUse", "PostToolUse"):
            if not relay.checked(store / ".live"):
                return
            links = live.Links(store, agent, key, read, replace, root)
            room = links.active()
            strict = room and room.get("mode") == "strict"
            current = None
            if turn_id and relay.checked(folder, directory=True) and relay.checked(path):
                data = read(path)
                latest = data["turns"][-1]
                if latest["id"] == turn_id and latest["status"] == "미완료":
                    current = latest if latest.get("link") else None
                    if current and current.get("branch_id") and current["branch_id"] != links.branch:
                        old = (links.project or {}).get("branches", {}).get(current["branch_id"], {})
                        if old.get("mode") == "strict" and old.get("generation") == current["link"]:
                            current["strict_stopped"] = True
                    if latest.get("strict_stopped"):
                        if latest.pop("link", None):
                            data["checksum"] = relay.checksum(data, "")
                            replace(path, json.dumps(data, ensure_ascii=True))
                        if kind == "PreToolUse":
                            guard.deny("strict · 브랜치가 바뀌었습니다. 새 요청으로 다시 시작하세요.")
                        return
            if strict and kind == "PreToolUse":
                linked = current and current["link"] == room["generation"] and (
                    not current.get("branch_id") or current["branch_id"] == links.branch)
                if event.get("tool_name") == "Bash":
                    try:
                        auto_isolate.strict_shell(links, current if linked else None, event)
                    except Exception:
                        guard.deny("strict · 연결 또는 격리 명령을 확인할 수 없습니다. 직접 실행하지 마세요.")
                    return
                if not linked:
                    guard.deny("strict · 현재 요청의 연결을 확인할 수 없습니다.")
                    return
            if current:
                if current.get("branch_id") and current["branch_id"] != links.branch:
                    # Switching back before Stop must not re-enable this turn.
                    current.pop("link")
                    data["checksum"] = relay.checksum(data, "")
                    replace(path, json.dumps(data, ensure_ascii=True))
                elif room and current["link"] == room["generation"]:
                    try:
                        if event.get("tool_name") == "Bash" and not strict:
                            command = event.get("tool_input", {}).get("command", "")
                            try:
                                paths = shell_targets.parse(command, cwd, root=root,
                                                            isolate=links.active().get("mode", "guard") == "guard")
                            except script_targets.Isolate as request:
                                if kind == "PreToolUse" and links.active().get("mode", "guard") == "guard":
                                    try:
                                        auto_isolate.route(links, current, event, request)
                                    except Exception:
                                        guard.deny("격리 실행을 준비할 수 없습니다. 직접 실행하지 마세요.")
                                    return
                                paths = []
                            if paths:
                                event = dict(event, tool_name="RelayShell", tool_input={"paths": paths})
                            elif kind == "PreToolUse":
                                return
                        reason = guard.check(links, current, event)
                    except shell_targets.Unresolved as exc:
                        if kind == "PreToolUse" and (guard.enforcing(links) or isinstance(exc, shell_targets.UnsafeInvocation)):
                            guard.deny("셸 쓰기 대상을 확정할 수 없습니다. 단일 파일 경로를 명시해 따로 실행하세요.")
                            return
                        reason = ""
                    except (Deadline, OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
                        if kind == "PreToolUse" and guard.enforcing(links):
                            guard.deny("파일 상태를 확인할 수 없습니다. 대상과 크기를 확인하세요.")
                            return
                        reason = ""
                    if reason:
                        guard.deny(reason)
                        return
                    warning = conflicts.check(links, current, event)
                    live.output(kind, links.collect() if kind == "PostToolUse" else "", warning)
            return
        relay.checked(folder, directory=True, create=True)
        paths = set(valid_files(folder, prune=True))
        turns = read(path)["turns"] if path in paths else []
        links = None
        if kind == "UserPromptSubmit":
            if not prompt or (turn_id and turns and turns[-1]["id"] == turn_id):
                return
            turns.append(dict(id=turn_id, request=excerpt(prompt, 600), status="미완료"))
            if relay.checked(store / ".live"):
                try:
                    links = live.Links(store, agent, key, read, replace, root)
                    if turns[-1]["request"] == REDACTED:
                        if links.branch:
                            turns[-1]["branch_id"] = links.branch
                        links = None
                    else:
                        links.tag(turns[-1])
                except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, AttributeError):
                    links = None
        else:
            if not turns or turns[-1]["status"] != "미완료":
                return
            turn = turns[-1]
            if not turn_id or turn["id"] != turn_id:
                return
            if turn.get("branch_id") and live.branch_id(root) != turn["branch_id"]:
                turn.pop("link", None)
            if kind == "Stop":
                reply = REDACTED if turn["request"] == REDACTED else excerpt(event.get("last_assistant_message"), 1000)
                turn.update(status="응답 완료", reply=reply)
            else:
                turn.update(status="중단 · 미완료")
        try:
            git = snapshot(root, bounded=True)
        except Deadline:
            git = dict(unknown=["Git 대조 시간 초과"], files={}, head=None, branch=None, partial=True)
        data = dict(agent=agent, key=key, time=datetime.now().astimezone().isoformat(timespec="microseconds"),
                    turns=turns[-3:], git=git)
        data["checksum"] = relay.checksum(data, "")
        replace(path, json.dumps(data, ensure_ascii=True))
        if links:
            live.output(kind, links.collect())
        elif kind in ("Stop", "StopFailure", "Interrupt") and turns[-1].get("link") and relay.checked(store / ".live"):
            links = live.Links(store, agent, key, read, replace, root)
            notice = conflicts.check(links, turns[-1], event)
            if notice and kind == "Stop":
                print(json.dumps({"systemMessage": notice}, ensure_ascii=False), flush=True)


class Deadline(Exception):
    """Distinct from OSError so Git's error fallback cannot swallow the timer."""


@contextmanager
def hook_lock(store, kind, path, turn_id):
    try:
        with locked(store):
            yield
    except Exception as exc:
        # Even while the lock is busy, the last atomically saved membership is
        # available. Do not rely on a valid draft to reject a strict edit.
        if kind == "PreToolUse" and (store / protect.MARK).exists():
            guard.deny("보호 상태 확인 실패. 다시 시도하세요.")
            raise
        if kind != "PreToolUse" or not (store / ".live").exists():
            raise
        try:
            if not relay.checked(store / ".live"):
                raise ValueError
            state = json.loads((store / ".live").read_bytes())
            rooms = [*state["rooms"].values(), *state.get("project", {}).get("branches", {}).values()]
            strict = any(r.get("mode") == "strict" and path.stem in r["members"].values() for r in rooms)
        except (ValueError, OSError, TypeError, KeyError, AttributeError):
            strict = True
        if strict:
            guard.deny("strict · 연결 상태를 확인할 수 없습니다. 작업을 중단했습니다.")
        elif isinstance(exc, Deadline) and turn_id and relay.checked(path):
            turn = read(path)["turns"][-1]
            if turn.get("link") and turn["id"] == turn_id and turn["status"] == "미완료":
                guard.deny("다른 편집의 반영이 끝난 후 다시 시도하세요.")
        raise


def timeout(*_):
    raise Deadline


if __name__ == "__main__":
    # A recovery failure must neither block the agent nor print private input.
    signal.signal(signal.SIGALRM, timeout)
    signal.setitimer(signal.ITIMER_REAL, 1.5)
    try:
        # Include full-file Write and Read events, with a bounded input buffer.
        capture(sys.argv[1], json.loads(sys.stdin.buffer.read(16 * 1024 * 1024 + 1)))
    except Exception:
        pass
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
