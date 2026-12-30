"""Opt-in macOS user locks for accidental writes. All operations hold the store lock."""
import ctypes
import json
import os
from pathlib import Path
import secrets
import stat
import sys
import tempfile
from types import SimpleNamespace
import shlex

import backups
import conflicts
import guard
import live
import relay
from repo_state import git

MARK = ".protect"
ROOM = ".protect-room"
LOCK = getattr(stat, "UF_IMMUTABLE", 2)


def load(store, name=MARK):
    path = store / name
    if not relay.checked(path):
        return None
    data = json.loads(path.read_bytes())
    if data.pop("checksum", None) != relay.checksum(data, ""):
        raise ValueError("보호 기록이 손상됐습니다.")
    return data


def save(store, data, name=MARK):
    from autosave import replace
    replace(store / name, json.dumps(dict(data, checksum=relay.checksum(data, ""))))


def identity(info):
    return [info.st_dev, info.st_ino, info.st_birthtime]


def member(root, name):
    p = Path(name)
    if p.is_absolute() or ".." in p.parts or any(x.lower()==".git" for x in p.parts):
        raise ValueError("보호 경로 오류")
    path = root / p
    if path.resolve() != path:
        raise ValueError("연결된 경로를 보호할 수 없습니다.")
    return path


def flag(root, name, expected, enable):
    # Change flags on the checked inode, never on a path resolved a second time.
    fd = os.open(member(root, name), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if identity(info) != expected or info.st_uid != os.getuid():
            raise ValueError("보호할 파일의 식별자가 바뀌었습니다.")
        if bool(info.st_flags & LOCK) == enable:
            return
        flags = info.st_flags | LOCK if enable else info.st_flags & ~LOCK
        if ctypes.CDLL(None, use_errno=True).fchflags(fd, ctypes.c_uint(flags)):
            code = ctypes.get_errno()
            raise OSError(code, os.strerror(code))
        if bool(os.fstat(fd).st_flags & LOCK) != enable:
            raise ValueError("잠금 변경을 확인할 수 없습니다.")
    finally:
        os.close(fd)


def inventory(root, checking=False, known=(), service_uid=None):
    # A directory remains locked even after its last child was deleted.
    names = {".", *known}
    for raw in git(root, "ls-files", "-co", "--exclude-standard", "-z").split(b"\0"):
        if not raw:
            continue
        p = Path(os.fsdecode(raw))
        if service_uid is not None and str(p) == ".relay-writer":
            continue
        path = member(root, p)
        if not path.exists():
            continue
        if not stat.S_ISREG(path.lstat().st_mode):
            raise ValueError("일반 파일만 지원합니다. 서브모듈을 확인하세요.")
        names.add(str(p))
        names.update(map(str,p.parents))
        if len(names) > 20000:
            raise ValueError("보호 대상 한도 초과")
    rows = {}
    for name in sorted(names):
        info = member(root, name).lstat()
        if (info.st_uid != (service_uid or os.getuid()) or bool(info.st_flags & LOCK) != checking
                or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode) and info.st_nlink == 1)):
            raise ValueError("기존 잠금, 소유자, 링크 또는 파일 형식을 확인하세요.")
        rows[name] = identity(info)
    return rows


def release(root, store, data):
    """Also works after an interrupted activation or replacement."""
    import snapshots
    baseline = snapshots.before_stop(root, data)
    data["phase"] = "releasing"
    save(store, data)
    rows = dict(data["locks"])
    pending = data.get("pending")
    if pending:
        name, new = pending
        try:
            actual = identity(member(root, name).lstat())
        except FileNotFoundError:
            rows.pop(name, None)
        else:
            if actual == new:
                rows[name] = new
    failures = []
    for name, expected in rows.items():
        try:
            flag(root, name, expected, False)
        except FileNotFoundError:
            continue
        except (ValueError, OSError):
            failures.append(name)
    if failures:
        raise ValueError("보호 해제 미완료 · 경로와 권한 확인 후 protect off 재시도 · " +
                         ", ".join(map(conflicts.display, failures[:3])))
    (store / ROOM).unlink(missing_ok=True)
    (store / MARK).unlink()
    snapshots.after_stop(root, baseline)


