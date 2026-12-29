"""Explicit macOS write-isolated preview. Never invoked by an automatic hook."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import stat
import subprocess
import sys
import tempfile

import backups
from repo_state import git

SANDBOX = "/usr/bin/sandbox-exec"
PROFILE = """(version 1)
(allow default)
(deny network*)
(deny file-write*)
(allow file-write* (subpath (param "WORK")))
"""
MAX_BYTES = 128 * 1024 * 1024


def files(root, names, dest=None):
    result = {}
    remaining = MAX_BYTES
    for name in names:
        if not name or ".git" in name.parts or name.is_absolute() or ".." in name.parts:
            continue
        if dest and any(backups.PRIVATE.search(part) for part in name.parts):
            continue
        src = root / name
        if src.resolve() != src:
            continue
        try:
            info = src.lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            continue
        if len(result) >= 10000 or info.st_size > remaining:
            raise ValueError("격리 사본 한도 초과 (10,000개 파일, 128 MiB)")
        with os.fdopen(os.open(src, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
            if not os.path.samestat(info, os.fstat(f.fileno())):
                raise ValueError("사본 준비 중 원본 파일이 바뀌었습니다.")
            data = f.read(info.st_size + 1)
        if len(data) != info.st_size:
            raise ValueError("사본 준비 중 파일 크기가 바뀌었습니다.")
        remaining -= len(data)
        if dest:
            target = dest / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as out:
                out.write(data)
        result[str(name)] = hashlib.sha256(data).digest()
    return result


def run(root, args):
    if sys.platform != "darwin" or not os.access(SANDBOX, os.X_OK):
        raise ValueError("macOS sandbox-exec이 필요합니다. 실행하지 않았습니다.")
    executable = shutil.which(args.runtime)
    if not executable or Path(executable).resolve().is_relative_to(root):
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
        env = dict(HOME=str(base), TMPDIR=str(base), PATH="/usr/bin:/bin", LANG="en_US.UTF-8",
                   PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1")
        cmd = [SANDBOX, "-D", "WORK="+str(base), "-p", PROFILE,
               str(Path(executable).absolute()), *args.arguments]
        with subprocess.Popen(cmd, cwd=copy / relative, env=env, start_new_session=True,
                              stdin=subprocess.DEVNULL) as child:
            try:
                rc = child.wait(timeout=60)
            finally:
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        if rc:
            raise ValueError(f"격리 실행 실패 ({rc}). 원본에서 재시도하지 않았습니다.")
        after = files(copy, (p.relative_to(copy) for p in copy.rglob("*")))
        print("격리 실행 완료 · 원본에 반영하지 않음")
        for name in sorted(before.keys() | after.keys()):
            if before.get(name) != after.get(name):
                action = "추가" if name not in before else "삭제" if name not in after else "수정"
                print(action, json.dumps(name, ensure_ascii=False))
