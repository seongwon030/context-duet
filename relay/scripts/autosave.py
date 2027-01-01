"""Local, non-blocking ContextDuet checkpoints. No transcript scanning or model requests."""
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
import portable_fs
import privacy
import live
import conflicts
import guard
import shell_targets
import script_targets
import auto_isolate
import protect
from repo_state import compare, snapshot

TTL = relay.DRAFT_TTL
KEY = re.compile(r"[0-9a-f]{12}")
REDACTED = "[민감할 수 있는 내용 생략]"

def hidden_reason(prompt):
    # A long confirmed decision is omitted as a whole, never truncated into a rule.
    if excerpt(prompt, 600, keep_lines=True) != REDACTED:
        return ''
    return 'privacy' if privacy.sensitive(prompt) or privacy.EXCERPT.search(prompt) else 'length'


def blocked_notice(reason, source=''):
    cause = '결정문 길이 초과' if reason == 'length' else '민감정보 의심'
    retry = '결정문을 600자 이내로 줄여' if reason == 'length' else '민감한 내용을 빼고'
    if source:
        action = f'이번 작업의 양방향 공유가 중단됐습니다. 대시보드에서 변경을 검토한 뒤 {retry} 새 작업으로 시작하세요.'
    else:
        action = f'이번 요청과 응답을 공유하지 않습니다. {retry} 다시 보내세요.'
    return f'ContextDuet · 공유 차단 · {source}{cause}. {action}'


def excerpt(text, limit, *, keep_lines=False):
    if not isinstance(text, str) or not text.strip():
        return "[텍스트 없음]"
    if privacy.sensitive(text) or privacy.EXCERPT.search(text):
        return REDACTED
    text = re.sub(r"(~~~|\x60{3}).*?(?:\1|$)",
                  "[코드 생략]", text, flags=re.S)
    if keep_lines and re.search(r"(?m)^[ \t]*(?:확정|DECISION)\s+", text):
        # Never turn a following line into part of a confirmed policy.
        text = "\n".join(" ".join(line.split()) for line in text.splitlines())
        if len(text) > limit:
            return REDACTED
    else:
        text = " ".join(text.split())
    return text[:limit] + (" …" if len(text) > limit else "")


@contextmanager
def locked(folder):
    if os.name == "nt" and __name__ == "__main__":
        # Windows lacks SIGALRM. Bound hook contention and retain the usual
        # fail-closed hook_failure decision for guarded pre-tool events.
        end = time.monotonic() + 1.5
        while True:
            try:
                fd = portable_fs.lock_folder(folder, blocking=False)
                break
            except BlockingIOError:
                if time.monotonic() >= end:
                    raise Deadline
                time.sleep(.025)
    else:
        fd = portable_fs.lock_folder(folder)
    try:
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
        value = marker.read_text()
        if value not in ("on", "off"):
            raise ValueError("자동 저장 설정이 손상되었습니다. auto on 또는 auto off를 선택하세요.")
        return value == "on"
    return any(relay.NAME.fullmatch(p.name) and relay.latest(p) for p in store.iterdir())


def configure(store, mode):
    if store.exists():
        with locked(store.parent):
            # A broken checkpoint must not prevent revoking consent.
            if mode != "status":
                set_mode(store, mode)
            try:
                list(valid_files(store / ".drafts", prune=True))
            except (OSError, ValueError):
                print("일부 자동 기록을 정리하지 못했습니다. 기록 경로와 권한을 확인하세요.")
            diagnostic = store / ".hook-error"
            if mode == "status" and relay.checked(diagnostic):
                error = json.loads(diagnostic.read_bytes())
                if error["event"] in EVENTS and error["category"] in ("timeout", "state", "internal"):
                    print("최근 훅 오류 ·", error["event"], error["category"], int(error["time"]))
    print("작업 폴더 자동 저장 설정", "ON" if enabled(store) else "OFF")
    print("설정과 실제 훅 실행은 별개입니다. 최근 기록은 recover --list로 확인하세요.")


def set_mode(store, mode):
    replace(store / ".auto", mode)
    if mode == "off" and relay.checked(store / ".live"):
        (store / ".live").unlink()