def activate(root, store):
    import snapshots
    import transaction
    transaction.ready(store)
    if sys.platform != "darwin" or root in (Path.home(), Path("/")):
        raise ValueError("macOS의 별도 Git 작업 폴더에서만 지원합니다.")
    if root.stat().st_dev != store.stat().st_dev:
        raise ValueError("보호 작업 폴더와 ContextDuet 저장소가 같은 볼륨이어야 합니다.")
    generation = secrets.token_hex(12)
    data = dict(scope=backups.scope(root), generation=generation, phase="starting", locks=inventory(root))
    baseline = snapshots.boundary(root)
    save(store, data)
    try:
        for name, expected in data["locks"].items():
            flag(root, name, expected, True)
        if (data["scope"] != backups.scope(root) or inventory(root, checking=True) != data["locks"]
                or snapshots.boundary(root) != baseline):
            raise ValueError("보호 준비 중 파일 또는 브랜치 변경")
        save(store, dict(mode="strict", generation=generation, turns={}), ROOM)
        data["phase"] = "active"
        save(store, data)
    except BaseException:
        release(root, store, data)
        raise
    return data


def active(root, store):
    if sys.platform != "darwin":
        raise ValueError("파일 잠금은 macOS에서만 지원합니다.")
    data = load(store)
    if data and data.get("service"):
        import writer
        if data["phase"] != "active" or not writer.trusted(root) or data["scope"] != backups.scope(root):
            raise ValueError("전용 서비스 상태 오류 · service status 및 service recover를 확인하세요.")
        return data
    if (not data or data["phase"] != "active" or data["scope"] != backups.scope(root)
            or data.get("pending") or identity(root.stat()) != data["locks"]["."]
            or not root.stat().st_flags & LOCK):
        raise ValueError("보호 상태 또는 브랜치가 변경됐습니다. protect status와 protect off를 확인하세요.")
    return data


def apply(root, store, name, content, mode, validate, create_only=False):
    """Publish one already-validated file. Stage bytes before unlocking anything."""
    path = root / name
    if not relay.checked(store / MARK):
        if content is None:
            validate()
            path.unlink()
        else:
            backups.atomic(path, content, mode, validate, create_only)
        return
    data = active(root, store)
    if data.get("service"):
        import writer
        return writer.publish(root, store, data, name, content, validate, create_only)
    locks = data["locks"]
    parent = str(Path(name).parent)
    old = locks.get(name)
    if parent not in locks or create_only != (old is None):
        raise ValueError("보호 목록과 파일 상태가 다릅니다.")
    tmp = new = None
    try:
        if content is not None:
            with tempfile.NamedTemporaryFile(dir=store, delete=False) as out:
                tmp = Path(out.name)
                out.write(content)
                os.fchmod(out.fileno(), mode)
                out.flush()
                os.fsync(out.fileno())
                new = identity(os.fstat(out.fileno()))
        if old:
            flags = member(root, name).lstat().st_flags
            if not flags & LOCK:
                raise ValueError("원본 잠금이 해제됐습니다.")
            if flags & ~(LOCK | stat.UF_HIDDEN | stat.UF_NODUMP):
                raise ValueError("보존할 수 없는 파일 플래그가 있습니다.")
            if tmp and flags != LOCK:
                os.chflags(tmp, flags & ~LOCK, follow_symlinks=False)
        data["pending"] = [name, new]
        save(store, data)
        try:
            # Git checks and reads must finish while the original is still locked.
            validate()
            flag(root, parent, locks[parent], False)
            if old:
                flag(root, name, old, False)
            if content is None:
                path.unlink()
                del locks[name]
            else:
                if create_only:
                    backups.create(tmp, path)
                else:
                    os.replace(tmp, path)
                locks[name] = new
        finally:
            try:
                try:
                    if name in locks:
                        flag(root, name, locks[name], True)
                finally:
                    flag(root, parent, locks[parent], True)
                data.pop("pending")
                save(store, data)
            except (OSError, ValueError) as exc:
                # The pending journal still names both possible inodes. Block
                # further publishes rather than guessing which bytes survived.
                raise ValueError("반영 또는 잠금 복구 미완료 · 일부 변경이 남을 수 있습니다. "
                                 "protect off 후 backup으로 원본을 확인하세요.") from exc
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)


