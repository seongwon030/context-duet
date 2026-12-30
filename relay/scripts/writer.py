"""User-side service lifecycle. No scripts or Git commands run in the writer."""
import base64
import json
import os
from pathlib import Path
import secrets
import shlex
import socket
import stat
import subprocess
import sys
import time

import backups
import protect
import relay
if sys.platform == "darwin":
    import writer_service as service

HELPER = "70c16c0c03f157709579fe933890245a770d42ee794c9bfdd1bbde4484df61ec"


def bound(root, state):
    info = root.lstat()
    return (state and state.get("service") and state.get("uid") == info.st_uid
            and info.st_uid != os.getuid() and not info.st_mode & 0o022
            and state["locks"]["."] == protect.identity(info))


def trusted(root):
    """Only grant per-command Git trust to the recorded worktree with our own .git."""
    if sys.platform != "darwin":
        return False
    dot = root / ".git"
    try:
        info = dot.lstat()
        if info.st_uid != os.getuid() or not stat.S_ISDIR(info.st_mode):
            return False
        state = protect.load(relay.storage(root))
        return bound(root, state) and state["git"] == protect.identity(info)
    except (OSError, ValueError, KeyError):
        return False


def rpc(store, state, op, **message):
    generation = state["generation"]
    packet = json.dumps(dict(message, generation=generation, op=op)).encode() + b"\n"
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(10)
        # macOS limits Unix socket addresses to 104 bytes.
        cwd = os.open(".", os.O_DIRECTORY | os.O_RDONLY)
        try:
            os.chdir(store)
            try:
                sock.connect(".writer-" + generation)
            except PermissionError as exc:
                raise ValueError("로컬 서비스 연결 권한 없음 · 요청을 보내지 않았습니다. "
                                 "터미널에서 상태를 확인하고 해당 ContextDuet 명령만 개별 승인하세요.") from exc
        finally:
            os.fchdir(cwd)
            os.close(cwd)
        sock.sendall(packet)
        with sock.makefile("rb") as f:
            result = f.readline(32)
        if result != (b"" if op == "stop" else b"ok\n"):
            raise ValueError("쓰기 서비스에서 경로 또는 파일 버전 불일치로 거부했습니다.")


def publish(root, store, state, name, content, validate, create_only):
    before, _ = backups.read_file(root, name)
    if create_only != (before is None):
        raise ValueError("쓰기 대상이 변경되었습니다.")
    expected = "missing" if before is None else backups.digest(before)
    validate()
    try:
        rpc(store, state, "publish", name=name, expected=expected,
            body=None if content is None else base64.b64encode(content).decode())
    except OSError as exc:
        raise ValueError("서비스 응답 중단 · 일부 변경이 남을 수 있습니다. backup으로 확인하세요.") from exc
    if backups.read_file(root, name)[0] != content:
        raise ValueError("쓰기 결과를 확인할 수 없습니다. backup으로 확인하세요.")


def authorize(root, store, state, action, digest="-"):
    # Pin the exact standalone helper bytes before displaying system authorization.
    helper = Path(service.__file__).resolve()
    source = helper.read_bytes()
    if helper.is_relative_to(root) or backups.digest(source) != HELPER:
        raise ValueError("작업 폴더 외부의 검증된 ContextDuet 설치본이 필요합니다.")
    source = source.decode()
    command = shlex.join(["/usr/bin/env", "-i", "PATH=/usr/bin:/bin", "LANG=en_US.UTF-8",
                          "/usr/bin/python3", "-I", "-S", "-B", "-c", source,
                          str(root), str(store), state["generation"], str(os.getuid()), action, digest])
    script = ("on run argv\n"
              "do shell script (item 1 of argv) with prompt (item 2 of argv) "
              "with administrator privileges\nend run")
    result = subprocess.run(["/usr/bin/osascript", "-e", script, "cd / && " + command,
                             f"ContextDuet writer {action}\n{root}"], capture_output=True)
    if result.returncode:
        reason = result.stderr.decode(errors="replace").strip().splitlines()
        raise ValueError("관리자 인증 또는 쓰기 서비스 오류 · " + (reason[-1][:200] if reason else "취소"))


def clear(store, state):
    for name in (".writer-" + state["generation"], ".writer-plan", protect.ROOM, protect.MARK):
        (store / name).unlink(missing_ok=True)


