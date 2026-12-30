"""Private, bounded text versions. Caller holds the ContextDuet worktree lock."""
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import time

import live
import portable_fs
import relay

MAX_BYTES = 1024 * 1024
MAX_TOTAL = 64 * MAX_BYTES
MAX_COUNT = 512
PER_FILE = 5
VERSION = re.compile(r"([a-f0-9]{64})\.([a-f0-9]{64})\.bak")
PRIVATE = re.compile(r"(?i)(?:^\.env|^\.netrc|^\.npmrc|^\.pypirc|^\.ssh|^\.aws|^\.gnupg|^id_(rsa|ed25519|ecdsa)|"
                     r"(?!(?:PasswordInput|PasswordField)\.[jt]sx?$)passw(or)?d|secret|credential|token(?!s\.(?:css|scss|[jt]sx?)$)|api[_-]?key|\.key$|\.pem$|\.p12$|\.pfx$|\.jks$)")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def scope(root):
    branch = live.branch_id(root)
    if not branch:
        raise ValueError("브랜치를 확인할 수 없습니다.")
    return branch + live.worktree_id(root)


def key(identity, name):
    # Match conflicts.identify for drive-native separators and case aliases.
    return digest(identity.encode() + os.fsencode(os.path.normcase(name)))


def eligible(root, name):
    path = Path(name)
    if not portable_fs.valid_relative(name):
        return False
    if any(p.lower() in (".git", ".relay-writer", ".relay", ".agents", ".codex", ".claude")
           or p.lower().startswith(".relay-stage-") or PRIVATE.search(p) for p in path.parts):
        return False
    # A nested checkout has its own ignore rules and publication scope.
    for parent in path.parents:
        if parent.parts and os.path.lexists(root / parent / ".git"):
            return False
    from repo_state import git_command
    p = subprocess.run([*git_command(root),
                        "check-ignore", "-q", "--no-index", "--", name],
                       cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1)
    return p.returncode == 1


ASSETS = {'.png':(b'\x89PNG\r\n\x1a\n',), '.jpg':(b'\xff\xd8\xff',), '.jpeg':(b'\xff\xd8\xff',),
          '.gif':(b'GIF87a',b'GIF89a'), '.webp':(b'RIFF',), '.woff':(b'wOFF',), '.woff2':(b'wOF2',)}


def asset(name):
    return Path(name).suffix.lower() in ASSETS


