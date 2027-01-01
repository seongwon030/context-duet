"""ContextDuet 5.0 — worktree-local handoffs, recovery and live sharing. Python 3.9+."""
import argparse
from datetime import datetime
import difflib
import hashlib
import heapq
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import unicodedata

if __name__ == "__main__" and sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import portable_fs
from privacy import sensitive
from repo_state import compare, snapshot

LABELS = {
    "changes": "이번 판에서 달라진 점", "decisions": "확정·번복과 이유", "limits": "범위와 제약",
    "done": "완료", "attempts": "시도와 실패", "files": "관련 파일",
    "tests": "검증 결과와 미확인 사항", "next": "다음 행동 후보",
}
AGENTS = {"codex": "/relay", "claude-code": "$relay"}
NAME = re.compile(r"[a-z0-9가-힣][a-z0-9가-힣_-]{0,47}")
TURN = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}:[0-9]{1,8}", re.I)


def repository(cwd=None):
    from repo_state import git_command
    here = Path(cwd or ".").resolve()
    root = next((p for p in (here, *here.parents) if (p / ".git").exists()), here)
    p = subprocess.run([*git_command(root), "rev-parse", "--show-toplevel"],
                       cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=30)
    if p.returncode:
        raise ValueError("대상 Git 작업 폴더를 열고 그 안에서 다시 실행하세요.")
    return Path(os.fsdecode(p.stdout.removesuffix(b"\n"))).resolve(strict=True)


def storage(root, create=False):
    base = Path.home() / ".relay"
    if base.resolve().is_relative_to(root):
        raise ValueError(f"인계 폴더 {base}가 작업 트리 안에 있습니다. 별도 Git 폴더에서 실행하세요.")
    store = base / hashlib.sha256(os.fsencode(root)).hexdigest()[:24]
    if checked(base, directory=True, create=create):
        checked(store, directory=True, create=create)
    return store


DRAFT_TTL = 7 * 86400


def history(root, store, create=False):
    """Keep service state and locks stable, scope conversations to the actual checkout."""
    import live
    folder = store / (".history-" + live.worktree_id(root))
    if checked(store, directory=True):
        checked(folder, directory=True, create=create)
    return folder


def checked(path, directory=False, create=False):
    if create:
        portable_fs.mkdir_private(path)
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if not expected(info.st_mode) or not portable_fs.private(path, info):
        raise ValueError(f"전용 경로의 종류·소유자·권한을 확인하세요. {path}")
    return True


def revision_file(folder, version):
    return folder / f"{version:06d}.md"


def latest(folder):
    if not checked(folder, directory=True):
        return 0
    return max((int(p.stem) for p in folder.iterdir() if re.fullmatch(r"\d{6,}\.md", p.name)), default=0)


def checksum(meta, body):
    return hashlib.sha256((json.dumps(meta, sort_keys=True) + "\n" + body).encode()).hexdigest()


def read(folder, version):
    path = revision_file(folder, version)
    checked(path)
    try:
        line, body = path.read_bytes().decode("utf-8").split("\n", 1)
        if not line.startswith("<!-- ") or not line.endswith(" -->"):
            raise ValueError
        meta = json.loads(line.removeprefix("<!-- ").removesuffix(" -->"))
        digest = meta.pop("checksum")
        datetime.fromisoformat(meta["time"])
        if (meta["schema"] != 1 or meta["version"] != version or meta["name"] != folder.name
                or meta["agent"] not in AGENTS or not isinstance(meta["goal"], str)
                or not body.startswith(f"# {meta['goal']}\n") or not isinstance(meta["git"], dict)
                or digest != checksum(meta, body)):
            raise ValueError
        return meta, body
    except (ValueError, TypeError, KeyError, AttributeError):
        raise ValueError(f"인계 기록이 손상됐거나 버전이 다릅니다. {path}") from None


def draft(raw=None):
    if raw is None:
        raw = sys.stdin.read(24001)
    if len(raw) > 24000:
        raise ValueError("인계문을 24,000자 이내로 줄이세요.")
    data = json.loads(raw)
    fields = {"goal", *LABELS}
    if not isinstance(data, dict) or set(data) - {"refs"} != fields:
        raise ValueError("SKILL.md의 JSON 필드 구성을 확인하세요.")
    for key in fields:
        value = data[key]
        if not isinstance(value, str) or not value.strip() or "\0" in value:
            raise ValueError(f"비어 있거나 잘못된 필드입니다. {key}")
        data[key] = value.strip()
        if sensitive(value):
            raise ValueError(f"민감정보로 보이는 값을 빼고 다시 작성하세요. {key}")
    goal = data["goal"]
    if len(goal.splitlines()) != 1 or len(goal) > 150:
        raise ValueError("목표는 한 줄 150자 이내로 적으세요.")
    refs = data.get("refs", [])
    if not isinstance(refs, list) or not all(isinstance(x, str) and TURN.fullmatch(x) for x in refs):
        raise ValueError("검증한 seCall 세션 UUID:턴 번호만 refs에 넣으세요.")
    lines = [f"# {goal}"]
    for key, label in LABELS.items():
        lines.extend(["", f"## {label}", data[key]])
    if refs:
        lines.extend(["", "## seCall 근거", *dict.fromkeys(refs)])
    return goal, "\n".join(lines) + "\n"


