"""Worktree-scoped undo log. All callers serialize publication with autosave.locked."""
import base64
import json
import os
from pathlib import Path
import tempfile

import backups
import protect
import relay

LOG = ".transaction"
CURSOR = ".transaction-step"


def version(data):
    return backups.digest(data) if data is not None else "missing"


def encode(data):
    return base64.b64encode(data).decode("ascii") if data is not None else None


def decode(text):
    return base64.b64decode(text, validate=True) if text is not None else None


def sync(folder):
    if os.name == "nt":
        # Each journal file is flushed before its atomic rename. No directory fsync on Windows.
        return
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def persist(folder, name, doc):
    relay.checked(folder/name)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as f:
            tmp = Path(f.name)
            f.write(json.dumps(dict(doc, checksum=relay.checksum(doc, ""))).encode())
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, folder/name)
        sync(folder)
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)


def ready(store):
    if relay.checked(store/LOG):
        raise ValueError("반영 중단 기록이 있습니다. transaction status 및 transaction recover를 확인하세요.")


def finish(store):
    (store/LOG).unlink()
    (store/CURSOR).unlink(missing_ok=True)
    sync(store)


def check(root, scope, name, data, mode=None):
    if backups.scope(root) != scope:
        raise ValueError("충돌 · 작업 폴더 또는 브랜치가 변경됐습니다.")
    current, access = backups.read_file(root, name, assets=True)
    if current != data or (data is not None and mode is not None and mode != access):
        raise ValueError("충돌 · 파일이 바뀌었습니다. 원본을 다시 확인하세요.")


def relock(root, store):
    state = protect.load(store)
    if not state or state.get("service") or not state.get("pending"):
        return
    name, new = state["pending"]
    locks = state["locks"]
    parent = str(Path(name).parent)
    path = protect.member(root, name)
    if os.path.lexists(path):
        identity = protect.identity(path.lstat())
        if identity not in (new, locks.get(name)):
            raise ValueError("반영 중 파일 식별자 변경")
        protect.flag(root, name, identity, True)
        locks[name] = identity
    elif new is None:
        locks.pop(name, None)
    elif name in locks:
        raise ValueError("복구 대상 원본 누락")
    protect.flag(root, parent, locks[parent], True)
    state.pop("pending")
    protect.save(store, state)


def recover(root, store):
    doc = protect.load(store, LOG)
    if not doc:
        return
    scope = doc["scope"]
    if scope != backups.scope(root):
        raise ValueError("원래 브랜치에서 다시 시도하세요.")
    relock(root, store)
    undo = []
    progress = protect.load(store, CURSOR)
    if not progress or progress["id"] != relay.checksum(doc, ""):
        raise ValueError("복구 진행 기록을 확인할 수 없습니다.")
    for name, entry in list(doc["entries"].items())[:progress["attempted"]]:
        before, mode, after = decode(entry[0]), entry[1], entry[2]
        current, _ = backups.read_file(root, name, assets=True)
        if current == before:
            continue
        # Original eligibility was checked before the transaction. The batch
        # itself might have changed .gitignore. Validate the exact postimage.
        if version(current) != after:
            raise ValueError("충돌 · 반영 이후 수정된 파일이 있어 복구를 보류합니다.")
        undo.append((name, before, current, mode))
    for name, before, current, mode in reversed(undo):
        protect.apply(root, store, name, before, mode,
                      lambda: check(root, scope, name, current), create_only=current is None)
        check(root, scope, name, before)
        sync((root/name).parent)
    finish(store)


def commit(root, store, changes, complete=None, scope=None, validate=None):
    if not changes:
        return
    ready(store)
    scope = scope or backups.scope(root)
    entries = {}
    for name, (old, new, mode) in changes.items():
        if not backups.eligible(root, name):
            raise ValueError("백업할 수 없는 파일입니다.")
        check(root, scope, name, old, mode)
        entries[name] = [encode(old), mode, version(new)]
    if validate:
        validate()
    doc = dict(scope=scope, entries=entries)
    tag = relay.checksum(doc, "")
    persist(store, CURSOR, dict(id=tag, attempted=0))
    persist(store, LOG, doc)
    try:
        for index, (name, (old, new, mode)) in enumerate(changes.items(), 1):
            persist(store, CURSOR, dict(id=tag, attempted=index))
            protect.apply(root, store, name, new, mode,
                          lambda: check(root, scope, name, old, mode), create_only=old is None)
            sync((root/name).parent)
        for name, (_, new, _) in changes.items():
            check(root, scope, name, new)
        if complete:
            complete()
    except Exception:
        try:
            recover(root, store)
        except Exception as exc:
            raise ValueError("일부 변경 복구 보류 · transaction recover로 확인하세요.") from exc
        raise
    finish(store)


def run(root, store, action):
    from autosave import locked
    with locked(store):
        doc = protect.load(store, LOG)
        if not doc:
            print("ContextDuet transaction clean")
        elif action == "status":
            print("pending", len(doc["entries"]))
        else:
            recover(root, store)
            print("트랜잭션 복구 완료")
