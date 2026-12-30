"""Session-bound, single-use runner for a rewritten shell invocation."""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import subprocess
import sys
import time
from types import SimpleNamespace

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import backups
import conflicts
import guard
import isolate
import live
import portable_isolation
import protect
import relay
import script_targets
import safety
import transaction


def signature(argv):
    return backups.digest(json.dumps(argv).encode())


def runner():
    return [sys.executable, "-I", "-S", "-B", str(Path(__file__).resolve())]


def rewrite(links, event, command):
    output = dict(hookEventName="PreToolUse",
                  updatedInput=dict(event["tool_input"], command=command))
    if links.agent == "codex":
        # Required by Codex's rewrite protocol. Never approve a PermissionRequest.
        output["permissionDecision"] = "allow"
    print(json.dumps({"hookSpecificOutput": output}), flush=True)


def management(words, payload):
    """Rebuild only the installed CLI's own operations, with isolated Python."""
    cli = str(Path(__file__).resolve().with_name("relay.py"))
    pinned = [sys.executable, "-I", "-S", "-B", cli]
    if words[:3] != ["python3", "-B", cli] and words[:5] != pinned:
        return None
    args = words[words.index(cli)+1:]
    if not args:
        return None
    verb = args[0]
    if verb == "backup":
        valid = len(args) == 3 and args[1] == "--"
    elif verb == "restore":
        valid = (len(args) == 6 and args[1] == "--expect" and args[3] == "--"
                 and re.fullmatch("missing|[a-f0-9]{64}", args[2]) and re.fullmatch("[a-f0-9]{64}", args[5]))
    elif verb == "isolate":
        valid = len(args) >= 3 and args[1] in ("python3", "python", "node")
    elif verb == "protect":
        valid = args == ["protect", "status"]
    elif verb == "send":
        valid = bool(payload)
    else:
        valid = verb in ("list", "resume", "recover", "auto")
    if valid and (not payload or verb == "send"):
        return shlex.join(pinned + args) + payload


def strict_shell(links, turn, event):
    """Default to isolation. Never infer read-only behavior from a command prefix."""
    command = event["tool_input"]["command"]
    if not command.strip() or "\0" in command or len(command.encode()) > script_targets.LIMIT:
        raise ValueError("격리할 명령을 확인하세요.")
    line, payload = command, ""
    # Only accept the skill's quoted, non-expanding JSON here-document.
    if "relay.py" in command and " <<'RELAY_JSON'\n" in command:
        header, _, body = command.partition(" <<'RELAY_JSON'\n")
        if body.rstrip().endswith("\nRELAY_JSON"):
            value = json.loads(body.rstrip().removesuffix("\nRELAY_JSON"))
            if isinstance(value, dict):
                line = header
                payload = " <<'RELAY_JSON'\n" + json.dumps(value) + "\nRELAY_JSON"
    try:
        words = shlex.split(line)
    except ValueError:
        words = []
    canonical = bool(words) and shlex.join(words) == line
    # Re-quote alternate literal spellings. Never pass the raw shell text through.
    if words and (canonical or re.fullmatch(r"""[\w /.,:@%+='"-]+""", line)):
        if not payload and (words in (["pwd"], ["/bin/pwd"], ["ls"], ["/bin/ls"]) or
                            (words[0] in ("cat", "/bin/cat") and
                             (len(words) == 2 or (len(words) == 3 and words[1] == "--"))
                             and not words[-1].startswith("-"))):
            safe = shlex.join(["/bin/" + Path(words[0]).name, *words[1:]])
        else:
            safe = management(words, payload)
        if safe:
            if safe != command:
                rewrite(links, event, safe)
            return
    if not turn:
        raise ValueError("현재 요청의 Live 연결을 확인할 수 없습니다.")
    if canonical and not payload and words[:5] == runner():
        if len(words) != 11 or words[5:7] != [links.agent, links.key]:
            raise ValueError("격리 명령이 바뀌었습니다.")
        context(links.root, links.store, links.agent, links.key, words[7], words[8:], cwd=event["cwd"])
        return
    route(links, turn, event, script_targets.Isolate(["/bin/sh", "-c", command], None, command))


