"""Three-way reconciliation, peer diff checks and isolated candidate validation."""
import ast
from collections import Counter
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace

import backups
import conflicts
import isolate
import portable_isolation
import portable_fs
import protect
import relay
import privacy
import project_policy
import snapshots
import transaction as tx
import webcheck

CONFIG = ".verify"


def merge(base, current, incoming):
    if base == current:
        return incoming
    if None in (base, current, incoming):
        raise ValueError("충돌 · 삭제 또는 생성이 겹쳤습니다.")
    with tempfile.TemporaryDirectory(prefix="relay-merge-") as d:
        for name, data in zip(("current","base","incoming"), (current,base,incoming)):
            (Path(d)/name).write_bytes(data)
        p = subprocess.run([portable_fs.executable("git"),"merge-file","-p","current","base","incoming"], cwd=d,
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
                imports.append(([stem.as_posix()+".py",(stem/"__init__.py").as_posix()],
                                {a.name for a in node.names if a.name!="*"}))
            elif isinstance(node, ast.Import):
                for a in node.names:
                    stem = a.name.replace(".","/")
                    imports.append(([stem+".py",stem+"/__init__.py"],set()))
    return exports, imports


def dependencies(before, candidate, changed):
    if not any(name.endswith(".py") for name in changed):
        return

    def scan(files, final):
        result = {}
        for name, data in files.items():
            if not name.endswith(".py"):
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
            if removed or unresolved:
                raise ValueError("의존성 충돌 · "+conflicts.display(name)+" → "+
                                 conflicts.display(provider or prior or paths[0]))


class CandidateFailure(ValueError):
    def __init__(self, message, path=None):
        super().__init__(message)
        self.path = path


def validate(root, store, changes, *, duet=False, required_config=None, partial=False, trial=False):
    stamp = snapshots.boundary(root, duet=duet)
    with tempfile.TemporaryDirectory(prefix="relay-check-") as folder:
        base = Path(folder).resolve()
        if base.is_relative_to(root):
            raise ValueError("프로젝트 밖에 검사 폴더가 필요합니다.")
        copy = base/"project"
        copy.mkdir()
        state = isolate.files(root, (Path(n) for n in snapshots.names(root, duet=duet)), copy, duet=duet)
        candidate = state.source.copy()
        for name, (old, new, _) in changes.items():
            if not portable_fs.valid_relative(name):
                raise ValueError("검증 경로 오류")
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
        config = protect.load(store, CONFIG)
        registered = config and config["scope"] == backups.scope(root)
        if required_config is not None and (not registered or config != required_config):
            raise ValueError("검사 중 프로젝트 테스트 설정 또는 브랜치가 바뀌었습니다.")
        packages = webcheck.verify(root, copy, candidate, changes, registered=registered)
        if registered:
            command = config.get("partial") if partial else config["argv"]
            if not command:
                raise ValueError("부분 검사를 등록하거나 최종 병합을 기다리세요.")
            privacy.check_command(command)
            args = SimpleNamespace(runtime="/bin/sh", arguments=["-c",shlex.join(command)],
                                   command=command, packages=packages, trial=trial)
            try:
                isolate.launch(root, base, copy, "/bin/sh", args, quiet=True)
            except isolate.CheckExit as exc:
                # A project-wide exit status does not identify a file in a batch.
                path = next(iter(changes)) if len(changes) == 1 else None
                failure = CandidateFailure(str(exc), path)
                failure.check_exit = getattr(exc, 'returncode', None)
                raise failure from exc
            print("ContextDuet · 프로젝트 테스트 통과",flush=True)
    def verify():
        if snapshots.boundary(root, duet=duet) != stamp or protect.load(store, CONFIG) != config:
            raise ValueError("충돌 · 검사 중 프로젝트 변경")
    return verify


def configure(root, store, args):
    from autosave import locked
    with locked(store):
        current = protect.load(store, CONFIG)
        scope = backups.scope(root)
        if args.action not in ("status", "set", "off") and not (
                current and current["scope"] == scope and current.get("argv")):
            raise ValueError("먼저 현재 브랜치에서 verify set으로 최종 검사를 등록하세요.")
        if args.action in ("project-on", "project-off") or (args.action == "decision" and current.get("project")):
            project_policy.configure(current, args)
            protect.save(store, current, CONFIG)
        elif args.action in ("intent-on", "intent-off", "decision"):
            import intent_merge
            if args.action == "intent-off" and current.get("project"):
                # Project mode still uses the explicitly registered decisions.
                current.pop("intent", None)
            else:
                intent_merge.configure(current, args)
            protect.save(store, current, CONFIG)
        elif args.action in ("agent-on", "agent-off"):
            if args.action == "agent-on":
                current["agent"] = True
            else:
                current.pop("agent", None)
            protect.save(store, current, CONFIG)
        elif args.action in ("set", "set-partial"):
            command = args.command
            if not command or not command[0] or command[0].startswith("-"):
                raise ValueError("verify set -- 실행파일 [인자]를 지정하세요.")
            if sys.platform != "darwin" and portable_isolation.backend(root)[0] == "Docker":
                # Commands name an executable in the local image. Never resolve
                # a Windows .cmd wrapper or reinterpret user arguments on the host.
                if "/" in command[0] or "\\" in command[0] or ":" in command[0]:
                    raise ValueError("Docker 이미지 안의 실행 파일 이름을 지정하세요.")
                argv = command
            elif not shutil.which(command[0]):
                raise ValueError("verify set -- 실행파일 [인자]를 지정하세요.")
            else:
                path = Path(shutil.which(command[0])).resolve()
                if path.is_relative_to(root):
                    raise ValueError("작업 폴더 외부의 런타임을 지정하세요.")
                argv = [str(path), *command[1:]]
            privacy.check_command(argv)
            if args.action == "set-partial":
                project_policy.disable(current)
                protect.save(store, dict(current, partial=argv), CONFIG)
            else:
                # Replacing the final gate must not silently inherit an older partial gate.
                protect.save(store, dict(argv=argv, scope=scope), CONFIG)
        elif args.action == "off-partial":
            if current.pop("partial", None):
                project_policy.disable(current)
            protect.save(store, current, CONFIG)
        elif args.action == "off":
            (store/CONFIG).unlink(missing_ok=True)
        data = protect.load(store, CONFIG)
        enabled = data and data["scope"] == scope
        print("ContextDuet verify", "ON" if enabled else "OFF",
              "· partial", "ON" if enabled and data.get("partial") else "OFF",
              "· agent", "ON" if enabled and data.get("agent") else "OFF",
              "· intent", "ON" if enabled and data.get("intent") else "OFF",
              "· project", "ON" if enabled and data.get("project") else "OFF")