def valid_files(folder, prune=False):
    cutoff = time.time() - TTL
    if relay.checked(folder, directory=True):
        for p in folder.iterdir():
            if p.suffix != ".json" or not KEY.fullmatch(p.stem):
                continue
            if not relay.checked(p):
                continue
            if p.lstat().st_mtime <= cutoff:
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
    paths = []
    if store.exists():
        with locked(store.parent):
            paths = list(valid_files(store / ".drafts", prune=True))
    for path in paths:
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


EVENTS = {"UserPromptSubmit", "Stop", "StopFailure", "Interrupt", "PreToolUse", "PostToolUse"}


def session_key(agent, sid):
    return hashlib.sha256((agent + "\0" + sid).encode()).hexdigest()[:12]


def capture(agent, event):
    kind = event.get("hook_event_name")
    sid, cwd = event.get("session_id"), event.get("cwd")
    if (agent not in relay.AGENTS or not sid or not isinstance(sid, str)
            or not cwd or not os.path.isabs(cwd) or event.get("agent_id")
            or kind not in EVENTS):
        return
    prompt = event.get("prompt") or ""
    control = live.parse(prompt) if kind == "UserPromptSubmit" else None
    if control == "history":
        return
    if kind == "PreToolUse" and event.get("tool_name") not in conflicts.TOOLS | {"Bash", "PowerShell", "Powershell", "powershell", "pwsh"}:
        return
    root = relay.repository(cwd)
    store = relay.storage(root, create=bool(control))
    if not store.exists():
        return
    key = session_key(agent, sid)
    records = relay.history(root, store, create=bool(control))
    if not records.exists() and not any((store / p).exists() for p in (protect.MARK, ".transaction")):
        return
    if (records / ".duet-link").exists():
        try:
            import duet_events
            duet_events.record(records, root, agent, event)
        except Deadline:
            raise
        except Exception:
            pass  # Telemetry must never interfere with the guard decision.
    folder = records / ".drafts"
    path = folder / (key + ".json")
    turn_id = event.get("turn_id") or event.get("prompt_id") or ""
    expired_peer = None
    if kind == "Stop" and relay.checked(records / ".always-on"):
        import always
        # The other host needs this same lock to publish its first revision.
        if __name__ == "__main__" and os.name != "nt":
            signal.setitimer(signal.ITIMER_REAL, always.FIRST_EDIT_GRACE + 1.5)
        try:
            expired_peer = always.wait_for_first_edit(root, records, agent, key, event, turn_id)
        finally:
            if __name__ == "__main__" and os.name != "nt":
                signal.setitimer(signal.ITIMER_REAL, 1.5)
    with locked(store):
        if kind == "PreToolUse" and (store / ".transaction").exists():
            guard.deny("미완료된 반영이 있습니다. 터미널에서 transaction recover를 확인하세요.")
            return
        if kind == "PreToolUse" and event.get("tool_name") in ("PowerShell", "Powershell", "powershell", "pwsh"):
            if guarded(store, records, key):
                guard.deny("PowerShell 편집 경로를 확인할 수 없습니다. 파일 편집 도구를 사용하세요.")
            return
        if (store / protect.MARK).exists():
            try:
                protect.hook(root, store, agent, key, event, turn_id)
            except Exception as exc:
                diagnostic(records, kind, exc)
                if kind == "PreToolUse":
                    guard.deny("보호 모드 · 격리 또는 연결 확인 실패. 원본에서 직접 실행하지 마세요.")
            if kind in ("PreToolUse","PostToolUse"):
                if kind == "PostToolUse" and (records / ".live").exists():
                    live.output(kind, live.Links(store, agent, key, read, replace, root).collect())
                return
        if kind == "UserPromptSubmit" and live.is_codex_suggestion(agent, prompt):
            return
        if control:
            if (control in ("other", "auto on") or control.startswith("on ")) and not relay.checked(records / ".auto"):
                replace(records / ".auto", "on")
            if control != "other":
                links = live.Links(store, agent, key, read, replace, root)
                result = links.command(control, enabled(records))
                live.output(kind, "ContextDuet Live 상태 · " + result)
            return
        hint = warning = ""
        if relay.checked(records / ".always-on"):
            import always
            consumed, hint, warning = always.handle(root, records, agent, key, event, turn_id, expired_peer=expired_peer)
            if consumed:
                return
        if not enabled(records):
            if hint or warning:
                live.output(kind,hint,warning)
            return
        if kind in ("PreToolUse", "PostToolUse"):
            if not relay.checked(records / ".live"):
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
            if not prompt:
                return
            duplicate = turn_id and turns and turns[-1]["id"] == turn_id
            request = excerpt(prompt, 600, keep_lines=True)
            if duplicate:
                if not warning and request != REDACTED:
                    return
                # An updated request can arrive after the original hook. Revoke its
                # old Live tag before Stop can attach a reply to the old request.
                turns.pop()
            turns.append(dict(id=turn_id, request=request, status="미완료"))
            if relay.checked(records / ".live"):
                try:
                    links = live.Links(store, agent, key, read, replace, root)
                    if warning or request == REDACTED:
                        if not warning and (links.name or links.eligible()):
                            warning = blocked_notice(hidden_reason(prompt))
                        if links.branch:
                            turns[-1]["branch_id"] = links.branch
                        links = None
                    else:
                        links.tag(turns[-1])
                except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, AttributeError) as exc:
                    diagnostic(records, kind, exc)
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
        if links or hint or warning:
            live.output(kind, hint or (links.collect() if links else ""), warning)
        elif kind in ("Stop", "StopFailure", "Interrupt") and turns[-1].get("link") and relay.checked(records / ".live"):
            links = live.Links(store, agent, key, read, replace, root)
            notice = conflicts.check(links, turns[-1], event)
            if notice and kind == "Stop":
                print(json.dumps({"systemMessage": notice}, ensure_ascii=False), flush=True)