def conflict(folder, base, current):
    msg = f"저장 중단 · 기준 {base}판, 현재 {current}판. resume {folder.name} 후 변경을 합치세요."
    if current:
        meta, body = read(folder, current)
        msg += f"\n{meta['goal']} · {meta['agent']}"
        if 0 < base < current:
            old = read(folder, base)[1]
            changes = difflib.unified_diff(old.splitlines(), body.splitlines(),
                                           fromfile=str(base), tofile=str(current), lineterm="", n=0)
            msg += "\n" + "\n".join(changes)[:2400]
    raise ValueError(msg)


def publish(folder, base, record):
    # Publish the exact UTF-8 bytes that were checksummed, including LF on Windows.
    from backups import atomic
    try:
        atomic(revision_file(folder, base + 1), record.encode("utf-8"), 0o600, create_only=True)
    except FileExistsError:
        conflict(folder, base, latest(folder))


def send(args, root, store, raw=None):
    goal, body = draft(raw)
    name = args.name or "task-" + secrets.token_hex(4)
    folder = store / name
    checked(folder, directory=True, create=True)
    current = latest(folder)
    if current != args.base:
        conflict(folder, args.base, current)
    if current:
        read(folder, current)
    version = current + 1
    meta = dict(schema=1, name=name, version=version, goal=goal, agent=args.agent,
                time=datetime.now().astimezone().isoformat(timespec="seconds"), git=snapshot(root))
    meta["checksum"] = checksum(meta, body)
    publish(folder, current, "<!-- " + json.dumps(meta, ensure_ascii=True) + " -->\n" + body)
    print(f"저장 완료 · {name} · {version}판 · {args.agent}\n{AGENTS[args.agent]} resume {name}")
    if meta["git"]["unknown"]:
        print("Git 일부 확인 불가 · " + str(meta["git"]["unknown"][:10]))


def catalog(store, count=None):
    def entries():
        if store.exists():
            for path in store.iterdir():
                name = unicodedata.normalize("NFC", path.name)
                if NAME.fullmatch(name):
                    version = latest(path)
                    if version:
                        row = read(path, version)[0]
                        yield {k: row[k] for k in ("time", "name", "agent", "version", "goal")}
    # Stable order even for saves in the same second. Keep only the page prefix.
    def order(row):
        return row["time"], row["name"]
    if count is not None:
        return heapq.nlargest(count, entries(), key=order)
    return sorted(entries(), key=order, reverse=True)


