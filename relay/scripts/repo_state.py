"""Read-only Git checks for ContextDuet. Retain metadata and hashes, never file bodies."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import unicodedata

import portable_fs


def git_command(root):
    cmd = [portable_fs.executable("git"), "--no-optional-locks", "-c", "core.fsmonitor=false"]
    if os.name != "nt" and Path(root).stat().st_uid != os.getuid():
        import writer
        if writer.trusted(Path(root)):
            cmd.extend(["-c", "safe.directory=" + str(root)])
    return cmd


def git(root, *args):
    return subprocess.check_output(
        [*git_command(root), *args],
        cwd=root, stderr=subprocess.DEVNULL, timeout=30)


def matches_blob(root, name, data, oid):
    """Compare without changing the working bytes used for undo or race checks."""
    algorithm = "sha1" if len(oid) == 40 else "sha256"

    def matches(content):
        blob = b"blob %d\0" % len(content) + content
        return hashlib.new(algorithm, blob).hexdigest().encode() == oid

    if matches(data):
        return True
    if b"\r\n" not in data or b"\0" in data or not matches(data.replace(b"\r\n", b"\n")):
        return False
    eol = git(root, "--literal-pathspecs", "ls-files", "--eol", "-z", "--", name)
    return eol.split(b"\t", 1)[0].split()[:2] == [b"i/lf", b"w/crlf"]


def fingerprint(root, name, budget=None):
    if not portable_fs.valid_relative(name):
        return None
    try:
        with portable_fs.leaf_path(root, name) as (filename, parent):
            return leaf(parent, filename, budget)
    except (FileNotFoundError, NotADirectoryError):
        return "missing"
    except ValueError:
        return None


def leaf(parent, name, budget):
    info = os.stat(name, dir_fd=parent, follow_symlinks=False)
    if budget is not None and info.st_size > budget:
        return None
    digest = hashlib.sha256()
    if stat.S_ISLNK(info.st_mode):
        digest.update(os.fsencode(os.readlink(name, dir_fd=parent)))
    elif stat.S_ISREG(info.st_mode) and not portable_fs.is_link(info) and info.st_size <= 64 * 1024 * 1024:
        fd = portable_fs.open_read(name, dir_fd=parent)
        with os.fdopen(fd, "rb") as f:
            if not os.path.samestat(info, os.fstat(fd)):
                return None
            for block in iter(lambda: f.read(131072), b""):
                digest.update(block)
    else:
        return None
    mode = info.st_mode
    if stat.S_ISREG(mode):
        mode = (mode & ~0o777) | portable_fs.mode(info)
    result = [mode, digest.hexdigest()]
    if budget is not None:
        result.append(info.st_size)
    return result


def snapshot(root: Path, *, bounded=False) -> dict:
    state = {"head": None, "branch": None, "files": {}, "unknown": []}
    try:
        # Git status can silently omit skip-worktree and assume-unchanged paths.
        for entry in git(root, "ls-files", "-v", "-z").split(b"\0"):
            if entry[:1].islower() or entry.startswith(b"S "):
                if bounded and len(state["unknown"]) >= 100:
                    state["unknown"].append("추적 제외 목록 일부 생략")
                    break
                state["unknown"].append(os.fsdecode(entry[2:]))
        status = git(root, "status", "--porcelain=v2", "-z", "--branch", "--no-renames",
                     "--untracked-files=all", "--ignore-submodules=none")
        remaining = 8 * 1024 * 1024
        for row in status.split(b"\0"):
            if not row or row.startswith(b"# "):
                if row.startswith(b"# branch.oid "):
                    state["head"] = os.fsdecode(row[13:])
                if row.startswith(b"# branch.head "):
                    state["branch"] = os.fsdecode(row[14:])
                continue
            # Ordinary and unmerged lines contain the index object IDs and modes.
            count = {b"1": 8, b"u": 10, b"?": 1}.get(row[:1])
            if not count:
                state["unknown"].append("Git 상태 형식")
                continue
            fields = row.split(b" ", count)
            name = os.fsdecode(fields[-1])
            if bounded and len(state["files"]) >= 100:
                state["unknown"].append("자동 기록 경로 한도 초과")
                state["partial"] = True
                break
            try:
                if bounded:
                    mark = fingerprint(root, name, remaining)
                    if isinstance(mark, list):
                        remaining -= mark.pop()
                else:
                    mark = fingerprint(root, name)
            except OSError:
                mark = None
            if mark is None:
                state["unknown"].append(name)
            state["files"][name] = [b" ".join(fields[:-1]).decode("ascii"), mark]
    except (OSError, subprocess.SubprocessError, UnicodeError):
        state["partial"] = True
        state["unknown"].append("Git 상태 조회 실패")
    if not state["head"] or not state["branch"]:
        state["unknown"].append("HEAD 또는 브랜치")
    if bounded and len(state["unknown"]) > 100:
        state["unknown"] = state["unknown"][:100] + ["일부 생략"]
    return state


def display(name):
    return json.dumps(unicodedata.normalize("NFC", name), ensure_ascii=False)


def compare(root: Path, before: dict) -> list[str]:
    now = snapshot(root)
    lines = []
    try:
        unknown = set(before["unknown"] + now["unknown"])
        old, new = before["files"], now["files"]
        paths = old.keys() | new.keys()
        if before.get("partial"):
            paths &= old.keys()
        if now.get("partial"):
            paths &= new.keys()
        changed = {k for k in paths if old.get(k) != new.get(k)}
        for key, title in [("branch", "브랜치"), ("head", "HEAD")]:
            if before[key] and now[key] and before[key] != now[key]:
                lines.append(f"{title} 변경 · {display(before[key] or '?')} → {display(now[key] or '?')}")
        if before["head"] != now["head"]:
            ids = (before["head"], now["head"])
            if all(re.fullmatch(r"(?:[a-f0-9]{40}|[a-f0-9]{64})", x or "") for x in ids):
                names = git(root, "diff", "--no-ext-diff", "--no-textconv", "--no-renames",
                            "--name-only", "-z", *ids, "--")
                changed.update(os.fsdecode(p) for p in names.split(b"\0") if p)
            else:
                unknown.add("커밋 간 파일 목록")
        if changed:
            lines.append(f"변경 경로 {len(changed)}개 · " + ", ".join(map(display, sorted(changed)[:40])))
        if unknown:
            lines.append("확인 불가 · " + ", ".join(map(display, sorted(unknown)[:10])))
    except (KeyError, AttributeError, TypeError, OSError, subprocess.SubprocessError):
        lines.append("확인 불가 · Git 기준 정보 또는 커밋 조회 실패")
    if lines:
        return lines + ["이전 검증은 저장 시점 기준입니다. 관련 파일을 다시 확인하세요."]
    return ["인계 후 Git 변경 없음"]