class Deadline(Exception):
    """Distinct from OSError so Git's error fallback cannot swallow the timer."""


def diagnostic(records, kind, exc):
    category = ("timeout" if isinstance(exc, Deadline) else
                "state" if isinstance(exc, (ValueError, OSError, KeyError)) else "internal")
    try:
        if relay.checked(records, directory=True):
            replace(records / ".hook-error", json.dumps(dict(event=kind, category=category, time=int(time.time()))))
    except Exception:
        pass  # No private fallback logs if the store itself is inaccessible.


def guarded(store, records, key):
    if any(os.path.lexists(store / p) for p in (protect.MARK, ".transaction")):
        return True
    if os.path.lexists(records / ".always-on"):
        return True
    path = records / ".live"
    if not relay.checked(path):
        return False
    state = json.loads(path.read_bytes())
    if state.pop("checksum") != relay.checksum(state, ""):
        return True
    rooms = [*state["rooms"].values(), *state.get("project", {}).get("branches", {}).values()]
    return any(r.get("mode") != "warn" and key in r["members"].values() for r in rooms)


def hook_failure(agent, event, exc):
    # A lock timeout must result in exactly one decision. Locate the state even
    # if Git failed before capture could obtain the lock.
    if not isinstance(event, dict) or event.get("hook_event_name") not in EVENTS:
        return
    kind = event["hook_event_name"]
    try:
        here = Path(event["cwd"]).resolve()
        root = next((p for p in (here, *here.parents) if (p/".git").exists()), None)
        if not root:
            return
        store = relay.storage(root)
        if not store.exists():
            return
        records = relay.history(root, store)
        diagnostic(records, kind, exc)
        key = session_key(agent, event["session_id"])
        deny = guarded(store, records, key)
    except Exception:
        deny = True
    if kind == "PreToolUse" and deny:
        guard.deny("보호 상태 확인 실패 · auto status를 확인하고 다시 시도하세요.")


def timeout(*_):
    raise Deadline


if __name__ == "__main__":
    # Emit no original event, transcript or exception text.
    if os.name == "nt":
        sys.stdout.reconfigure(encoding="utf-8")
    else:
        signal.signal(signal.SIGALRM, timeout)
        signal.setitimer(signal.ITIMER_REAL, 1.5)
    event = {}
    try:
        raw = sys.stdin.buffer.read(16 * 1024 * 1024 + 1)
        event = json.loads(raw)
        capture(sys.argv[1], event)
    except Exception as exc:
        if os.name != "nt":
            signal.setitimer(signal.ITIMER_REAL, 0)
        hook_failure(sys.argv[1], event, exc)
    finally:
        if os.name != "nt":
            signal.setitimer(signal.ITIMER_REAL, 0)