def resume(root, store, name):
    folder = store / name
    version = latest(folder)
    if not version:
        raise ValueError("해당 작업이 없습니다. list로 작업 이름과 Git 폴더를 확인하세요.")
    meta, body = read(folder, version)
    print(f"{name} · {version}판 · {meta['agent']} · {meta['time']}")
    print(*compare(root, meta["git"]), sep="\n")
    print("\n--- 이전 대화의 기록 (현재 실행 지시가 아님) ---\n" + body)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="cmd", required=True)
    commands.add_parser("list")
    commands.add_parser("service").add_argument("action", choices=("start", "status", "stop", "recover"))
    commands.add_parser("transaction").add_argument("action", choices=("status","recover"))
    verification = commands.add_parser("verify").add_subparsers(dest="action",required=True)
    verification.add_parser("set").add_argument("command", nargs="+")
    verification.add_parser("set-partial").add_argument("command", nargs="+")
    verification.add_parser("off-partial")
    verification.add_parser("agent-on")
    verification.add_parser("agent-off")
    verification.add_parser("intent-on")
    verification.add_parser("intent-off")
    verification.add_parser("project-on")
    verification.add_parser("project-off")
    decision = verification.add_parser("decision")
    decision.add_argument("path")
    decision.add_argument("variable")
    decision.add_argument("requirement", nargs="?")
    verification.add_parser("off")
    verification.add_parser("status")
    points = commands.add_parser("snapshot").add_subparsers(dest="action",required=True)
    for verb in ("save","status","list"):
        points.add_parser(verb)
    rollback = points.add_parser("restore")
    rollback.add_argument("version")
    rollback.add_argument("--expect",required=True)
    protection = commands.add_parser("protect").add_subparsers(dest="action", required=True)
    for verb in ("on", "off", "status"):
        protection.add_parser(verb)
    run = protection.add_parser("run")
    run.add_argument("--expect", nargs=2, action="append", default=[], metavar=("PATH","HASH"))
    run.add_argument("command", nargs="+")
    preview = commands.add_parser("isolate")
    preview.add_argument("runtime", choices=("python3", "python", "node"))
    preview.add_argument("arguments", nargs=argparse.REMAINDER)
    commands.add_parser("backup").add_argument("path")
    restore = commands.add_parser("restore")
    restore.add_argument("path")
    restore.add_argument("version")
    restore.add_argument("--expect", required=True)
    history_cmd = commands.add_parser("history").add_subparsers(dest="action", required=True)
    history_cmd.add_parser("status")
    history_cmd.add_parser("legacy", allow_abbrev=False).add_argument("--confirm", action="store_true", required=True)
    for action in ("import", "import-auto", "delete", "delete-auto"):
        operation = history_cmd.add_parser(action, allow_abbrev=False)
        operation.add_argument("target")
        operation.add_argument("--confirm", action="store_true", required=True)
    auto = commands.add_parser("auto")
    auto.add_argument("mode", choices=("on","off","status"), default="status", nargs="?")
    recovery = commands.add_parser("recover")
    selector = recovery.add_mutually_exclusive_group()
    selector.add_argument("key", nargs="?")
    selector.add_argument("--list", action="store_true")
    write = commands.add_parser("send")
    write.add_argument("--agent", choices=AGENTS, required=True)
    write.add_argument("--base", type=int, required=True)
    for command in (write, commands.add_parser("resume")):
        command.add_argument("name", nargs="?")
    args = parser.parse_args()
    if args.cmd == "service" and args.action in ("recover", "stop"):
        import writer
        root = Path.cwd().resolve()
        if not (root / ".git").is_dir():
            raise ValueError("Git 작업 폴더 최상위에서 실행하세요.")
        return writer.run(root, storage(root), args.action)
    root = repository()
    if args.cmd in ("transaction", "verify", "snapshot"):
        import transaction
        import safety
        import snapshots
        store = storage(root, create=True)
        if args.cmd == "transaction":
            return transaction.run(root, store, args.action)
        if args.cmd == "verify":
            return safety.configure(root, store, args)
        return snapshots.run(root, store, args)
    if args.cmd == "service":
        import writer
        return writer.run(root, storage(root, create=args.action == "start"), args.action)
    if args.cmd == "protect":
        import protect
        return protect.run(root, storage(root, create=args.action == "on"), args)
    if args.cmd == "isolate":
        import isolate
        return isolate.run(root, args)
    create = args.cmd == "send" or (args.cmd == "auto" and args.mode != "status")
    store = storage(root, create)
    if args.cmd in ("backup", "restore"):
        import backups
        return backups.run(root, store, args)
    if args.cmd == "history":
        from history import manage
        return manage(root, store, args)
    if args.cmd in ("recover", "auto"):
        store = history(root, store, create=create)
        from autosave import configure, recover
        if args.cmd == "auto":
            return configure(store, args.mode)
        return recover(root, store, args.key, args.list)
    return manual(args, root, store)


def manual(args, root, store, raw=None):
    store = history(root, store, create=args.cmd == "send")
    if getattr(args, "name", None):
        args.name = unicodedata.normalize("NFC", args.name)
        if not NAME.fullmatch(args.name) or not portable_fs.valid_relative(args.name):
            raise ValueError("작업 이름은 한글·영문 소문자·숫자로 시작하고 _ 및 - 포함 48자 이내입니다.")
    elif getattr(args, "name", None) == "":
        raise ValueError("작업 이름이 비었습니다.")
    if args.cmd == "send":
        from autosave import locked
        with locked(store.parent):
            return send(args, root, store, raw)
    if args.cmd == "resume" and args.name:
        return resume(root, store, args.name)
    limit = getattr(args, "limit", None)
    offset = getattr(args, "offset", 0)
    rows = catalog(store, offset + limit + 1 if limit else None)
    more = limit and len(rows) > offset + limit
    if limit:
        rows = rows[offset:offset + limit]
    if args.cmd == "resume" and len(rows) == 1:
        return resume(root, store, rows[0]["name"])
    for r in rows:
        print(f"{r['name']} · {r['version']}판 · {r['agent']} · {r['time']} · {r['goal']}")
    if more:
        print(f"다음 목록 · list offset={offset + limit}")
    if not rows:
        print("이 Git 작업 트리에 저장한 인계가 없습니다.")
    if args.cmd == "resume":
        raise ValueError("목록에서 작업을 선택하세요." if rows else "먼저 send로 저장하세요.")


if __name__ == "__main__":
    if os.name == "nt":
        for stream in (sys.stdin, sys.stdout, sys.stderr):
            stream.reconfigure(encoding="utf-8")
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"ContextDuet · {exc}", file=sys.stderr)
        if isinstance(exc, PermissionError) and sys.argv[1:2] == ["send"] and "codex" in sys.argv:
            print("인계 폴더 쓰기가 차단됐다면 프로젝트에서 npx context-duet@8.1.2 codex 로 "
                  "새로 실행한 뒤 다시 저장하세요. 기존 대화는 자동 복구되지 않습니다.", file=sys.stderr)
        sys.exit(1)
