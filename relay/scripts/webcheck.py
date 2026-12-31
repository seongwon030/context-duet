"""Inspect package presence without execution. Run checks only in the validation sandbox."""
import json
import os
import re
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace

import backups
import isolate
import portable_fs
from repo_state import git, matches_blob

CODE = ('.js', '.jsx', '.mjs', '.cjs', '.ts', '.tsx', '.mts', '.cts')
WEB = CODE + ('.json', '.css', '.scss', '.sass', '.less', '.svg', '.png', '.jpg',
              '.jpeg', '.webp', '.gif', '.avif', '.ico', '.woff', '.woff2')
LOCK = 'package-lock.json'
_SCRIPT = Path(__file__).with_suffix(".cjs")
# The npm CLI runs directly from the archive. Installed skills have a sibling bundle.
if not _SCRIPT.is_file():
    _SCRIPT = _SCRIPT.parents[1] / "bundle" / "scripts" / _SCRIPT.name


def _missing_direct(manifest, modules):
    if manifest.is_symlink() or not manifest.is_file() or manifest.stat().st_size > 1024*1024:
        return False
    try:
        data = json.loads(manifest.read_bytes())
    except (ValueError, RecursionError):
        return False  # Invalid manifests go through ordinary validation.
    if not isinstance(data, dict):
        return False
    optional = data.get('optionalDependencies', {})
    for section in ('dependencies', 'devDependencies'):
        packages = data.get(section)
        if not isinstance(packages, dict):
            continue
        for name in packages:
            if isinstance(optional, dict) and name in optional:
                continue
            if re.fullmatch(r'(?:@[\w.-]+/)?[\w-][\w.-]*', name) and len(name) <= 214:
                if not (modules/name/'package.json').is_file():
                    return True
    return False


def dependency_notice(root, edits=None):
    """Read-only check. Final validation always runs against the actual candidate."""
    if edits is not None and not any(name.endswith(WEB) for name in edits):
        return ''
    modules = root/'node_modules'
    if os.path.lexists(modules) and (portable_fs.is_link(modules.lstat()) or not modules.is_dir()):
        return '웹 검사 대기 · 원본의 node_modules는 연결이 아닌 실제 폴더여야 합니다.'
    missing = ''
    config = root/'tsconfig.json'
    if (config.is_file() and not config.is_symlink() and
            not (modules/'typescript/lib/typescript.js').is_file()):
        missing = 'typescript'
    elif (edits is None or any(name.endswith(CODE) for name in edits)) and _missing_direct(
            root/'package.json', modules):
        missing = 'node_modules'
    if not missing:
        return ''
    command = next((cmd for lock, cmd in (
        ('pnpm-lock.yaml','pnpm install'), ('yarn.lock','yarn install'),
        ('bun.lock','bun install'), ('bun.lockb','bun install'),
        (LOCK,'npm ci' if not modules.exists() else 'npm install')) if (root/lock).is_file()), 'npm install')
    return (f'웹 검사 대기 · {missing} 누락. 원본에서 프로젝트 의존성을 준비하세요 '
            f'({command}, 개발 의존성 포함). 준비되면 자동으로 다시 확인합니다.')


def _tool(root, name):
    if sys.platform != "darwin":
        return name
    tool = shutil.which(name)
    if not tool or not os.path.isabs(tool) or Path(tool).resolve().is_relative_to(root):
        raise ValueError(f'프로젝트 외부에 설치된 {name} 실행 파일이 필요합니다.')
    return tool


def _packages(root, copy, files):
    # Leave package cache directories writable only in the disposable project.
    # sandbox-exec denies all writes through these links to the real installation.
    mounts = []
    parents = {Path()} | {Path(n).parent for n in files if Path(n).name == 'package.json'}
    for parent in parents:
        source = root/parent/'node_modules'
        if not os.path.lexists(source):
            continue
        if source.resolve() != source or portable_fs.is_link(source.lstat()) or not source.is_dir():
            raise ValueError('node_modules 연결 경로를 확인하세요.')
        dest = copy/parent/'node_modules'
        if dest.exists():
            raise ValueError('node_modules를 Git 추적 및 검사 대상에서 제외하세요.')
        dest.mkdir()
        if sys.platform != "darwin":
            mounts.append((source, dest.relative_to(copy.parent)))
            continue
        for package in source.iterdir():
            if package.name.startswith('.') and package.name not in ('.bin', '.pnpm'):
                continue
            if package.is_dir() and package.resolve().is_relative_to(source):
                (dest/package.name).symlink_to(package, target_is_directory=True)
    return mounts


def _dependencies(data):
    if data is None:
        return set()
    manifest = json.loads(data)
    keys = ('dependencies', 'devDependencies', 'peerDependencies', 'optionalDependencies')
    if not isinstance(manifest, dict) or any(not isinstance(manifest.get(k, {}), dict) for k in keys):
        raise ValueError('package.json 의존성 형식을 확인하세요.')
    return {key for group in keys for key in manifest.get(group, {})}


