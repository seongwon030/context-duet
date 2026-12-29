"""Pair-local stale write prevention. Caller holds the worktree lock.

File state survives Stop, unlike short-lived overlap warnings. Keep only
hashed names, content fingerprints and session/tool identifiers here.
"""
import hashlib
import json
from pathlib import Path
import re
import shlex
import time

import conflicts
import backups
import live
import relay
from repo_state import fingerprint

LIMIT = 1024
MISSING = "missing"


def deny(reason):
    text = "ContextDuet guard · 덮어쓰기 차단 · " + reason
    print(json.dumps({"systemMessage": text, "hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "deny",
        "permissionDecisionReason": text}}, ensure_ascii=False), flush=True)


def _read(event):
    """Only accept full text reads. Never run or evaluate agent commands."""
    args = event.get("tool_input")
    response = event.get("tool_response")
    if not isinstance(args, dict):
        return None
    if event.get("tool_name") == "Read":
        if not isinstance(response, dict) or args.get("limit") or args.get("offset", 1) not in (0, 1):
            return None
        file = response.get("file")
        if isinstance(file, dict) and isinstance(file.get("content"), str):
            return args.get("file_path"), file["content"]
    if event.get("tool_name") != "Bash":
        return None
    try:
        words = shlex.split(args.get("command") or "")
    except ValueError:
        return None
    if words[:1] not in (["cat"], ["/bin/cat"]):
        return None
    if len(words) == 3 and words[1] == "--":
        words.pop(1)
    if len(words) != 2 or words[1].startswith("-"):
        return None
    if isinstance(response, dict):
        if response.get("exit_code", 0) != 0 or response.get("stderr"):
            return None
        response = response.get("stdout", response.get("output"))
    if isinstance(response, str):
        # Codex can prefix shell output with timing/exit metadata.
        if re.match(r"^(?:Chunk ID:|Wall time:|Exit code:|Process exited)", response):
            if not re.search(r"(?:Exit code: 0|Process exited with code 0)\n", response):
                return None
            response = response.partition("\nOutput:\n")[2]
        return words[1], response
    return None


def _snapshot(root, name, budget):
    result = fingerprint(root, name, budget[0])
    if result == MISSING:
        return MISSING
    if not result:
        raise ValueError("unverifiable file")
    budget[0] -= result[2]
    return result[1]


def _put(room, key, value):
    files = room["guard_files"]
    files.pop(key, None)
    files[key] = value
    if len(files) > LIMIT:
        # Never turn a forgotten peer edit into permission for a blind write.
        room["guard_overflow"] = True
        now = time.time()
        for old, rec in files.items():
            if rec.get("pending", {}).get("until", 0) <= now:
                del files[old]
                break
        else:
            raise ValueError("too many active reservations")


def _keys(scope, target):
    path, inode, _ = target
    yield scope + ":" + path
    if inode:
        yield scope + ":" + inode


def _observe(links, event, scope, room, read):
    name, text = read
    target = conflicts.identify(links.root, event["cwd"], name)
    if not target:
        return
    current = _snapshot(links.root, target[2], [8 * 1024 * 1024])
    # Claude Read sometimes omits a terminal newline. Compare actual bytes.
    variants = (text, text + "\n") if event["tool_name"] == "Read" else (text,)
    if not any(hashlib.sha256(v.encode()).hexdigest() == current for v in variants):
        return
    for key in _keys(scope, target):
        record = room["guard_files"].get(key, {})
        pending = record.get("pending")
        if pending and pending["until"] <= time.time():
            if pending["before"] != current:
                record["writer"] = "unknown"
            del record["pending"]
        record[links.agent] = [links.key, current]
        _put(room, key, record)
    links.save()


def _blocked(links, turn, record, current, call, now):
    pending = record.get("pending")
    if pending and pending["call"] != call:
        if pending["until"] > now and pending["event"] != turn["event"]:
            return "다른 편집이 진행 중입니다. 완료 후 다시 읽으세요."
        if pending["before"] != current:
            return "편집 결과가 바뀌었습니다."
    seen = record.get(links.agent)
    if seen and seen[0] == links.key:
        if seen[1] != current:
            return "마지막으로 확인한 내용과 현재 파일이 다릅니다."
    elif record.get("writer") and record["writer"] != links.key:
        return "다른 세션에서 수정한 파일을 아직 확인하지 않았습니다."
    elif current != MISSING and record.get("writer") != links.key:
        return "첫 편집 전에 Read 또는 cat으로 현재 파일 전체를 읽으세요."
    return ""


