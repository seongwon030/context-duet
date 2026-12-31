"""Local, offline verification. Never run a failed command on the host."""
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace

IMAGE = "node:20"
WORK = "/work"
ENV = ["HOME=/work", "TMPDIR=/tmp", "LANG=C.UTF-8", "PYTHONDONTWRITEBYTECODE=1",
       "PYTHONNOUSERSITE=1", "npm_config_update_notifier=false", "npm_config_offline=true",
       "PATH=/usr/local/bin:/usr/bin:/bin"]


def backend(root):
    if sys.platform == "darwin":
        if os.access("/usr/bin/sandbox-exec", os.X_OK):
            return "sandbox-exec", "/usr/bin/sandbox-exec"
        raise ValueError("macOS sandbox-exec이 필요합니다.")
    names = {"linux": ("bwrap", "docker"), "win32": ("docker.exe",)}
    for name in names.get(sys.platform, ()):
        tool = shutil.which(name)
        if tool and os.path.isabs(tool) and not Path(tool).resolve().is_relative_to(root):
            return ("Bubblewrap" if name == "bwrap" else "Docker"), tool
    raise ValueError("격리 실행 불가 · Linux Bubblewrap 또는 로컬 Docker Linux 컨테이너가 필요합니다.")


def _bind(source, target, readonly=True):
    if any(c in source + target for c in ',\r\n"'):
        raise ValueError("Docker 격리 경로에 쉼표, 따옴표 또는 줄바꿈을 사용할 수 없습니다.")
    return ["--mount", f"type=bind,source={source},target={target}" + (",readonly" if readonly else "")]


def _docker(tool, base, dest, mounts, config):
    # Ignore remote contexts, config-provided proxies, credentials and plugins.
    host = "npipe:////./pipe/docker_engine" if sys.platform == "win32" else "unix:///var/run/docker.sock"
    cli = [tool, "--host", host, "--config", config]
    name = "contextduet-" + secrets.token_hex(12)
    user = "1000:1000" if sys.platform == "win32" else f"{os.getuid()}:{os.getgid()}"
    cmd = [*cli, "run", "--name", name, "--rm", "--pull=never", "--network=none",
           "--cap-drop=ALL", "--security-opt=no-new-privileges", "--user", user,
           "--read-only", "--pids-limit=256", "--tmpfs", "/tmp:rw,nosuid,nodev,size=128m",
           "--workdir", dest, *_bind(str(base), WORK, False)]
    for src, target in mounts:
        cmd.extend(_bind(str(src), target))
    cmd += ["--entrypoint", "/usr/bin/env", IMAGE, "-i", *ENV]
    return cmd, [*cli, "rm", "--force", name]


def _bubblewrap(tool, root, base, dest, mounts):
    cmd = [tool, "--unshare-all", "--unshare-user", "--die-with-parent", "--new-session",
           "--cap-drop", "ALL", "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp"]
    for path in ("/usr", "/bin", "/lib", "/lib64", "/etc/ld.so.cache"):
        if Path(path).exists():
            if root.is_relative_to(Path(path).resolve()):
                raise ValueError("시스템 경로 안의 원본은 격리할 수 없습니다.")
            cmd += ["--ro-bind", path, path]
    cmd += ["--bind", str(base), WORK, "--chdir", dest]
    for src, target in mounts:
        cmd += ["--ro-bind", str(src), target]
    return [*cmd, "--", "/usr/bin/env", "-i", *ENV], None


def run(root, base, cwd, args, quiet, timeout=60):
    kind, tool = backend(root)
    if (base.is_relative_to(root) or root.is_relative_to(base) or
            cwd.resolve() != cwd or not cwd.is_relative_to(base)):
        raise ValueError("격리 작업 폴더 경로를 확인하세요.")
    dest = WORK + "/" + cwd.relative_to(base).as_posix()
    mounts = []
    for src, rel in getattr(args, "packages", ()):
        if src.resolve() != src or (base / rel).resolve() != base / rel:
            raise ValueError("node_modules 경로가 변경됐습니다.")
        mounts.append((src, WORK + "/" + rel.as_posix()))
    if args.runtime == "webcheck":
        script, inputs = map(Path, args.arguments)
        if script.resolve().is_relative_to(root) or not script.is_file():
            raise ValueError("프로젝트 외부의 ContextDuet 웹 검사 번들을 확인하세요.")
        mounts.append((script.resolve(), "/validator.cjs"))
        argv = ["node", "/validator.cjs", WORK + "/" + inputs.relative_to(base).as_posix()]
    elif getattr(args, "command", None):
        argv = args.command
    else:
        runtime = {"python": "python3", "nodejs": "node"}.get(args.runtime, args.runtime)
        argv = [runtime, *args.arguments]
    output = getattr(args, "diagnostics", subprocess.DEVNULL) if quiet else None
    host_env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "TEMP", "TMP") if k in os.environ}
    with tempfile.TemporaryDirectory(prefix="duet-engine-") as config:
        if kind == "Docker":
            cmd, cleanup = _docker(tool, base, dest, mounts, config)
        else:
            cmd, cleanup = _bubblewrap(tool, root, base, dest, mounts)
        with subprocess.Popen([*cmd, *argv], cwd=config, env=host_env, stdin=subprocess.DEVNULL,
                              stdout=output, stderr=output) as child:
            try:
                rc = child.wait(timeout=timeout)
            except BaseException:
                child.kill()
                if cleanup:
                    subprocess.run(cleanup, cwd=config, env=host_env, capture_output=True, timeout=5)
                raise
    if kind == "Docker" and rc == 125:
        raise ValueError(f"Docker 격리 실행 불가 · 로컬 Linux 엔진과 {IMAGE} 이미지, 공유 경로를 확인하세요.")
    if rc in (126, 127):
        raise ValueError("격리 환경에서 실행 파일을 찾거나 시작하지 못했습니다.")
    if kind == "Bubblewrap" and rc == 1 and not getattr(args, 'trial', False):
        raise ValueError("Bubblewrap 격리 또는 프로젝트 검사 실패 · 사용자 네임스페이스 권한과 검사를 확인하세요.")
    return rc


def probe(root):
    """Check runtime permission without exposing any project files."""
    try:
        root = Path(root).resolve()
        kind, tool = backend(root)
        if kind == "sandbox-exec":
            rc = subprocess.run([tool, "-p", "(version 1)(allow default)(deny network*)(deny file-write*)",
                                 "/usr/bin/true"], capture_output=True, timeout=4).returncode
        else:
            with tempfile.TemporaryDirectory(prefix="duet-probe-") as folder:
                base = Path(folder).resolve()
                copy = base / "project"
                copy.mkdir()
                args = SimpleNamespace(runtime="/bin/sh", arguments=["-c", "true"])
                rc = run(root, base, copy, args, True, timeout=6)
        return rc == 0, kind if not rc else kind + " 격리 시작 실패"
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return False, str(exc)
