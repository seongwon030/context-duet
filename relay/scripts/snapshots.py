"""Content-addressed, bounded restore points for the supported text tree."""
import json
import os
from pathlib import Path
import re
import stat
import subprocess

import backups
import protect
import isolate
import relay
from repo_state import git, git_command, fingerprint
import transaction as tx

ID = re.compile("[a-f0-9]{64}")
LIMIT = 8


def names(root, *, duet=False):
    # git ls-files applies these patterns only to untracked entries (-o).
    # Tracked files (-c) under the same paths must remain part of the guard.
    excludes = ("--exclude=/.omc/state/", "--exclude=/.omc/sessions/*.json",
                "--exclude=node_modules/") if duet else ()
    listing = git(root, "ls-files", "-co", "--exclude-standard", *excludes, "-z")
    paths = {os.fsdecode(s) for s in listing.split(b"\0") if s}
    paths.discard(".relay-writer")
    limit = isolate.DUET_FILES if duet else 20000
    if len(paths) > limit:
        raise ValueError(f"파일 목록 한도 초과 ({limit:,}개)")
    return paths


def boundary(root, *, duet=False):
    """Digest only. No raw bytes or secret filenames in transition records."""
    paths = sorted(names(root, duet=duet))
    rows = []
    capacity = isolate.DUET_BYTES if duet else isolate.MAX_BYTES
    remaining = capacity
    for name in paths:
        value = fingerprint(root, name, remaining)
        if value is None:
            raise ValueError(f"전환 중 파일 상태 확인 실패 (파일당 64 MiB, 합계 {capacity >> 20} MiB)")
        if value != "missing":
            remaining -= value[2]
            rows.append((name, value[1]))
    return backups.digest(json.dumps(rows).encode())


def eligible(name):
    return all(part.lower() not in (".git",".relay",".agents",".claude",".codex",".relay-writer")
               and not part.lower().startswith(".relay-stage-") and not backups.PRIVATE.search(part)
               for part in Path(name).parts)


def capture(root):
    paths = names(root)
    tracked = {os.fsdecode(p) for p in git(root,"ls-files","-z").split(b"\0") if p}
    ignored = subprocess.run([*git_command(root),"check-ignore","-z","--no-index","--stdin"],
                             cwd=root, input=b"".join(os.fsencode(n)+b"\0" for n in paths),
                             capture_output=True,timeout=15)
    if ignored.returncode not in (0,1):
        raise ValueError("Git 무시 목록 조회 실패")
    excluded = {os.fsdecode(p) for p in ignored.stdout.split(b"\0") if p}
    rows = {}
    total = skipped = 0
    for name in sorted(paths):
        if name in excluded or not eligible(name) or (name not in tracked and any(part.startswith(".") for part in Path(name).parts)):
            excluded.add(name)
            skipped += 1
            continue
        try:
            data, mode = backups.read_file(root, name)
        except ValueError:
            excluded.add(name)
            skipped += 1
            continue
        if data is None:
            continue
        total += len(data)
        if total > backups.MAX_TOTAL or len(rows) >= 10000:
            raise ValueError("스냅샷 한도 초과 (64 MiB, 10,000개 파일)")
        rows[name] = [tx.encode(data), mode]
    masked = sorted(backups.digest(os.fsencode(n)) for n in excluded)
    return dict(scope=backups.scope(root), rows=rows, excluded=masked), skipped


def index(folder):
    if not relay.checked(folder, directory=True):
        return []
    return sorted((p for p in folder.iterdir() if ID.fullmatch(p.name) and relay.checked(p)),
                  key=lambda p: p.stat().st_mtime_ns, reverse=True)


def save(folder, doc, keep=None):
    relay.checked(folder, directory=True, create=True)
    key = relay.checksum(doc, "")
    tx.persist(folder, key, doc)
    retained = {key, keep} - {None}
    for path in index(folder):
        if path.name in retained:
            continue
        if len(retained) < LIMIT:
            retained.add(path.name)
        else:
            path.unlink()
    return key


def restore(root, store, folder, args, current):
    import safety
    key = args.version
    if not ID.fullmatch(key) or not relay.checked(folder, directory=True):
        raise ValueError("스냅샷 ID를 확인하세요.")
    target = protect.load(folder, key)
    if (not target or relay.checksum(target, "") != key or target["scope"] != current["scope"]
            or relay.checksum(current, "") != args.expect):
        raise ValueError("스냅샷 또는 현재 프로젝트가 바뀌었습니다.")
    changes = {}
    before, after = current["rows"], target["rows"]
    excluded = set(target["excluded"]) | set(current["excluded"])
    for name in sorted(before.keys() | after.keys()):
        if backups.digest(os.fsencode(name)) in excluded:
            continue
        old, mode = before.get(name, [None, 0o600])
        new, access = after.get(name, [None, mode])
        if old == new:
            continue
        if (not eligible(name) or not backups.eligible(root,name) or backups.busy(root,store,name)
                or (root/name).parent.resolve() != (root/name).parent
                or not (root/name).parent.is_dir()):
            raise ValueError("지원하지 않는 경로 또는 편집 중인 파일입니다.")
        restored = tx.decode(new)
        if restored is not None and relay.sensitive(restored.decode("utf-8")):
            raise ValueError("민감정보가 포함된 스냅샷은 복구할 수 없습니다.")
        changes[name] = tx.decode(old), restored, mode if old is not None else access
    if not changes:
        print("이미 같은 내용입니다.")
        return
    save(folder, current, key)
    verify = safety.validate(root, store, changes)
    def validate():
        if capture(root)[0] != current:
            raise ValueError("복구 중 프로젝트 변경")
        verify()
    def complete():
        if relay.checked(store/protect.MARK):
            room = protect.load(store, protect.ROOM)
            room.update(guard_files={}, jobs={}, guard_overflow=True)
            protect.save(store, room, protect.ROOM)
    tx.commit(root, store, changes, complete, current["scope"], validate)
    print("스냅샷 복구 완료", len(changes))


def run(root, store, args):
    from autosave import locked
    folder = store/".snapshots"
    with locked(store):
        if args.action == "list":
            for path in index(folder):
                doc = protect.load(folder, path.name)
                if doc["scope"] == backups.scope(root):
                    print("snapshot", path.name, len(doc["rows"]))
            return
        tx.ready(store)
        doc, skipped = capture(root)
        if args.action == "restore":
            return restore(root, store, folder, args, doc)
        key = save(folder, doc) if args.action == "save" else relay.checksum(doc, "")
        print("snapshot" if args.action == "save" else "current", key,
              "files", len(doc["rows"]), "excluded", skipped)


def before_stop(root, state):
    if state["phase"] != "active":
        return None
    try:
        return backups.scope(root), boundary(root)
    except (OSError, ValueError, subprocess.SubprocessError):
        # An unavailable inventory must not strand a locked worktree.
        return False


def after_stop(root, before):
    if before is not None and (not before or before != (backups.scope(root), boundary(root))):
        raise ValueError("보호 해제 완료 · 전환 중 변경 또는 확인 실패. diff와 백업을 확인하세요.")
