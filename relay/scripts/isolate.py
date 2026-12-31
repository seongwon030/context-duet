"""Disposable sandbox shared by preview and guarded execution."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile

import backups
import portable_fs
import portable_isolation
from repo_state import git

SANDBOX = "/usr/bin/sandbox-exec"
PROFILE = """(version 1)
(allow default)
(deny network*)
(deny file-write*)
(allow file-write* (subpath (param "WORK")))
"""
MAX_BYTES = 128 * 1024 * 1024
DUET_FILES = 50000
DUET_BYTES = 512 * 1024 * 1024


class Baseline(dict):
    """Keep exact inputs in memory only until the isolated invocation finishes."""
    def __init__(self):
        super().__init__()
        self.source = {}


def checked_tree(root):
    """Reject incomplete scans. A skipped subtree would look like deletions."""
    pending = [root]
    while pending:
        folder = pending.pop()
        if portable_fs.is_link(folder.lstat()) or not stat.S_ISDIR(folder.lstat().st_mode):
            raise ValueError("격리 폴더 변경 거부")
        for p in folder.iterdir():
            if p.name.lower() == ".git":
                raise ValueError("Git 내부 경로는 반영할 수 없습니다.")
            info = p.lstat()
            if portable_fs.is_link(info):
                raise ValueError("연결된 폴더는 반영할 수 없습니다.")
            if stat.S_ISDIR(info.st_mode):
                pending.append(p)
            elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                yield p.relative_to(root)
            else:
                raise ValueError("링크와 특수 파일은 반영할 수 없습니다.")


def files(root, names, dest=None, strict=False, *, duet=False):
    result = Baseline()
    limit = DUET_FILES if duet else 10000
    capacity = DUET_BYTES if duet else MAX_BYTES
    remaining = capacity
    for name in names:
        if not portable_fs.valid_relative(name) or any(p.lower() == ".git" for p in name.parts):
            continue
        if dest and (str(name) == ".relay-writer" or any(backups.PRIVATE.search(part) for part in name.parts)):
            continue
        src = root / name
        if src.resolve() != src:
            if strict:
                raise ValueError("격리 경로 변경 거부")
            continue
        try:
            info = src.lstat()
        except FileNotFoundError:
            if strict:
                raise
            continue
        if portable_fs.is_link(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            if strict:
                raise ValueError("격리 파일 변경 거부")
            continue
        if len(result) >= limit or info.st_size > remaining:
            raise ValueError(f"격리 사본 한도 초과 ({limit:,}개 파일, {capacity >> 20} MiB)")
        with portable_fs.leaf_path(root, name) as (leaf, parent), \
                os.fdopen(portable_fs.open_read(leaf, dir_fd=parent), "rb") as f:
            if not os.path.samestat(info, os.fstat(f.fileno())):
                raise ValueError("사본 준비 중 원본 파일이 바뀌었습니다.")
            data = f.read(info.st_size + 1)
        if len(data) != info.st_size:
            raise ValueError("사본 준비 중 파일 크기가 바뀌었습니다.")
        remaining -= len(data)
        if dest:
            result.source[name.as_posix()] = data
            target = dest / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as out:
                out.write(data)
                if info.st_mode & stat.S_IXUSR:
                    portable_fs.set_mode(out.fileno(), 0o700)
        result[name.as_posix()] = hashlib.sha256(data).digest()
    return result


class CheckExit(ValueError):
    """The check ran and returned a non-zero exit code."""


def _mac(root, base, cwd, executable, args, quiet):
    env = dict(HOME=str(base), TMPDIR=str(base), PATH="/usr/bin:/bin", LANG="en_US.UTF-8",
               PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1")
    if args.runtime == "webcheck" and os.getenv("NODE_PATH"):
        # Source checkout only. The distributed JS helper bundles its parser.
        env["NODE_PATH"] = os.pathsep.join(
            p for p in os.environ["NODE_PATH"].split(os.pathsep)
            if os.path.isabs(p) and not Path(p).resolve().is_relative_to(root))
    if args.runtime == "/bin/sh":
        # No inherited startup scripts, package tokens or project PATH entries.
        dirs = []
        for name in ("python3", "node", "npm"):
            tool = shutil.which(name)
            if tool and os.path.isabs(tool) and not Path(tool).resolve().is_relative_to(root):
                parent = Path(tool).parent.resolve()
                if not parent.is_relative_to(root) and str(parent) not in dirs:
                    dirs.append(str(parent))
        env["PATH"] = os.pathsep.join([*dirs, env["PATH"]])
        env["npm_config_update_notifier"] = "false"
    cmd = [SANDBOX, "-D", "WORK="+str(base), "-p", PROFILE,
           str(Path(executable).absolute()), *args.arguments]
    output = getattr(args, "diagnostics", subprocess.DEVNULL) if quiet else None
    with subprocess.Popen(cmd, cwd=cwd, env=env, start_new_session=True, stdout=output, stderr=output,
                          stdin=subprocess.DEVNULL) as child:
        try:
            rc = child.wait(timeout=60)
        finally:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    return rc


def launch(root, base, cwd, executable, args, *, quiet=False):
    def run():
        if sys.platform == "darwin":
            return _mac(root, base, cwd, executable, args, quiet)
        return portable_isolation.run(root, base, cwd, args, quiet)

    if quiet and getattr(args, 'trial', False):
        # Inspect only the tail locally. Do not log or forward project output.
        with tempfile.TemporaryFile() as diagnostics:
            args.diagnostics = diagnostics
            rc = run()
            if rc == 1:
                diagnostics.seek(max(0, diagnostics.tell() - 32768))
                tail = diagnostics.read(32768)
                if not re.search(rb'(?m)^AssertionError(?: \[ERR_ASSERTION\])?(?::|\r?$)', tail):
                    raise ValueError("검사 실행 오류와 계산 불일치를 구분할 수 없습니다.")
    else:
        rc = run()
    if rc and quiet:
        reason = getattr(args, "errors", {}).get(rc, "프로젝트 테스트 실패")
        if args.runtime == "/bin/sh" and (rc < 0 or rc >= 126):
            raise ValueError(f"검사 명령을 실행하거나 완료하지 못했습니다 ({rc}). 반영 중단")
        failure = CheckExit(f"{reason} ({rc}). 반영 중단")
        failure.returncode = rc
        raise failure
    if rc:
        raise ValueError(f"격리 실행 실패 ({rc}). 원본에서 재시도하지 않았습니다.")


@contextmanager
def execute(root, args, entry=None, expected=None):
    kind, _ = portable_isolation.backend(root)
    executable = shutil.which(args.runtime) if kind == "sandbox-exec" else args.runtime
    if not executable or (kind == "sandbox-exec" and Path(executable).resolve().is_relative_to(root)):
        raise ValueError("작업 폴더 외부의 설치된 런타임을 확인하세요.")
    if not args.arguments:
        raise ValueError("실행할 스크립트 또는 인라인 코드를 지정하세요.")
    relative = Path.cwd().relative_to(root)
    names = git(root, "ls-files", "-co", "--exclude-standard", "-z").split(b"\0")
    with tempfile.TemporaryDirectory(prefix="relay-isolate-") as tmp:
        base = Path(tmp).resolve()
        if base.is_relative_to(root):
            raise ValueError("작업 폴더 밖에 임시 경로가 필요합니다.")
        copy = base / "project"
        (copy / relative).mkdir(parents=True)
        before = files(root, (Path(os.fsdecode(n)) for n in names if n), copy)
        if entry and (entry not in before or backups.digest((copy / entry).read_bytes().decode(
                "utf-8-sig").encode()) != expected):
            raise ValueError("실행할 스크립트가 바뀌었거나 사본에서 제외됐습니다.")
        launch(root, base, copy / relative, executable, args)
        outputs = checked_tree(copy) if expected else (p.relative_to(copy) for p in copy.rglob("*"))
        after = files(copy, outputs, strict=bool(expected))
        if (args.runtime == "/bin/sh" and before.keys() - after.keys()
                and any(p != copy for p in base.iterdir())):
            raise ValueError("사본 외부에 결과가 있어 원본 삭제를 보류합니다.")
        yield copy, before, after


def run(root, args):
    with execute(root, args) as (_, before, after):
        print("격리 실행 완료 · 원본에 반영하지 않음")
        for name in sorted(before.keys() | after.keys()):
            if before.get(name) != after.get(name):
                action = "추가" if name not in before else "삭제" if name not in after else "수정"
                print(action, json.dumps(name, ensure_ascii=False))