def start(root, store):
    from autosave import replace
    import snapshots
    import transaction
    transaction.ready(store)
    dot = root / ".git"
    if (sys.platform != "darwin" or not os.getuid() or root in (Path.home(), Path("/"))
            or root.parent.stat().st_uid != os.getuid() or root.parent.stat().st_mode & 0o077
            or not stat.S_ISDIR(dot.lstat().st_mode) or dot.stat().st_uid != os.getuid()
            or os.path.lexists(root / service.JOURNAL)):
        raise ValueError("macOS 개인 전용 상위 폴더(0700) 안의 독립 Git 저장소가 필요합니다.")
    locks = protect.inventory(root)
    baseline = snapshots.boundary(root)
    rows = {}
    size = 0
    for name in locks:
        if name != ".":
            service.parts(name)
        info = (root / name).lstat()
        if not stat.S_ISDIR(info.st_mode):
            size += info.st_size
        if info.st_flags or info.st_mode & 0o7000 or size > 128 * service.LIMIT:
            raise ValueError("파일 플래그 또는 용량 한도를 확인하세요.")
        rows[name] = service.row(info)
    plan = json.dumps(rows)
    if len(plan) >= 16 * service.LIMIT:
        raise ValueError("보호 대상 한도 초과")
    state = dict(service=True, phase="starting", generation=secrets.token_hex(12),
                 scope=backups.scope(root), git=protect.identity(dot.stat()), locks={".":locks["."]})
    replace(store / ".writer-plan", plan)
    protect.save(store, state)
    try:
        authorize(root, store, state, "start", backups.digest(plan.encode()))
    except (OSError, ValueError):
        if not os.path.lexists(root / service.JOURNAL):
            clear(store, state)
        raise
    for _ in range(200):
        time.sleep(.05)
        try:
            if root.stat().st_uid == os.getuid():
                continue
            rpc(store, state, "status")
            break
        except OSError:
            continue
    else:
        raise ValueError("시작을 확인할 수 없습니다. service recover로 정리하세요.")
    state["uid"] = root.stat().st_uid
    protect.save(store, state)
    try:
        if not trusted(root) or backups.scope(root) != state["scope"]:
            raise ValueError("준비 중 작업 폴더 변경")
        now = protect.inventory(root, service_uid=state["uid"])
        if now.keys() != locks.keys() or snapshots.boundary(root) != baseline:
            raise ValueError("준비 중 파일 목록 변경")
    except Exception:
        stop(root, store, state, False)
        raise
    protect.save(store, dict(mode="strict", generation=state["generation"], turns={}), protect.ROOM)
    state["phase"] = "active"
    protect.save(store, state)
    return state


def stop(root, store, state, recover):
    import snapshots
    if protect.identity(root.stat()) != state["locks"]["."]:
        raise ValueError("원래 작업 폴더에서만 해제할 수 있습니다.")
    baseline = snapshots.before_stop(root, state)
    state["phase"] = "stopping"
    protect.save(store, state)
    marker = root / service.JOURNAL
    if os.path.lexists(marker):
        try:
            rpc(store, state, "stop")
        except OSError:
            if not recover:
                raise ValueError("서비스 응답 없음 · service recover로 권한을 복구하세요.")
            authorize(root, store, state, "recover")
    for _ in range(200):
        if root.stat().st_uid == os.getuid() and not os.path.lexists(marker):
            clear(store, state)
            snapshots.after_stop(root, baseline)
            return
        time.sleep(.05)
    raise ValueError("해제 미완료 · service recover로 다시 확인하세요.")


def run(root, store, action):
    if sys.platform != "darwin":
        if action == "status":
            print("ContextDuet service OFF · macOS 전용")
            return
        raise ValueError("관리자 쓰기 서비스는 macOS에서만 지원합니다.")
    from autosave import locked
    if not store.exists():
        print("ContextDuet service OFF")
        return
    with locked(store):
        state = protect.load(store)
        if state and not state.get("service"):
            if action != "status":
                raise ValueError("기존 protect 모드가 켜져 있습니다. protect off로 먼저 해제하세요.")
            state = None
        if action == "start" and not state:
            state = start(root, store)
        if state and action in ("stop", "recover"):
            stop(root, store, state, action == "recover")
            state = None
        if state:
            protect.active(root, store)
            rpc(store, state, "status")
            print("ContextDuet service ON · uid", state["uid"])
        else:
            print("ContextDuet service OFF")
