"""Review a pair of detached worktrees and publish one checked, reversible batch."""
import difflib
from functools import wraps
import os
from pathlib import Path
import re
import stat
import subprocess
import unicodedata

import autosave
import backups
import compose
import reconcile
import structured
import protect
import relay
from repo_state import git, matches_blob, snapshot
import safety
import snapshots
import transaction as tx

SIDES = ("codex", "claude")
UNDO = ".duet-undo"
PARTIAL = ".duet-partial"


def _checked(operation):
    @wraps(operation)
    def run(*args, **kwargs):
        try:
            return operation(*args, **kwargs)
        except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
            raise ValueError("Git 작업 폴더 또는 파일을 안전하게 확인할 수 없습니다.") from exc
    return run


def _state(tree):
    state = snapshot(tree)
    if state["unknown"]:
        raise ValueError("Git에서 확인할 수 없는 변경이 있습니다.")
    state["files"] = {name: row for name, row in state["files"].items()
                      if not (name.startswith(".omc/") and row[0] == "?")}
    return state


def _original(root, base):
    state = _state(root)
    if state["head"] != base or git(root, "diff", "--cached", "--name-only", "-z", "--"):
        raise ValueError("원본 커밋 또는 스테이징이 변경되었습니다.")
    return state["files"]


def _overlay(tree, base):
    doc = protect.load(relay.history(tree, relay.storage(tree)), ".always-base")
    if not doc:
        return {}
    if doc["base"] != base:
        raise ValueError("이전 병합 기준이 바뀌었습니다.")
    return doc["entries"]


def _matches(root, name, version, mode):
    data, access = _read(root, name)
    return tx.version(data) == version and (data is None or mode == access)


def _worker(tree, base):
    state = _state(tree)
    if state["branch"] != "(detached)":
        raise ValueError("참여자의 독립 작업 폴더를 확인하세요.")
    names = set(state["files"])
    for row, _ in state["files"].values():
        if row.startswith("u ") or (row.startswith("1 ") and "." not in row.split()[1]):
            raise ValueError("참여자의 스테이징과 작업 내용이 다릅니다. 먼저 정리하세요.")
    # A staged deletion followed by a replacement has two status records for
    # one path. The snapshot is keyed by path and retains only the second.
    if names:
        removed = git(tree, "diff", "--cached", "--no-renames", "--diff-filter=D",
                      "--name-only", "-z", "--")
        if any(os.path.lexists(tree / p.decode()) for p in removed.split(b"\0") if p):
            raise ValueError("삭제로 스테이징한 경로에 새 파일이 있습니다.")
    if state["head"] != base:
        git(tree, "merge-base", "--is-ancestor", base, state["head"])
        paths = git(tree, "diff", "--no-ext-diff", "--no-textconv", "--no-renames",
                    "--name-only", "-z", base, state["head"], "--")
        names.update(p.decode() for p in paths.split(b"\0") if p)
    overlay = _overlay(tree, base)
    for name, (version, mode) in overlay.items():
        if _matches(tree, name, version, mode):
            names.discard(name)
        else:
            names.add(name)
    return relay.checksum([base, state["head"], state["files"], overlay], ""), names


def _read(tree, name):
    try:
        return backups.read_file(tree, name, assets=True)
    except FileNotFoundError:
        # read_file returns None for a missing leaf but raises for missing parents.
        return None, 0o600


def _baseline(root, name, entry):
    data, mode = _read(root, name)
    if entry is None and data is None:
        return data, mode
    if entry and data is not None:
        kind, _, oid = entry.split()
        if kind in (b"100644", b"100755") and matches_blob(root, name, data, oid):
            return data, mode
    raise ValueError("원본 파일이 기준 커밋과 다르거나 지원하지 않는 형식입니다.")


