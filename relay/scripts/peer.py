"""Read approved peer edits as untrusted data under the Always checkout lock."""
from collections import Counter
import os
from pathlib import Path
import re
import stat
import subprocess
import time

import backups
import conflicts
import duet_merge
import live
import privacy
import relay
import snapshots
from repo_state import git, git_command

OTHER = {"codex": "claude", "claude": "codex"}
MAX_BYTES = 64 * 1024
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")


def current(root, cfg, source):
    import always

    saved = always.read(relay.history(root, relay.storage(root)))
    if not saved or any(saved[k] != cfg[k] for k in
                        ("root", "name", "branch", "base", "trees", "ids", "mode", "share")):
        return False
    if saved["members"].get(source) != cfg["members"][source]:
        return False
    # One batch checks both detached HEADs and the original branch/commit.
    checkouts = {}
    for row in git(root, "worktree", "list", "--porcelain", "-z").split(b"\0\0"):
        if row:
            name, *fields = row.split(b"\0")
            checkouts[os.fsdecode(name.removeprefix(b"worktree "))] = fields
    head = b"HEAD " + cfg["base"].encode()
    original = checkouts[str(root)]
    if head not in original or not any(field.startswith(b"branch refs/heads/") and
                                       backups.digest(field[7:]) == cfg["branch"] for field in original):
        return False
    for role in OTHER:
        tree = Path(cfg["trees"][role])
        if (tree != root / always.LOCAL / cfg["name"] / role or tree.resolve() != tree
                or (tree / ".git").is_symlink() or not (tree / ".git").is_file()
                or checkouts[str(tree)][:2] != [head, b"detached"]
                or live.worktree_id(tree) != cfg["ids"][role]):
            return False
    return True


def _candidates(root, tree, cfg, source, path):
    member = cfg["members"][source]
    recent = [e["path"] for e in reversed(cfg["events"]) if e["who"] == source and e["kind"] == "change"]
    names = []
    for name in dict.fromkeys([*recent, *reversed(member["files"])]):
        if path is not None and name != path:
            continue
        if (name not in member["files"] or not isinstance(member["versions"].get(name), list)
                or conflicts.display(name) == "[경로 숨김]" or not snapshots.eligible(name)):
            continue
        relative = Path(name)
        if relative.is_absolute() or any(p.startswith(".") for p in relative.parts):
            continue
        # Git rejects the entire check-ignore batch for a symlinked parent.
        # read_file independently enforces O_NOFOLLOW on every component.
        if any((base / parent).is_symlink() for base in (root, tree) for parent in reversed(relative.parents)):
            continue
        names.append(name)
        if len(names) == 24:
            break
    return names


def _ignored(tree, names):
    result = subprocess.run([*git_command(tree), "check-ignore", "--no-index", "-z", "--stdin"],
                            input=b"".join(os.fsencode(n) + b"\0" for n in names),
                            cwd=tree, capture_output=True, timeout=0.5)
    if result.returncode not in (0, 1):
        raise ValueError("Cannot check ignored files")
    return {os.fsdecode(name) for name in result.stdout.split(b"\0")}


def _kind(name, added):
    if re.search(r"실패|오류|\bfail(?:ed|ure|ures)?\b", added, re.I):
        return "failure"
    if Path(name).suffix.lower() in (".md", ".txt", ".rst", ".adoc"):
        return "decision"
    if re.search(r"\b(?:api|schema|contract|openapi)\b", name, re.I):
        return "api"
    return "code"


def _change(tree, root, name, mark, entry, full, overlay):
    data, mode = backups.read_file(tree, name)
    if not data or len(data) > MAX_BYTES:
        return
    digest = backups.digest(data)
    if mark != [stat.S_IFREG | mode, digest]:
        return
    text = data.decode()
    if CONTROL.search(text) or any(privacy.EXCERPT.search(line) for line in text.splitlines()):
        return
    # Verify original bytes against the Git blob before comparing. Never emit
    # removed lines, and never reread the worker after checking its digest.
    if name in overlay:
        old, access = duet_merge._read(root, name)
        version, mode = overlay[name]
        if (backups.digest(old) if old is not None else "missing") != version or (old is not None and access != mode):
            return
    else:
        old, _ = duet_merge._baseline(root, name, entry)
    if data == old:
        return
    prior = Counter((old or b"").decode().splitlines())
    lines = []
    for line in text.splitlines():
        if prior[line]:
            prior[line] -= 1
        elif line.strip():
            lines.append(line)
    added = "\n".join(lines)
    if not added and not full:
        return
    return dict(path=name, version=digest[:12], kind=_kind(name, added),
                text=text if full else added[:1200])


def changes(root, cfg, side, *, path=None):
    """Return only the other worker's successful PostToolUse revisions."""
    if not cfg or cfg.get("mode") != "parallel" or cfg.get("share") is not True:
        return []
    deadline = time.monotonic() + 1.5
    try:
        source = OTHER[side]
        member = cfg["members"][source]
        marks = member["versions"]
        if not marks or str(root) != cfg["root"] or not current(root, cfg, source):
            return []
        tree = Path(cfg["trees"][source])
        names = _candidates(root, tree, cfg, source, path)
        if not names:
            return []
        ignored = _ignored(root, names) | _ignored(tree, names)
        overlay = duet_merge._overlay(tree, cfg["base"])
        entries = {}
        for row in git(root, "--literal-pathspecs", "ls-tree", "-z", cfg["base"], "--", *names).split(b"\0"):
            if row:
                entry, filename = row.split(b"\t", 1)
                entries[os.fsdecode(filename)] = entry
        rows = []
        for name in names:
            if time.monotonic() >= deadline or len(rows) >= 8:
                break
            if name in ignored:
                continue
            try:
                row = _change(tree, root, name, marks[name], entries.get(name), path is not None, overlay)
                if row:
                    rows.append(row)
            except (OSError, ValueError):
                continue
        return rows
    except (KeyError, TypeError, OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return []