def read_file(root, name, *, assets=False):
    """Reject links, special files and changed descriptors, including parent links."""
    with portable_fs.leaf_path(root, name) as (leaf, fd):
        try:
            info = os.stat(leaf, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            return None, 0o600
        if (not stat.S_ISREG(info.st_mode) or portable_fs.is_link(info)
                or info.st_nlink != 1 or info.st_size > MAX_BYTES):
            raise ValueError("백업 대상이 아닌 파일입니다.")
        with os.fdopen(portable_fs.open_read(leaf, dir_fd=fd), "rb") as f:
            if not os.path.samestat(info, os.fstat(f.fileno())):
                raise ValueError("파일이 바뀌었습니다.")
            if not portable_fs.owned_file(f.fileno(), info):
                import writer
                if os.name == "nt" or info.st_uid != root.stat().st_uid or not writer.trusted(root):
                    raise ValueError("파일 소유자가 변경되었습니다.")
            data = f.read(MAX_BYTES+1)
        if assets and asset(name):
            ext = Path(name).suffix.lower()
            if (len(data)>MAX_BYTES or not data.startswith(ASSETS[ext])
                    or (ext=='.webp' and data[8:12]!=b'WEBP')):
                raise ValueError("지원하지 않는 바이너리 형식입니다.")
            return data, portable_fs.mode(info)
        text = data.decode("utf-8")
        if len(data) > MAX_BYTES or b"\0" in data or relay.sensitive(text):
            raise ValueError("민감하거나 지원하지 않는 파일입니다.")
        return data, portable_fs.mode(info)


def versions(folder, prefix=""):
    if not relay.checked(folder, directory=True):
        return []
    rows = []
    for path in folder.iterdir():
        match = VERSION.fullmatch(path.name)
        if match and path.name.startswith(prefix) and relay.checked(path):
            info = path.stat()
            rows.append((info.st_mtime_ns, match[1], match[2], info.st_size, path))
    return sorted(rows, reverse=True)


def save(folder, prefix, data):
    if len(data) > MAX_BYTES or b"\0" in data or relay.sensitive(data.decode("utf-8")):
        raise ValueError("민감하거나 지원하지 않는 파일입니다.")
    relay.checked(folder, directory=True, create=True)
    version = digest(data)
    dest = folder / f"{prefix}.{version}.bak"
    if relay.checked(dest):
        if dest.read_bytes() != data:
            raise ValueError("백업 무결성 검사 실패")
        os.utime(dest, follow_symlinks=False)
        return
    atomic(dest, data, 0o600)
    total = count = same = 0
    for _, tag, _, size, path in versions(folder):
        if tag == prefix:
            same += 1
            if same > PER_FILE:
                path.unlink()
                continue
        if count >= MAX_COUNT or total + size > MAX_TOTAL:
            path.unlink()
            continue
        count += 1
        total += size


def create(tmp, path):
    # A crash between link and unlink would make recovery reject a hard link.
    import sys
    if os.name == "nt":
        os.rename(tmp, path)  # Windows rename fails if the destination exists.
    elif sys.platform == "darwin":
        import ctypes
        if ctypes.CDLL(None, use_errno=True).renamex_np(os.fsencode(tmp), os.fsencode(path), 4):
            code = ctypes.get_errno()  # RENAME_EXCL
            raise OSError(code, os.strerror(code))
    else:
        os.link(tmp, path)


def atomic(path, data, mode, validate=None, create_only=False, *, times_ns=None):
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
            tmp = Path(f.name)
            f.write(data)
            portable_fs.set_mode(f.fileno(), mode)
            f.flush()
            os.fsync(f.fileno())
        if times_ns is not None:
            os.utime(tmp, ns=times_ns)
        if validate:
            validate()
        if create_only:
            create(tmp, path)
        else:
            os.replace(tmp, path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def capture(links, snapshots):
    """Exclude private, ignored and unsupported files; never back up tool input."""
    if not snapshots:
        return
    identity = scope(links.root)
    for name, expected in snapshots.items():
        if expected == "missing" or not eligible(links.root, name):
            continue
        try:
            data, _ = read_file(links.root, name)
        except (ValueError, OSError):
            continue
        if data is None or digest(data) != expected:
            raise ValueError("백업 중 파일 변경")
        save(links.store / ".backups", key(identity, name), data)


def busy(root, store, name):
    state = relay.history(root, store) / ".live"
    if not relay.checked(state):
        return False
    data = json.loads(state.read_bytes())
    if data.pop("checksum", None) != relay.checksum(data, ""):
        raise ValueError("Live 상태를 확인할 수 없습니다.")
    rooms = [*data["rooms"].values(), *data.get("project", {}).get("branches", {}).values()]
    suffix = ":" + key("", name)
    return any(record.get("pending", {}).get("until", 0) > time.time()
               for room in rooms for k, record in room.get("guard_files", {}).items()
               if k.endswith(suffix))


def run(root, store, args):
    from autosave import locked
    if not relay.checked(store, directory=True):
        raise ValueError("이 프로젝트에 백업이 없습니다.")
    if ".." in Path(args.path).parts:
        raise ValueError("상위 경로 없이 작업 폴더 안의 파일을 지정하세요.")
    name = Path(os.path.abspath(args.path)).relative_to(root).as_posix()
    if not eligible(root, name):
        raise ValueError("백업 대상 경로가 아닙니다.")
    folder = store / ".backups"
    with locked(store):
        identity = scope(root)
        prefix = key(identity, name)
        before, mode = read_file(root, name)
        current = "missing" if before is None else digest(before)
        rows = versions(folder, prefix)
        if args.cmd == "backup":
            print("current", current)
            for when, _, version, size, _ in rows:
                print("backup", version, datetime.fromtimestamp(when/1e9).astimezone().isoformat(), size)
            if not rows:
                print("저장된 버전이 없습니다.")
            return
        import transaction
        transaction.ready(store)
        if args.expect != current or busy(root, store, name):
            raise ValueError("파일이 바뀌었거나 편집 중입니다. backup으로 다시 확인하세요.")
        match = next((row for row in rows if row[2] == args.version), None)
        if not match or match[3] > MAX_BYTES:
            raise ValueError("해당 백업이 없습니다.")
        data = match[-1].read_bytes()
        if digest(data) != args.version or relay.sensitive(data.decode('utf-8')):
            raise ValueError("백업 무결성 검사 실패")
        if current == args.version:
            print("이미 같은 내용입니다.")
            return
        if before is not None:
            # Keep both the requested revision and the version we are replacing.
            save(folder, prefix, data)
            save(folder, prefix, before)

        def validate():
            if scope(root) != identity or read_file(root, name) != (before, mode):
                raise ValueError("복구 중 파일이 변경되었습니다.")

        import protect
        if relay.checked(store / protect.MARK):
            import conflicts
            import guard
            # Invalidate observations before publishing. If the disk write
            # fails, a fresh read is safer than leaving a stale permission.
            room = protect.Links(root, store, "restore", "restore").active()
            room.setdefault("guard_files", {})
            for k in guard._keys(identity, conflicts.identify(root, root, name)):
                guard._put(room, k, {"writer":"restore"})
            protect.save(store, room, protect.ROOM)
        import safety
        changes = {name:(before, data, mode)}
        validate()
        transaction.commit(root, store, changes, scope=identity, validate=safety.validate(root,store,changes))
        print("복구 완료", args.version)
