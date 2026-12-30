"""Three-way reconciliation, peer diff checks and isolated candidate validation."""
import ast
from collections import Counter
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import tempfile
from types import SimpleNamespace

import backups
import conflicts
import isolate
import protect
import relay
import privacy
import snapshots
import transaction as tx

CONFIG = ".verify"


def merge(base, current, incoming):
    if base == current:
        return incoming
    if None in (base, current, incoming):
        raise ValueError("충돌 · 삭제 또는 생성이 겹쳤습니다.")
    with tempfile.TemporaryDirectory(prefix="relay-merge-") as d:
        for name, data in zip(("current","base","incoming"), (current,base,incoming)):
            (Path(d)/name).write_bytes(data)
        p = subprocess.run(["git","merge-file","-p","current","base","incoming"], cwd=d,
                           capture_output=True, timeout=10)
        if p.returncode or len(p.stdout) > backups.MAX_BYTES:
            raise ValueError("충돌 · 같은 구간이 변경되어 3-way 병합을 중단했습니다.")
        return p.stdout


def remember(record, key, old, new):
    """Carry forward the provenance of surviving added lines, without storing text."""
    previous = Counter((old or b"").splitlines())
    current = Counter((new or b"").splitlines())
    owners = record.setdefault("added", {})
    for line in previous - current:
        if not current[line]:
            owners.pop(backups.digest(line), None)
    for line in current - previous:
        if len(owners) >= 128:
            record["large_diff"] = True
            break
        owners.setdefault(backups.digest(line), key)
    record["previous"] = tx.version(old)


def peer_diff(links, scope, record, name, old, new):
    if old is None or links.agent == "terminal":
        return
    lost = Counter(old.splitlines()) - Counter((new or b"").splitlines())
    owners = record.get("added", {})
    foreign = any(owners.get(backups.digest(line)) not in (None, links.key) for line in lost)
    previous = record.get("previous")
    if (foreign or (lost and record.get("large_diff")) or
            (record.get("writer") not in (None,links.key) and
             (new is None or (new != old and tx.version(new) == previous)))):
        raise ValueError("충돌 · 상대 변경이 사라집니다. diff 확인 후 필요한 경우 터미널 --expect로 승인하세요.")


def module(name, data):
    exports, imports = set(), []
    if name.endswith(".py"):
        tree = ast.parse(data)
        compile(tree, name, "exec")
        for node in tree.body:
            if isinstance(node,(ast.Import, ast.ImportFrom)):
                exports.update(a.asname or a.name.split(".")[0] for a in node.names)
            if isinstance(node,(ast.ClassDef,ast.FunctionDef,ast.AsyncFunctionDef)):
                exports.add(node.name)
            if isinstance(node, (ast.Assign,ast.AnnAssign)):
                targets = node.targets if isinstance(node,ast.Assign) else [node.target]
                exports.update(n.id for n in targets if isinstance(n,ast.Name))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                base = Path(name).parent if node.level else Path()
                for _ in range(max(0,node.level-1)):
                    base = base.parent
                stem = base/node.module.replace(".", "/")
                imports.append(([str(stem)+".py",str(stem/"__init__.py")],
                                {a.name for a in node.names if a.name!="*"}))
            elif isinstance(node, ast.Import):
                for a in node.names:
                    stem = a.name.replace(".","/")
                    imports.append(([stem+".py",stem+"/__init__.py"],set()))
    elif Path(name).suffix in JS:
        text = data.decode("utf8")
        exports.update(re.findall(r"\bexport\s+(?:async\s+)?(?:function|class|const|let|var)\s+(\w+)",text))
        for match in re.finditer(r"""(?:\bimport\s*(?:\{([^}]*)\}\s*from\s*|[\w$]+\s+from\s*)?|\brequire\s*\(\s*)['"](\.[^'"\n]*)['"]""", text):
            spec = os.path.normpath(os.path.join(os.path.dirname(name),match[2]))
            fields = {x.strip().split()[0] for x in (match[1] or "").split(",") if x.strip()}
            imports.append(([spec]+[spec+ext for ext in JS]+[spec+"/index"+ext for ext in JS],fields))
    return exports, imports