def _inputs(root, base, trees, prior=None):
    if (set(trees) != set(SIDES) or len({root, *trees.values()}) != 3
            or not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", base)):
        raise ValueError("기준 커밋과 두 작업 폴더를 확인하세요.")
    original = _original(root, base)
    scope = backups.scope(root)
    overlay = _overlay(trees["codex"], base)
    if overlay != _overlay(trees["claude"], base):
        raise ValueError("두 작업의 이전 반영 기준이 다릅니다.")
    workers = {side: _worker(trees[side], base) for side in SIDES}
    names = sorted(workers["codex"][1] | workers["claude"][1])
    sides = {s: workers[s][0] for s in SIDES}
    if prior:
        if prior["base"]!=base or prior["scope"]!=scope or prior["sides"]!=sides:
            raise ValueError("부분 반영 후 작업이 변경되었습니다. 복구 후 다시 확인하세요.")
        for name, (_, mode, version) in prior["entries"].items():
            if not _matches(root, name, version, mode):
                raise ValueError("부분 반영 후 원본이 수정되었습니다.")
        names = [n for n in names if n not in prior["entries"]]
    if set(names).intersection(original).difference(overlay):
        raise ValueError("병합 대상 원본이 수정되었습니다. 사용자 변경을 확인하세요.")
    if len(names) > backups.MAX_COUNT:
        raise ValueError("병합 대상 파일 수가 한도를 넘었습니다.")
    entries = {}
    if names:
        for line in git(root, "ls-tree", "-r", "-z", base).split(b"\0"):
            if line:
                info, name = line.split(b"\t", 1)
                entries[os.fsdecode(name)] = info
    rows, versions = {}, {}
    remaining = backups.MAX_TOTAL
    seen = set()
    for name in names:
        canonical = unicodedata.normalize("NFC", name).casefold()
        if (canonical in seen or not name.isprintable() or name.startswith(".omc/")
                or relay.sensitive(name) or not snapshots.eligible(name)
                or not backups.eligible(root, name)):
            raise ValueError("비공개 경로 또는 지원하지 않는 파일이 있습니다.")
        seen.add(canonical)
        if name in overlay:
            if not _matches(root, name, *overlay[name]):
                raise ValueError("이전 반영 파일이 변경되었습니다.")
            old, mode = _read(root, name)
        else:
            old, mode = _baseline(root, name, entries.get(name))
        incoming = {}
        for side in SIDES:
            data = old
            if name in workers[side][1]:
                data, access = _read(trees[side], name)
                if data is not None:
                    if old is not None and (mode ^ access) & 0o100:
                        raise ValueError("실행 권한 변경은 지원하지 않습니다.")
                    if old is None:
                        if incoming.get("codex") is not None and (mode ^ access) & 0o100:
                            raise ValueError("새 파일의 실행 권한이 서로 다릅니다.")
                        mode = access & 0o755
            incoming[side] = data
        values = old, incoming["codex"], incoming["claude"]
        remaining -= sum(len(data or b"") for data in values)
        if remaining < 0:
            raise ValueError("병합 용량 한도를 넘었습니다.")
        if values[1:] != (old, old):
            rows[name] = (*values, mode)
            versions[name] = [mode, *(tx.version(data) for data in values)]
    config = protect.load(relay.storage(root), safety.CONFIG)
    registered = config if config and config["scope"] == scope and config.get("argv") else None
    if prior and "checks" not in prior:
        raise ValueError("이전 버전의 부분 반영 기록에 검사 설정이 없습니다. 되돌린 뒤 다시 병합하세요.")
    if prior and prior["checks"] != relay.checksum(registered, ""):
        raise ValueError("부분 반영 후 검사 설정이 변경되었습니다. 이전 설정으로 복원하거나 되돌리세요.")
    revision = relay.checksum([scope, base, sides, versions, registered, original], "")
    return scope, revision, rows, sides, registered, original


def _combine(name, old, a, b, allow_composition):
    if a == b or b == old:
        return a, False, False
    if a == old:
        return b, False, False
    if backups.asset(name):
        return None, True, False
    if name.lower().endswith(('.css', '.json', '.yaml', '.yml')):
        # A line merge can hide conflicting CSS shorthands and duplicate mapping keys.
        merged = structured.candidate(name, old, a, b)
        if merged is None or len(merged) > backups.MAX_BYTES:
            return None, True, False
        if relay.sensitive(merged.decode()):
            raise ValueError("병합 결과에 민감정보가 포함되어 있습니다.")
        return merged, False, True
    composed = False
    try:
        merged = safety.merge(old, a, b)
        # Clean line merges can still duplicate attributes or object keys.
        structured.validate(name, merged)
    except ValueError:
        merged = compose.candidate(old, a, b) if allow_composition and name.endswith(".py") else None
        if merged is None and old is not None and a is not None and b is not None:
            merged = structured.candidate(name,old,a,b)
        if merged is None or len(merged) > backups.MAX_BYTES:
            return None, True, False
        composed = True
    if relay.sensitive(merged.decode()):
        raise ValueError("병합 결과에 민감정보가 포함되어 있습니다.")
    return merged, False, composed


def _diff(name, old, new):
    if old == new:
        return ""
    if backups.asset(name):
        return f"바이너리 · {len(old or b'')} → {len(new or b'')} bytes"
    before = "/dev/null" if old is None else "a/" + name
    after = "/dev/null" if new is None else "b/" + name
    lines = difflib.unified_diff((old or b"").decode().splitlines(True),
                                 (new or b"").decode().splitlines(True), before, after)
    result = "".join(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
                     for line in lines)
    return result or f"--- {before}\n+++ {after}\n"


def _independent(rows, conflicts, registered):
    if registered and not registered.get("partial"):
        return set()
    # A composed Python calculation needs the final project test, even if
    # only documentation conflicts. Hold its dependents with it.
    if registered:
        conflicts = conflicts | {name for name, (old, a, b, _) in rows.items()
                                 if name.endswith(".py") and old != a and old != b and a != b}
    return reconcile.independent(rows, conflicts, verified=bool(registered))


def _rejected(record, revision, name):
    if isinstance(record, dict):
        return record.get("revision") == revision and name in record.get("paths", [])
    return record == revision  # Existing 6.0 sessions.


def arrange(rows, registered):
    if registered and registered.get('project'):
        import project_analysis
        return project_analysis.moves(rows)
    return reconcile.moves(rows)


def _plan(name, old, a, b, registered, rows, rejected):
    if name == "package-lock.json" and "package.json" in rows and all(
            v is not None and v != rows["package.json"][0] for v in rows["package.json"][1:3]):
        return old, False, False
    result = _combine(name, old, a, b, registered)
    if result[1] and registered and registered.get("project") and not rejected:
        import project_analysis
        extra = project_analysis.candidate(name, old, a, b)
        if extra is not None and len(extra) <= backups.MAX_BYTES and not relay.sensitive(extra.decode()):
            return extra, False, True
    return (None, True, False) if rejected and result[2] else result


@_checked
def scan(root: Path, base: str, trees: dict, *, rejected=None, folder=None) -> dict:
    prior = protect.load(folder, PARTIAL) if folder else None
    _, revision, rows, sides, registered, _ = _inputs(root, base, trees, prior)
    files = []
    for name, (old, a, b, _) in arrange(rows, registered).items():
        merged, conflict, composed = _plan(name, old, a, b, registered, rows, _rejected(rejected, revision, name))
        reason = ""
        if rows[name][1:3] != (a,b):
            composed = True
            reason = "파일 이동과 상대의 내용 변경을 합쳤습니다."
        elif composed:
            reason = ("원래 입력으로 각각 계산한 값과 추가분을 합쳤습니다." if name.endswith(".py")
                      else "독립된 변경을 파일 구조에 맞춰 합쳤습니다.")
        elif conflict and _rejected(rejected, revision, name):
            reason = "병합 후보를 반영하지 못했습니다. 각 변경을 검토하세요."
        elif conflict and name.endswith(".py"):
            reason = ("독립된 계산인지 확인할 수 없습니다." if registered else
                      "프로젝트 테스트를 등록해야 계산을 조합할 수 있습니다.")
        hunks = reconcile.hunks(reconcile.regions(old,a,b)) if conflict and not backups.asset(name) else []
        files.append(dict(path=name, hunks=hunks, codex=_diff(name, old, rows[name][1]),
                          claude=_diff(name, old, rows[name][2]), conflict=conflict, composed=composed,
                          candidate=_diff(name, old, merged) if composed else "", reason=reason))
    conflicts = {f['path'] for f in files if f['conflict']}
    independent = _independent(rows, conflicts, registered) if not prior else set()
    return dict(files=files, revision=revision, sides=sides, independent=sorted(independent),
                agent=bool(registered and registered.get('agent') is True and not prior),
                project=bool(registered and registered.get("project") is True and not prior),
                intent=bool(registered and registered.get('intent') is True and not prior),
                published=sorted(prior['entries']) if prior else [])


@_checked
def resolution_inputs(root, base, trees, folder, revision, conflicts, approval, *, intent=False):
    """Copy a consented snapshot. Never hold the checkout lock during inference."""
    store = _ready(root, folder)
    with autosave.locked(store):
        if approval:
            import always
            records, name, sequence = approval
            cfg = always.read(records)
            if (not cfg or (cfg['name'], cfg['seq']) != (name, sequence)
                    or not cfg['share'] or any(m.get('private') for m in cfg['members'].values())):
                return {}
        if protect.load(folder, PARTIAL) or relay.checked(folder / UNDO):
            return {}
        _, current, rows, _, registered, _ = _inputs(root, base, trees)
        if current != revision or not registered or registered.get('intent' if intent else 'agent') is not True:
            return {}
        if intent:
            # Do not let a worker replace the oracle used to choose its own result.
            if len(rows) != 1 or set(rows) != conflicts:
                return {}
            path, = rows
            if (any(Path(arg).as_posix() == path for arg in registered['argv'])
                    or re.search(r'(?i)(^|[./_-])(__tests__|tests?|specs?|verify|checks?|package|tsconfig|scripts)([./_-]|$)', path)):
                return {}
        return {n:rows[n] for n in conflicts}


def _parents(root, changes, created):
    for name, (old, new, _) in changes.items():
        if old is not None or new is None:
            continue
        for parent in reversed(Path(name).parents):
            path = root / parent
            if path.resolve() != path:
                raise ValueError("연결된 경로에는 파일을 만들 수 없습니다.")
            if not path.exists():
                path.mkdir(mode=0o700)
                info = path.lstat()
                created[str(parent)] = [info.st_dev, info.st_ino]


def _cleanup(root, created):
    for name in sorted(created, key=lambda n: len(Path(n).parts), reverse=True):
        path = root / name
        try:
            info = path.lstat()
            if (path.is_relative_to(root) and path.resolve() == path and stat.S_ISDIR(info.st_mode)
                    and [info.st_dev, info.st_ino] == created[name]):
                path.rmdir()  # Only remove our own still-empty directories.
        except OSError:
            pass


def _ready(root, folder):
    if not relay.checked(folder, directory=True) or folder.resolve() != folder:
        raise ValueError("세션 폴더를 확인하세요.")
    store = relay.storage(root, create=True)
    return store


def _available(root, store, changes):
    tx.ready(store)
    if relay.checked(store / protect.MARK):
        raise ValueError("원본 보호 모드를 확인하세요. 보호 중에는 병합할 수 없습니다.")
    if any(backups.busy(root, store, name) for name in changes):
        raise ValueError("원본에서 편집 중인 파일이 있습니다.")


@_checked
def merge(root: Path, base: str, trees: dict, folder: Path, revision: str, choices: dict, *,
          approval=None, rejected=None, partial=False, trial=False, evidence=None, project=None) -> dict:
    store = _ready(root, folder)
    with autosave.locked(store):
        if approval:
            import always
            records, name, sequence = approval
            current_config = always.read(records)
            if not current_config or (current_config['name'],current_config['seq']) != (name, sequence):
                raise ValueError('작업 상태가 바뀌어 반영을 보류했습니다.')
        prior = protect.load(folder, PARTIAL)
        scope, current, rows, sides, registered, original = _inputs(root, base, trees, prior)
        if current != revision or relay.checked(folder / UNDO):
            raise ValueError("작업 내용이 바뀌었거나 이미 반영되었습니다. 다시 확인하세요.")
        if not isinstance(choices, dict):
            raise ValueError("충돌 선택을 확인하세요.")
        if project is not None:
            if (not registered or not registered.get('project') or prior or choices or not evidence
                    or not project or not set(project) <= rows.keys()
                    or (not partial and set(project) != set(rows))):
                raise ValueError("프로젝트 병합 범위와 동의를 확인하세요.")
            evidence()
        changes, conflicts = {}, set()
        for name, (old, a, b, mode) in arrange(rows, registered).items():
            new, conflict, _ = _plan(name, old, a, b, registered, rows, _rejected(rejected, revision, name))
            if project is not None:
                if name not in project:
                    continue
                if partial and (conflict or new != project[name]):
                    raise ValueError("부분 반영은 독립적인 원래 변경에 한합니다.")
                new = project[name]
                if new is not None and (not isinstance(new, bytes) or len(new)>backups.MAX_BYTES or
                        (not backups.asset(name) and (b"\0" in new or relay.sensitive(new.decode())))):
                    raise ValueError("프로젝트 후보가 허용 범위를 넘습니다.")
            elif conflict:
                conflicts.add(name)
                if partial:
                    continue
                choice = choices.get(name)
                if choice in SIDES:
                    new = a if choice == "codex" else b
                elif not backups.asset(name):
                    new = reconcile.resolve(reconcile.regions(old,a,b), choice)
                else:
                    raise ValueError("바이너리 파일의 버전을 선택하세요.")
            changes[name] = old, new, mode
        if partial:
            if registered and not registered.get("partial"):
                raise ValueError("부분 검사가 없어 최종 검증까지 기다립니다.")
            if prior or choices:
                raise ValueError("이미 처리한 부분 반영입니다.")
            independent = set(project) if project is not None else _independent(rows, conflicts, registered)
            changes = {k:v for k,v in changes.items() if k in independent}
        elif set(choices) != conflicts:
            raise ValueError("현재 충돌 목록과 선택이 다릅니다.")
        if not changes:
            return dict(count=0, tested=False)
        if "package.json" in changes:
            import webcheck
            previous = _overlay(trees["codex"], base).get(webcheck.LOCK)
            webcheck.prepare_lock(root, changes, previous)
        if "package-lock.json" in changes and changes["package-lock.json"][:2]==(None,None):
            changes.pop("package-lock.json")
        if not changes:
            raise ValueError("반영할 변경이 없습니다.")
        for path, (_, new, _) in changes.items():
            try:
                structured.validate(path, new)
            except ValueError as exc:
                raise safety.CandidateFailure(str(exc), path) from exc
        _available(root, store, changes)
        try:
            if partial and registered and registered.get("project"):
                partial_verify = safety.validate(root, store, changes, duet=True, required_config=registered, partial=True)
                partial_verify()
                verify = safety.validate(root, store, changes, duet=True, required_config=registered)
            else:
                verify = safety.validate(root, store, changes, duet=True, required_config=registered, partial=partial, trial=trial)
        except safety.CandidateFailure as exc:
            if trial and getattr(exc, 'check_exit', None) == 1:
                return dict(passed=False)
            raise
        if trial:
            verify()
            return dict(passed=True)
        created = {}

        def validate():
            if _inputs(root, base, trees, prior)[1] != revision:
                raise ValueError("검사 중 작업 내용이 바뀌었습니다.")
            verify()
            if evidence:
                evidence()

        def complete():
            if any(_worker(trees[s], base)[0] != sides[s] for s in SIDES):
                raise ValueError("반영 중 참여자의 작업이 바뀌었습니다.")
            after = _original(root, base)
            untouched = lambda files: {k:v for k,v in files.items() if k not in changes}
            if untouched(original) != untouched(after):
                raise ValueError("반영 중 원본이 변경되었습니다.")
            entries = dict(prior["entries"]) if prior else {}
            for name, (old, new, mode) in changes.items():
                if not backups.eligible(root, name):
                    raise ValueError("병합 결과가 복구 대상에서 제외됩니다.")
                tx.check(root, scope, name, new, mode)
                entries[name] = [tx.encode(old), mode, tx.version(new)]
            folders = {**(prior["created"] if prior else {}), **created}
            tx.persist(folder, PARTIAL if partial else UNDO,
                       dict(base=base, scope=scope, entries=entries, created=folders, sides=sides,
                            checks=relay.checksum(registered, "")))

        try:
            _parents(root, changes, created)
            tx.commit(root, store, changes, complete, scope, validate)
        except Exception:
            _cleanup(root, created)
            raise
        if prior:
            (folder/PARTIAL).unlink(missing_ok=True)
        result = dict(count=len(changes), tested=bool(registered))
        if choices or project is not None:
            result["resolved"] = {p:_diff(p, changes[p][0], changes[p][1])
                                  for p in (project or choices) if p in changes}
        return result


@_checked
def undo(root: Path, folder: Path) -> None:
    store = _ready(root, folder)
    with autosave.locked(store):
        doc = protect.load(folder, UNDO) or protect.load(folder, PARTIAL)
        if not doc or doc["scope"] != backups.scope(root):
            raise ValueError("이 작업 폴더에서 복구할 병합 기록이 없습니다.")
        _available(root, store, doc["entries"])

        def validate():
            if (git(root, "rev-parse", "HEAD").decode().strip() != doc["base"]
                    or git(root, "diff", "--cached", "--name-only", "-z", "--")):
                raise ValueError("병합 이후 커밋 또는 스테이징이 바뀌었습니다.")

        validate()
        changes = {}
        for name, (old, mode, after) in doc["entries"].items():
            data, current_mode = backups.read_file(root, name, assets=True)
            if tx.version(data) != after or (data is not None and current_mode != mode):
                raise ValueError("반영 후 수정된 파일이 있어 복구를 중단했습니다.")
            changes[name] = data, tx.decode(old), mode
        tx.commit(root, store, changes, scope=doc["scope"], validate=validate)
        (folder / UNDO).unlink(missing_ok=True)
        (folder / PARTIAL).unlink(missing_ok=True)
        _cleanup(root, doc["created"])
