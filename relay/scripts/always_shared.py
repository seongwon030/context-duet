"""Read-only, in-memory dashboard for two agents in one checkout."""
from collections import deque
from pathlib import Path
import threading
import time

import backups
import conflicts
import duet
import duet_events
import duet_merge
import privacy
from repo_state import git

MAX_FILES = 32
MAX_BYTES = 64 * 1024
LABELS = {**duet.LABELS, "change": "작업 중"}
ACTIONS = {"read": "읽기", "edit": "편집 요청", "change": "편집 도구 종료"}


def _path(root, name):
    if (not isinstance(name, str) or conflicts.display(name) == "[경로 숨김]"
            or any(p.startswith(".") for p in Path(name).parts)
            or Path(name).as_posix() != name or not backups.eligible(root, name)):
        return None
    return name


def _diff(root, path, head):
    # Read the exact blob, never run repository-configured filters or diff drivers.
    entry = git(root, "--literal-pathspecs", "ls-tree", "-lz", head, "--", path)
    old = None
    if entry:
        mode, kind, oid, size = entry.split(b"\t", 1)[0].split()
        if mode not in (b"100644", b"100755") or kind != b"blob" or int(size) > MAX_BYTES:
            return ""
        old = git(root, "cat-file", "blob", oid.decode())
    new, _ = duet_merge._read(root, path)
    for data in (old, new):
        if data is not None and (len(data) > MAX_BYTES or b"\0" in data
                                 or privacy.sensitive(data.decode())):
            return ""
    return duet_merge._diff(path, old, new)


class Shared:
    def __init__(self, root: Path, name: str):
        self.root, self.name = root.resolve(), name
        self.branch = duet.branch(self.root)
        self.scope = backups.scope(self.root)
        self.trees = {}
        self.fd = True  # Server stream lifetime, no worktree or session lock.
        self.lock = threading.RLock()
        self.events = deque(maxlen=100)
        self.latest = {}
        self.files = {}
        self.head = None
        self.revision = 0

    def check_trees(self):
        pass

    def close(self):
        with self.lock:
            self.fd = None

    def action(self, payload):
        raise ValueError("공유 폴더에서는 변경 사항만 확인할 수 있습니다.")

    def _active(self, refresh=False):
        try:
            if self.fd is None or backups.scope(self.root) != self.scope:
                return False
            if refresh and self.files:
                self._head()
            return True
        except duet.ERRORS:
            return False

    def _head(self):
        head = git(self.root, "rev-parse", "--verify", "HEAD").strip().decode()
        if head != self.head:
            # Never carry observations across commits or recompute them from unobserved edits.
            self.files.clear()
            self.revision += 1
            self.head = head
        return head

    def feed(self, event):
        who, kind = event.get("who"), event.get("kind")
        if who not in duet.SIDES or kind not in LABELS:
            return
        with self.lock:
            if not self._active():
                return
            try:
                path = _path(self.root, event.get("path"))
            except duet.ERRORS:
                path = None
            if kind in ACTIONS:
                text = ACTIONS[kind] + " · " + (path or "[경로 숨김]")
            else:
                text = duet_events.label(event.get("text")) or LABELS[kind]
            row = dict(who=who, kind=kind, path=path, text=text, time=event.get("time", time.time()))
            self.latest[who] = row
            self.events.append(row)
            if kind != "change" or not path:
                return
            self.revision += 1
            try:
                head = self._head()
                before = self.files.pop(path, {})
                diff = _diff(self.root, path, head)
                if diff:
                    observed = sorted({who, *before.get("observed", [])})
                    self.files[path] = dict(path=path, codex="", claude="", conflict=False,
                                            observed=observed, shared=diff)
                    if len(self.files) > MAX_FILES:
                        del self.files[next(iter(self.files))]
            except duet.ERRORS:
                pass  # Private, binary, inaccessible or unsupported files stay out of the diff.

    def state(self):
        with self.lock:
            active = self._active(refresh=True)
            error = "" if active else "등록된 브랜치와 작업 폴더를 확인하세요."
            agents = {}
            for who in duet.SIDES:
                row = self.latest.get(who, {}) if active else {}
                kind = row.get("kind")
                agents[who] = dict(path=str(self.root), status=LABELS.get(kind, "대기"),
                                   done=kind == "done", stamp=None, task=row.get("text", ""))
            return dict(always="shared", project=self.root.name, name=self.name, branch=self.branch,
                        phase="open" if active else "stopped", goal="", tested=False, scanError=error,
                        message=error or "두 앱이 같은 폴더에서 작업합니다. 편집 도구 실행 후 확인한 변경을 HEAD와 비교합니다.",
                        agents=agents, events=list(self.events) if active else [],
                        files=list(self.files.values()) if active else [], revision=str(self.revision),
                        canMerge=False)