def route(links, turn, event, request):
    """Record metadata only. The host evaluates and runs the replacement."""
    argv, entry, source = request.args
    if relay.sensitive(" ".join(argv)):
        raise ValueError("민감정보로 보이는 명령 인자는 격리 실행할 수 없습니다.")
    room = links.active()
    now = time.time()
    jobs = {k:v for k,v in room.get("jobs", {}).items() if v["expires"] > now}
    portable_isolation.backend(links.root)
    if len(jobs) >= 32:
        raise ValueError("격리 실행 불가")
    nonce = secrets.token_hex(12)
    jobs[nonce] = dict(agent=links.agent, key=links.key, event=turn["event"], expires=now+300,
                       mode=room.get("mode", "guard"), policy=room.get("policy"),
                       cwd=backups.digest(os.fsencode(Path(event["cwd"]).resolve())),
                       scope=backups.scope(links.root), args=signature(argv),
                       entry=backups.digest(os.fsencode(entry)) if entry else None,
                       source=backups.digest(source.encode()))
    room["jobs"] = jobs
    links.save()
    rewrite(links, event, shlex.join([*runner(), links.agent, links.key, nonce, *argv]))


def context(root, store, agent, key, nonce, argv, claimed=None, cwd=None):
    from autosave import read, replace, enabled
    if agent not in live.PEER or not re.fullmatch("[a-f0-9]{12}",key):
        raise ValueError("유효하지 않은 실행 요청")
    if relay.checked(store / protect.MARK):
        links = protect.Links(root, store, agent, key)
    elif enabled(relay.history(root, store)):
        links = live.Links(store, agent, key, read, replace, root)
    else:
        raise ValueError("유효하지 않은 실행 요청")
    room = links.active()
    job = claimed or (room.get("jobs", {}).get(nonce) if room else None)
    draft = links.draft(key, agent)
    turn = draft["turns"][-1] if draft else {}
    if (not job or not room or room.get("mode", "guard") not in ("guard", "strict")
            or room.get("mode", "guard") != job.get("mode", "guard") or room.get("policy") != job.get("policy")
            or job["agent"] != agent or job["key"] != key or job["expires"] <= time.time()
            or turn.get("event") != job["event"] or turn.get("status") != "미완료"
            or turn.get("link") != room["generation"] or job["args"] != signature(argv)
            or job["cwd"] != backups.digest(os.fsencode(Path(cwd).resolve() if cwd else Path.cwd()))
            or job["scope"] != backups.scope(root)):
        raise ValueError("연결, 요청 또는 실행 인자가 바뀌었습니다. 반영 중단")
    return links, turn, job


def check_file(root, name, version):
    data, mode = backups.read_file(root, name)
    if (hashlib.sha256(data).digest() if data is not None else None) != version:
        raise ValueError("충돌 · 격리 실행 중 원본이 변경됐습니다. 반영 중단")
    return data, mode


def plan(links, turn, job, copy, before, after):
    root, store = links.root, links.store
    names = sorted(n for n in before.keys() | after.keys() if before.get(n) != after.get(n))
    transaction.ready(store)
    if len(names) > 32:
        raise ValueError("한 번에 32개 파일까지만 반영합니다.")
    scope = job["scope"] if links.name else links.branch
    room = links.active()
    records = room.setdefault("guard_files", {})
    changes = {}
    for name in names:
        if (not backups.eligible(root, name) or not (root / name).parent.is_dir()
                or any(x.lower() in (".codex",".claude",".agents",".relay") for x in Path(name).parts)):
            raise ValueError("지원하지 않는 파일 또는 경로입니다. 반영 중단")
        old, mode = backups.read_file(root, name)
        baseline = before.source.get(name)
        raced = old != baseline
        new = check_file(copy, name, after[name])[0] if name in after else None
        target = conflicts.identify(root, root, name)
        if not target or target[2] != name or backups.busy(root, store, name):
            raise ValueError("충돌 · 편집 예약 또는 대상 경로 변경")
        keys = list(guard._keys(scope, target))
        if old is not None and room.get("guard_overflow") and not any(k in records for k in keys):
            raise ValueError("충돌 · 파일을 다시 읽으세요.")
        path_record = records.get(keys[0], {})
        if raced:
            if path_record.get(links.agent) != [links.key, transaction.version(baseline)]:
                raise ValueError("충돌 · 격리 전 파일을 읽지 않았습니다.")
            if any(records.get(k, {}).get("pending") for k in keys):
                raise ValueError("충돌 · 편집 중인 파일입니다.")
            new = safety.merge(baseline, old, new)
        else:
            for k in keys:
                reason = guard._blocked(links, turn, records.get(k, {}), transaction.version(old), "", time.time())
                if reason:
                    raise ValueError("충돌 · " + conflicts.display(name) + " · " + reason)
        safety.peer_diff(links, job["scope"], path_record, name, old, new)
        if old != new:
            changes[name] = old, new, mode

    return changes


