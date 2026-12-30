"""Review a pair of detached worktrees and publish one checked, reversible batch."""
import difflib
from functools import wraps
import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess
import unicodedata

import autosave
import backups
import compose
import protect
import relay
from repo_state import git, snapshot
import safety
import snapshots
import transaction as tx

SIDES = ("codex", "claude")
UNDO = ".duet-undo"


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


def _original(root, base, allowed=()):
    state = _state(root)
    if (state["head"] != base or state["files"].keys() - set(allowed)
            or git(root, "diff", "--cached", "--name-only", "-z", "--")):
        raise ValueError("원본 커밋 또는 작업 폴더가 바뀌었습니다. 변경 사항을 확인하세요.")
    return backups.scope(root)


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
    return relay.checksum([base, state["head"], state["files"]], ""), names


def _read(tree, name):
    try:
        return backups.read_file(tree, name)
    except FileNotFoundError:
        # read_file returns None for a missing leaf but raises for missing parents.
        return None, 0o600


def _baseline(root, name, entry):
    data, mode = _read(root, name)
    if entry is None and data is None:
        return data, mode
    if entry and data is not None:
        kind, _, oid = entry.split()
        if kind in (b"100644", b"100755"):
            algorithm = "sha1" if len(oid) == 40 else "sha256"
            blob = b"blob %d\0" % len(data) + data
            if hashlib.new(algorithm, blob).hexdigest().encode() == oid:
                return data, mode
    raise ValueError("원본 파일이 기준 커밋과 다르거나 지원하지 않는 형식입니다.")


def _inputs(root, base, trees):
    if (set(trees) != set(SIDES) or len({root, *trees.values()}) != 3
            or not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", base)):
        raise ValueError("기준 커밋과 두 작업 폴더를 확인하세요.")
    scope = _original(root, base)
    workers = {side: _worker(trees[side], base) for side in SIDES}
    names = sorted(workers["codex"][1] | workers["claude"][1])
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
    sides = {s: workers[s][0] for s in SIDES}
    config = protect.load(relay.storage(root), safety.CONFIG)
    registered = config if config and config["scope"] == scope and config.get("argv") else None
    revision = relay.checksum([scope, base, sides, versions, registered], "")
    return scope, revision, rows, sides, registered


def _combine(name, old, a, b, allow_composition):
    if a == b or b == old:
        return a, False, False
    if a == old:
        return b, False, False
    composed = False
    try:
        merged = safety.merge(old, a, b)
    except ValueError:
        merged = compose.candidate(old, a, b) if allow_composition and name.endswith(".py") else None
        if merged is None or len(merged) > backups.MAX_BYTES:
            return None, True, False
        composed = True
    if relay.sensitive(merged.decode()):
        raise ValueError("병합 결과에 민감정보가 포함되어 있습니다.")
    return merged, False, composed


def _diff(name, old, new):
    if old == new:
        return ""
    before = "/dev/null" if old is None else "a/" + name
    after = "/dev/null" if new is None else "b/" + name
    lines = difflib.unified_diff((old or b"").decode().splitlines(True),
                                 (new or b"").decode().splitlines(True), before, after)
    result = "".join(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
                     for line in lines)
    return result or f"--- {before}\n+++ {after}\n"


@_checked
def scan(root: Path, base: str, trees: dict, *, rejected=None) -> dict:
    _, revision, rows, sides, registered = _inputs(root, base, trees)
    files = []
    for name, (old, a, b, _) in rows.items():
        merged, conflict, composed = _combine(name, old, a, b, registered and revision != rejected)
        reason = ""
        if composed:
            reason = "원래 입력으로 각각 계산한 값과 추가분을 합쳤습니다."
        elif conflict and revision == rejected and name.endswith(".py"):
            reason = "병합 후보를 반영하지 못했습니다. 각 변경을 검토하세요."
        elif conflict and name.endswith(".py"):
            reason = ("독립된 계산인지 확인할 수 없습니다." if registered else
                      "프로젝트 테스트를 등록해야 계산을 조합할 수 있습니다.")
        files.append(dict(path=name, codex=_diff(name, old, a),
                          claude=_diff(name, old, b), conflict=conflict, composed=composed,
                          candidate=_diff(name, old, merged) if composed else "", reason=reason))
    return dict(files=files, revision=revision, sides=sides)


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
          approval=None, rejected=None) -> dict:
    store = _ready(root, folder)
    with autosave.locked(store):
        if approval:
            import always
            records, name, sequence = approval
            current_config = always.read(records)
            if not current_config or (current_config['name'],current_config['seq']) != (name, sequence):
                raise ValueError('작업 상태가 바뀌어 반영을 보류했습니다.')
        scope, current, rows, sides, registered = _inputs(root, base, trees)
        if current != revision or relay.checked(folder / UNDO):
            raise ValueError("작업 내용이 바뀌었거나 이미 반영되었습니다. 다시 확인하세요.")
        if not isinstance(choices, dict):
            raise ValueError("충돌 선택을 확인하세요.")
        changes, conflicts = {}, set()
        for name, (old, a, b, mode) in rows.items():
            new, conflict, _ = _combine(name, old, a, b, registered and revision != rejected)
            if conflict:
                conflicts.add(name)
                if choices.get(name) not in SIDES:
                    raise ValueError("충돌 파일마다 반영할 쪽을 선택하세요.")
                new = a if choices[name] == "codex" else b
            changes[name] = old, new, mode
        if set(choices) != conflicts:
            raise ValueError("현재 충돌 목록과 선택이 다릅니다.")
        if not changes:
            return dict(count=0, tested=False)
        _available(root, store, changes)
        verify = safety.validate(root, store, changes, duet=True, required_config=registered)
        created = {}

        def validate():
            if _inputs(root, base, trees)[1] != revision:
                raise ValueError("검사 중 작업 내용이 바뀌었습니다.")
            verify()

        def complete():
            if any(_worker(trees[s], base)[0] != sides[s] for s in SIDES):
                raise ValueError("반영 중 참여자의 작업이 바뀌었습니다.")
            _original(root, base, changes)
            entries = {}
            for name, (old, new, mode) in changes.items():
                if not backups.eligible(root, name):
                    raise ValueError("병합 결과가 복구 대상에서 제외됩니다.")
                tx.check(root, scope, name, new, mode)
                entries[name] = [tx.encode(old), mode, tx.version(new)]
            tx.persist(folder, UNDO, dict(base=base, scope=scope, entries=entries, created=created))

        try:
            _parents(root, changes, created)
            tx.commit(root, store, changes, complete, scope, validate)
        except Exception:
            _cleanup(root, created)
            raise
        return dict(count=len(changes), tested=bool(registered))


@_checked
def undo(root: Path, folder: Path) -> None:
    store = _ready(root, folder)
    with autosave.locked(store):
        doc = protect.load(folder, UNDO)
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
            data, current_mode = backups.read_file(root, name)
            if tx.version(data) != after or (data is not None and current_mode != mode):
                raise ValueError("반영 후 수정된 파일이 있어 복구를 중단했습니다.")
            changes[name] = data, tx.decode(old), mode
        tx.commit(root, store, changes, scope=doc["scope"], validate=validate)
        (folder / UNDO).unlink()
        _cleanup(root, doc["created"])