JS = (".js",".jsx",".mjs",".cjs",".ts",".tsx")


def dependencies(before, candidate, changed):
    def scan(files, final):
        result = {}
        for name, data in files.items():
            if not name.endswith((".py",*JS)):
                continue
            try:
                result[name] = module(name, data)
            except (SyntaxError, UnicodeError, ValueError, RecursionError):
                if final and name in changed:
                    raise ValueError("구문 검사 실패 · "+conflicts.display(name))
        return result
    old, new = scan(before, False), scan(candidate, True)
    for name, (_, imports) in new.items():
        for paths, fields in imports:
            prior = next((p for p in paths if p in old), None)
            provider = next((p for p in paths if p in new), None)
            removed = prior and (not provider or (old[prior][0] & fields) - new[provider][0])
            added = name in changed and (paths, fields) not in old.get(name, (None, []))[1]
            unresolved = added and provider and provider.endswith(".py") and fields - new[provider][0]
            if removed or unresolved or (added and not provider and Path(name).suffix in JS):
                raise ValueError("의존성 충돌 · "+conflicts.display(name)+" → "+
                                 conflicts.display(provider or prior or paths[0]))


def validate(root, store, changes, *, duet=False, required_config=None):
    stamp = snapshots.boundary(root, duet=duet)
    with tempfile.TemporaryDirectory(prefix="relay-check-") as folder:
        base = Path(folder).resolve()
        if base.is_relative_to(root):
            raise ValueError("프로젝트 밖에 검사 폴더가 필요합니다.")
        copy = base/"project"
        copy.mkdir()
        state = isolate.files(root, (Path(n) for n in snapshots.names(root, duet=duet)), copy)
        candidate = state.source.copy()
        for name, (old, new, _) in changes.items():
            if candidate.get(name) != old:
                raise ValueError("충돌 · 검증 대상이 바뀌었습니다.")
            path = copy/name
            if new is None:
                del candidate[name]
                path.unlink()
            else:
                candidate[name] = new
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(new)
        dependencies(state.source, candidate, changes)
        for name in changes:
            if name in candidate and name.endswith((".js",".cjs",".mjs")):
                node = shutil.which("node")
                if node and not Path(node).resolve().is_relative_to(root):
                    args = SimpleNamespace(runtime="node", arguments=["--check", str(copy/name)])
                    isolate.launch(root, base, copy, node, args, quiet=True)
        config = protect.load(store, CONFIG)
        registered = config and config["scope"] == backups.scope(root)
        if required_config is not None and (not registered or config != required_config):
            raise ValueError("검사 중 프로젝트 테스트 설정 또는 브랜치가 바뀌었습니다.")
        if registered:
            privacy.check_command(config["argv"])
            args = SimpleNamespace(runtime="/bin/sh",arguments=["-c",shlex.join(config["argv"])])
            isolate.launch(root, base, copy, "/bin/sh", args, quiet=True)
            print("ContextDuet · 프로젝트 테스트 통과",flush=True)
    def verify():
        if snapshots.boundary(root, duet=duet) != stamp or protect.load(store, CONFIG) != config:
            raise ValueError("충돌 · 검사 중 프로젝트 변경")
    return verify


def configure(root, store, args):
    from autosave import locked
    with locked(store):
        if args.action == "set":
            command = args.command
            if not command or not command[0] or not shutil.which(command[0]):
                raise ValueError("verify set -- 실행파일 [인자]를 지정하세요.")
            path = Path(shutil.which(command[0])).resolve()
            if path.is_relative_to(root):
                raise ValueError("작업 폴더 외부의 런타임을 지정하세요.")
            argv = [str(path), *command[1:]]
            privacy.check_command(argv)
            protect.save(store, dict(argv=argv, scope=backups.scope(root)), CONFIG)
        elif args.action == "off":
            (store/CONFIG).unlink(missing_ok=True)
        data = protect.load(store, CONFIG)
        print("ContextDuet verify", "ON" if data and data["scope"] == backups.scope(root) else "OFF")