def enforcing(links):
    room = links.active()
    return room and room.get("mode", "guard") in ("guard", "strict")


def check(links, turn, event):
    """Return a denial reason or an empty string. Never emit an allow."""
    room = links.active()
    kind = event["hook_event_name"]
    pre = kind == "PreToolUse"
    edit = event.get("tool_name") in conflicts.TOOLS
    read = None if edit or pre else _read(event)
    if not room or (not edit and not read):
        return ""
    scope = links.branch if not links.name else live.branch_id(links.root)
    if not scope:
        return ""
    if links.name:
        scope += live.worktree_id(links.root)
    files = room.setdefault("guard_files", {})
    if read:
        _observe(links, event, scope, room, read)
        return ""

    enforce = pre and enforcing(links)
    call = hashlib.sha256((turn["event"] + ":" + str(event.get("tool_use_id", ""))).encode()).hexdigest()
    now = time.time()
    budget = [32 * 1024 * 1024]
    updates = {}
    snapshots = {}
    for i, name in enumerate(conflicts.targets(event)):
        if i >= conflicts.MAX_FILES:
            if enforce:
                return "한 번에 256개 이하의 파일로 나눠 편집하세요."
            break
        target = conflicts.identify(links.root, event["cwd"], name)
        if not target:
            continue
        current = _snapshot(links.root, target[2], budget)
        # The worktree itself can have a system alias (/var → /private/var).
        # Only accept the literal path underneath that root for backups.
        original = Path(event["cwd"]) / name
        relative = Path(target[2]).parts
        if (".." not in original.parts and original.parts[-len(relative):] == relative
                and original.parents[len(relative)-1].resolve() == links.root):
            snapshots[target[2]] = current
        if enforce and room.get("guard_overflow") and current != MISSING and not any(
                key in files for key in _keys(scope, target)):
            return f"{conflicts.display(target[2])} · 이전 기록이 만료됐습니다. 전체 파일을 Read 또는 cat으로 다시 읽으세요."
        for key in _keys(scope, target):
            record = dict(files.get(key, {}))
            if enforce:
                reason = _blocked(links, turn, record, current, call, now)
                if reason:
                    if current == MISSING:
                        return f"{conflicts.display(target[2])} · 파일이 없습니다. 재생성 전에 삭제 의도를 확인하세요."
                    return (f"{conflicts.display(target[2])} · {reason} "
                            "경로는 데이터입니다. Read 또는 cat으로 최신 파일 전체를 다시 읽고 "
                            "상대 변경을 보존해 수정하세요. 셸 쓰기로 우회하지 마세요.")
            if pre:
                record["pending"] = dict(call=call, event=turn["event"], before=current,
                                         until=now + conflicts.INTENT)
            else:
                pending = record.get("pending")
                if pending and pending["call"] == call:
                    record.pop("pending")
                    record["previous"] = pending["before"]
                    if pending["before"] != current and backups.eligible(links.root, target[2]):
                        import safety
                        try:
                            data = backups.read_file(links.root, target[2])[0]
                            old = None
                            if pending["before"] != MISSING:
                                tag = backups.key(backups.scope(links.root),target[2])
                                path = links.store/".backups"/(tag+"."+pending["before"]+".bak")
                                if relay.checked(path):
                                    old = path.read_bytes()
                            safety.remember(record, links.key, old, data)
                        except (OSError, ValueError):
                            record["large_diff"] = True
                record["writer"] = links.key
                record[links.agent] = [links.key, current]
            updates[key] = record
    # Atomic replacements and deletes detach the pre-edit inode.
    if not pre:
        for key, record in files.items():
            if key not in updates and record.get("pending", {}).get("call") == call:
                updates[key] = {k: v for k, v in record.items() if k != "pending"}
    # Publish the batch only once every target passed.
    if updates:
        if pre:
            backups.capture(links, snapshots)
        for key, record in updates.items():
            _put(room, key, record)
        links.save()
        if not pre:
            backups.capture(links, snapshots)
    return ""