def publish(root, store, refresh, copy, before, after):
    from autosave import locked
    with locked(store):
        links, turn, job = refresh()
        changes = plan(links, turn, job, copy, before, after)
    if not changes:
        print("ContextDuet · 격리 실행 완료 · 반영 0 개", flush=True)
        return
    # A Stop or another edit must still reach the hook while tests run.
    verify = safety.validate(root, store, changes)
    with locked(store):
        links, turn, job = refresh()
        if changes != plan(links, turn, job, copy, before, after):
            raise ValueError("충돌 · 테스트 중 반영 대상 변경")
        scope = job["scope"] if links.name else links.branch
        room = links.active()
        records = room.setdefault("guard_files", {})
        folder = store / ".backups"
        for name, (old, new, mode) in changes.items():
            if old is not None:
                backups.save(folder, backups.key(job["scope"], name), old)
        def complete():
            for name, (old, new, _) in changes.items():
                if new is not None:
                    backups.save(folder, backups.key(job["scope"], name), new)
                current = transaction.version(new)
                for k in guard._keys(scope, conflicts.identify(root, root, name)):
                    record = records.get(k, {})
                    record.pop("pending", None)
                    record["writer"] = links.key
                    safety.remember(record, links.key, old, new)
                    record[links.agent] = [links.key, current]
                    guard._put(room, k, record)
            links.save()

        transaction.commit(root, store, changes, complete, job["scope"], verify)
    for name, (old, _, _) in changes.items():
        if old != before.source.get(name):
            print("ContextDuet · 3-way 병합", conflicts.display(name), flush=True)
    print("ContextDuet · 격리 실행 완료 · 반영", len(changes), "개", flush=True)


def main(agent, key, nonce, *argv):
    from autosave import locked
    root = relay.repository()
    store = relay.storage(root)
    with locked(store):
        links, turn, job = context(root, store, agent, key, nonce, argv)
        # macOS rejects nested sandbox profiles. Probe with a fixed executable
        # before consuming the ticket so the host can request one native approval.
        if sys.platform == "darwin" and agent == "codex" and subprocess.run(
                [isolate.SANDBOX, "-p", "(version 1)(allow default)(deny network*)(deny file-write*)",
                 "/usr/bin/true"], timeout=3, capture_output=True).returncode:
            raise ValueError(f"중첩 격리 불가 · 작업 {nonce[:8]}. 원본을 실행하지 마세요. "
                             "이미 표시된 일회용 ContextDuet 격리 명령의 범위를 확인한 후 "
                             "해당 명령만 개별 승인하세요. 확인할 수 없으면 중단하세요.")
        del links.active()["jobs"][nonce]
        links.save()
    entry = None
    if job["entry"]:
        for arg in argv[1:]:
            if arg.startswith("-"):
                continue
            path = (Path.cwd()/arg).resolve()
            if path.is_relative_to(root):
                rel = path.relative_to(root).as_posix()
                if backups.digest(os.fsencode(rel)) == job["entry"]:
                    entry = rel
                    break
        if not entry:
            raise ValueError("스크립트 경로가 변경됐습니다.")
    args = SimpleNamespace(runtime=argv[0], arguments=list(argv[1:]))
    with isolate.execute(root, args, entry, job["source"]) as (copy,before,after):
        def refresh():
            return context(root, store, agent, key, nonce, argv, claimed=job)
        publish(root, store, refresh, copy, before, after)


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except (OSError, subprocess.SubprocessError):
        print("ContextDuet · 격리 실행 오류. 원본을 확인하세요.", file=sys.stderr)
        sys.exit(1)
    except (ValueError, RuntimeError) as exc:
        print(f"ContextDuet · {exc}", file=sys.stderr)
        sys.exit(1)