def verify(root, copy, files, changes, *, registered=False):
    relevant = any(n.lower().endswith(WEB) for n in changes)
    if not relevant and not registered:
        return
    mounts = _packages(root, copy, files)
    if not relevant or not any(n.endswith(CODE) for n in files):
        return mounts
    base = copy.parent
    inputs = base/'inputs.json'
    removed = {name: sorted(_dependencies(old) - _dependencies(new))
               for name, (old, new, _) in changes.items() if Path(name).name == 'package.json'}
    inputs.write_text(json.dumps([list(files), list(changes), removed]))
    # The Linux runtime consumes a self-contained bundle, including on Windows.
    bundle = Path(__file__).resolve().parents[1]/"bundle"/"scripts"/"webcheck.cjs"
    script = bundle if sys.platform != "darwin" and bundle.is_file() else _SCRIPT
    args = SimpleNamespace(runtime='webcheck', packages=mounts, arguments=[str(script),
                           str(inputs)], errors={
        2: '웹 구문 검사 실패',
        3: '웹 의존성 충돌 · 가져온 경로 또는 내보낸 항목을 확인하세요.',
        4: '프로젝트에 typescript가 필요합니다. node_modules를 준비하세요.',
        5: 'TypeScript 타입 검사 실패 · 프로젝트의 tsc 진단을 확인하세요.',
        6: '웹 의존성 누락 · 프로젝트의 node_modules를 준비하세요.',
        7: '웹 프로젝트 설정 파일을 확인하세요.',
        1: '웹 검사 도구 실행 실패 · 설치 상태를 확인하세요.',
    })
    try:
        isolate.launch(root, base, copy, _tool(root, 'node'), args, quiet=True)
    except subprocess.TimeoutExpired as exc:
        raise ValueError('웹 검사 제한 시간(60초)을 넘었습니다.') from exc
    return mounts


def prepare_lock(root, changes, expected=None):
    """Derive npm's lock from the merged manifest and the Git or previously published baseline."""
    if 'package.json' not in changes:
        return
    old, new, _ = changes['package.json']
    if new is None or old == new:
        return
    manifest = json.loads(new)
    if not isinstance(manifest, dict):
        raise ValueError('package.json 형식을 확인하세요.')
    if not (os.path.lexists(root/LOCK) or LOCK in changes or
            str(manifest.get('packageManager', '')).startswith('npm@') or
            git(root, 'ls-files', '--', LOCK)):
        return
    previous, mode = backups.read_file(root, LOCK)
    if expected is not None:
        import transaction
        dirty = (expected != [transaction.version(previous), mode] or
                 git(root, 'diff', '--cached', '--name-only', '--', LOCK))
    else:
        dirty = git(root, 'status', '--porcelain', '--', LOCK)
        if not dirty and previous is not None:
            oid = git(root, 'rev-parse', '--verify', 'HEAD:' + LOCK).strip()
            dirty = not matches_blob(root, LOCK, previous, oid)
    if dirty or not backups.eligible(root, LOCK):
        raise ValueError('원본 package-lock.json 변경 또는 제외 상태를 확인하세요.')
    if LOCK in changes and changes[LOCK][0] != previous:
        raise ValueError('검사 중 package-lock.json이 변경됐습니다.')
    with tempfile.TemporaryDirectory(prefix='duet-npm-') as folder:
        base = Path(folder).resolve()
        if base.is_relative_to(root):
            raise ValueError('프로젝트 밖에 검사 폴더가 필요합니다.')
        copy = base/'project'
        copy.mkdir()
        # npm workspace and local file dependencies need their package manifests.
        names = {os.fsdecode(p) for p in git(root, 'ls-files', '-z', '--', '*/package.json').split(b'\0') if p}
        for name in names | set(changes):
            if Path(name).name != 'package.json' or not backups.eligible(root, name):
                continue
            data = changes[name][1] if name in changes else backups.read_file(root, name)[0]
            if data is not None:
                (copy/name).parent.mkdir(parents=True, exist_ok=True)
                (copy/name).write_bytes(data)
        if previous is not None:
            (copy/LOCK).write_bytes(previous)
        npm = _tool(root, 'npm')
        flags = ['--offline','--ignore-scripts','--no-audit','--no-fund','--logs-max=0',
                 '--cache', str(Path.home()/'.npm') if sys.platform == 'darwin' else '/work/.npm']
        for command in (['install', '--package-lock-only'], ['ci', '--dry-run']):
            argv = shlex.join([npm, *command, *flags])
            args = SimpleNamespace(runtime='/bin/sh', arguments=['-c', argv])
            try:
                isolate.launch(root, base, copy, '/bin/sh', args, quiet=True)
            except (ValueError, subprocess.SubprocessError) as exc:
                raise ValueError(f'npm package-lock.json 생성·검사 실패 · 오프라인 캐시와 의존성을 확인하세요. {exc}') from exc
        generated, _ = backups.read_file(copy, LOCK)
        if generated is None or not isinstance(json.loads(generated).get('packages'), dict):
            raise ValueError('생성한 package-lock.json 형식을 확인하세요.')
    if previous != generated:
        changes[LOCK] = previous, generated, mode
    else:
        changes.pop(LOCK, None)