class Links:
    """Independent file observations. Protection never opts the user into Live."""
    name = "protected"

    def __init__(self, root, store, agent, key):
        self.root, self.store, self.agent, self.key = root, store, agent, key
        state = active(root, store)
        self.room = load(store, ROOM)
        if not self.room or self.room["generation"] != state["generation"]:
            raise ValueError("보호 기록이 바뀌었습니다.")

    def active(self):
        return self.room

    def save(self):
        save(self.store, self.room, ROOM)

    def draft(self, key, agent):
        turn = self.room["turns"].get(key)
        return {"turns":[turn]} if turn else None


def hook(root, store, agent, key, event, turn_id):
    import auto_isolate
    kind = event["hook_event_name"]
    # Revoke pending tickets even when a checkout temporarily changes branch.
    if kind not in ("PreToolUse", "PostToolUse"):
        room = load(store, ROOM)
        if not room:
            return
        turns = room["turns"]
        tag = backups.digest(turn_id.encode()) if turn_id else None
        if kind != "UserPromptSubmit" and tag and turns.get(key, {}).get("id") != tag:
            return
        turns.pop(key, None)
        room["jobs"] = {n:j for n,j in room.get("jobs",{}).items() if j["key"] != key}
        if kind == "UserPromptSubmit" and tag:
            turns[key] = dict(id=tag, event=secrets.token_hex(12), status="미완료", link=room["generation"])
            if len(turns) > 128:
                del turns[next(iter(turns))]
        save(store, room, ROOM)
        return
    links = Links(root, store, agent, key)
    room = links.room
    turns = room["turns"]
    turn = turns.get(key)
    if not turn_id or not turn or turn["id"] != backups.digest(turn_id.encode()):
        turn = None
    if kind == "PreToolUse":
        if event.get("tool_name") == "Bash":
            auto_isolate.strict_shell(links, turn, event)
        else:
            guard.deny("보호 모드 · 직접 편집 대신 격리되는 Bash 명령으로 변경하세요.")
    elif kind == "PostToolUse":
        if turn and event.get("tool_name") in ("Bash","Read"):
            guard.check(links, turn, event)


def terminal(root, store, args, generation):
    import auto_isolate
    import isolate
    if not args.command:
        raise ValueError("protect run -- 명령을 지정하세요.")
    key = secrets.token_hex(6)
    shell = SimpleNamespace(runtime="/bin/sh",arguments=["-c",shlex.join(args.command)])
    with isolate.execute(root, shell, expected=True) as (copy, before, after):
        def refresh():
            links = Links(root, store, "terminal", key)
            if links.room["generation"] != generation:
                raise ValueError("보호 모드가 바뀌었습니다.")
            scope = backups.scope(root)
            records = links.room.setdefault("guard_files", {})
            for name, version in args.expect:
                target = conflicts.identify(root, Path.cwd(), name)
                if not target or target[2] not in before or before[target[2]].hex() != version:
                    raise ValueError("충돌 · 지정한 파일 버전이 다릅니다.")
                for k in guard._keys(scope, target):
                    record = records.setdefault(k, {})
                    record["terminal"] = [key, version]
            return links, {"event":key}, {"scope":scope}
        auto_isolate.publish(root, store, refresh, copy, before, after)


def run(root, store, args):
    if sys.platform != "darwin":
        if args.action == "status":
            print("ContextDuet protect OFF · macOS 전용")
            return
        raise ValueError("파일 잠금은 macOS에서만 지원합니다.")
    from autosave import locked
    if not store.exists():
        if args.action in ("status","off"):
            print("ContextDuet protect OFF")
            return
        raise ValueError("먼저 protect on을 실행하세요.")
    with locked(store):
        data = load(store)
        if data and data.get("service") and args.action != "run":
            if args.action != "status":
                raise ValueError("전용 서비스는 service stop으로 해제하세요.")
            import writer
            writer.rpc(store, active(root, store), "status")
            print("ContextDuet protect ON · service")
            return
        if args.action == "off":
            if data:
                release(root, store, data)
            print("ContextDuet protect OFF")
            return
        if args.action == "on" and not data:
            data = activate(root, store)
        if args.action != "run":
            if not data:
                print("ContextDuet protect OFF")
                return
            active(root, store)
            if inventory(root, checking=True, known=data["locks"]) != data["locks"]:
                raise ValueError("잠금 불일치 · protect off로 해제 후 다시 확인하세요.")
            print("ContextDuet protect ON · 잠금", len(data["locks"]), "개 · 작업 폴더 전체 연결에 적용")
            return
        generation = active(root, store)["generation"]
    terminal(root, store, args, generation)
