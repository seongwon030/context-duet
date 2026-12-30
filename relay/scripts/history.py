"""Explicit, worktree-local history maintenance. Never inherit pairing or consent."""
import json
import os
import tempfile
import unicodedata
from pathlib import Path

import autosave
import relay


def revisions(folder):
    if not relay.checked(folder, directory=True):
        raise ValueError("인계 기록이 없습니다.")
    files = sorted(folder.iterdir(), key=lambda p: (len(p.name), p.name))
    if not files or any(path != relay.revision_file(folder, index)
                        or not relay.checked(path) or path.stat().st_nlink != 1
                        for index, path in enumerate(files, 1)):
        raise ValueError("인계 폴더 구성을 확인하세요.")
    return files


def import_manual(store, records, name):
    source, dest = store / name, records / name
    if os.path.lexists(dest):
        raise ValueError("같은 이름의 기록이 이미 있습니다.")
    files = revisions(source)
    with tempfile.TemporaryDirectory(dir=records) as tmp:
        stage = Path(tmp) / name
        relay.checked(stage, directory=True, create=True)
        for index, path in enumerate(files, 1):
            # Validate the exact bytes that will be published.
            relay.publish(stage, index - 1, path.read_text(encoding="utf-8"))
            _, body = relay.read(stage, index)
            if relay.sensitive(body):
                raise ValueError("민감정보가 의심되는 이전 인계입니다. 직접 검토하세요.")
        stage.rename(dest)


def import_auto(store, records, key):
    source = store / ".drafts" / (key + ".json")
    if source not in autosave.valid_files(source.parent):
        raise ValueError("유효한 이전 자동 기록이 없습니다.")
    data = autosave.read(source)
    for turn in data["turns"]:
        for field in list(turn):
            if field not in ("request", "reply", "status", "id"):
                del turn[field]
        for field in ("request", "reply"):
            if field in turn:
                turn[field] = autosave.excerpt(turn[field], 1000 if field == "reply" else 600)
    data["checksum"] = relay.checksum(data, "")
    folder = records / ".drafts"
    relay.checked(folder, directory=True, create=True)
    dest = folder / source.name
    if os.path.lexists(dest):
        raise ValueError("같은 ID의 자동 기록이 이미 있습니다.")
    with tempfile.NamedTemporaryFile(dir=folder) as f:
        f.write(json.dumps(data).encode())
        f.flush()
        os.utime(f.name, ns=(source.stat().st_atime_ns, source.stat().st_mtime_ns))
        os.link(f.name, dest)


def inventory(records, prune):
    if not records.exists():
        print("저장된 기록이 없습니다.")
        return
    for path in sorted(records.iterdir()):
        name = unicodedata.normalize("NFC", path.name)
        if relay.NAME.fullmatch(name) and relay.latest(path):
            print("manual", name, relay.latest(path))
    for path in autosave.valid_files(records / ".drafts", prune=prune):
        print("auto", path.stem)


def manage(root, store, args):
    if not store.exists():
        if args.action == "status":
            return inventory(store, False)
        raise ValueError("저장된 기록이 없습니다.")
    with autosave.locked(store):
        if args.action == "legacy":
            return inventory(store, False)
        importing = args.action.startswith("import")
        records = relay.history(root, store, create=importing)
        if args.action == "status":
            return inventory(records, True)
        name = unicodedata.normalize("NFC", args.target)
        if not (autosave.KEY if args.action.endswith("-auto") else relay.NAME).fullmatch(name):
            raise ValueError("기록 이름 또는 ID를 확인하세요.")
        if importing and not relay.checked(records / ".auto") and not autosave.enabled(records):
            autosave.set_mode(records, "off")
        if args.action == "import":
            import_manual(store, records, name)
        elif args.action == "import-auto":
            import_auto(store, records, name)
        elif args.action == "delete-auto":
            path = records / ".drafts" / (name + ".json")
            if not relay.checked(path.parent, directory=True) or not relay.checked(path):
                raise ValueError("자동 기록이 없습니다.")
            if autosave.guarded(store, records, name):
                raise ValueError("보호 중인 기록입니다. 먼저 연결과 보호 상태를 확인하세요.")
            path.unlink()
        elif args.action == "delete":
            folder = records / name
            files = revisions(folder)
            for path in reversed(files):
                path.unlink()
            folder.rmdir()
        print("기록 처리 완료 ·", args.action, name)
