"""Private, bounded local activity stream. No transcript or tool output capture."""
import contextlib
import fcntl
import os
from pathlib import Path
import sqlite3
import time

import conflicts
import live
import privacy
import protect
import relay

MARK = ".duet-link"
DB = "activity.sqlite"
ROLES = {"codex": "codex", "claude-code": "claude"}


def label(text, limit=120):
    if not isinstance(text, str) or not text.strip():
        return ""
    if privacy.sensitive(text) or privacy.EXCERPT.search(text) or "```" in text:
        return "비공개 작업"
    return " ".join(text.strip().splitlines()[0].split())[:limit]


@contextlib.contextmanager
def connection(folder, init=False):
    path = folder / DB
    if not relay.checked(path):
        if not init:
            raise ValueError("활동 기록이 없습니다.")
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    if path.stat().st_nlink != 1:
        raise ValueError("활동 기록 경로를 확인하세요.")
    with contextlib.closing(sqlite3.connect(str(path), timeout=.15)) as db, db:
        if init:
            db.execute("CREATE TABLE IF NOT EXISTS activity (id INTEGER PRIMARY KEY AUTOINCREMENT,"
                       "time REAL, who TEXT, kind TEXT, text TEXT)")
        yield db


def append(folder, who, kind, text):
    with connection(folder) as db:
        db.execute("INSERT INTO activity(time, who, kind, text) VALUES(?,?,?,?)",
                   (time.time(), who, kind, label(text, 240)))
        db.execute("DELETE FROM activity WHERE id <= last_insert_rowid()-500")


def recent(folder):
    with connection(folder) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute("SELECT * FROM activity ORDER BY id DESC LIMIT 100").fetchall()
        return [dict(row) for row in reversed(rows)]


def record(records, root, agent, event):
    if not relay.checked(records / MARK):
        return
    link = protect.load(records, MARK)
    who = ROLES.get(agent)
    if not who or link["who"] != who or link["tree"] != str(root):
        return
    folder = Path(link["folder"])
    base = Path.home().resolve() / ".relay"
    if folder.resolve() != folder or not folder.is_relative_to(base):
        return
    if not relay.checked(folder, directory=True) or not relay.checked(folder / "session"):
        return
    # Detached folders can outlive the dashboard. Never log while it is offline.
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            pass
        state = protect.load(folder, "session")
        if (state["trees"].get(who) != str(root) or state["phase"] not in ("open","running")
                or state["ids"].get(who) != live.worktree_id(root)):
            return
        kind = event["hook_event_name"]
        if kind == "UserPromptSubmit":
            text = event.get("prompt", "")
            if not text or live.is_codex_suggestion(agent, text) or live.parse(text):
                return
            if state["phase"] == "open":
                if text.startswith("[작업] "):
                    append(folder, who, "task", label(text[5:], 80))
                else:
                    append(folder, who, "working", "요청 처리 중")
        elif kind in ("Stop", "StopFailure", "Interrupt"):
            append(folder, who, "reply" if kind == "Stop" else "interrupted",
                   "응답 완료" if kind == "Stop" else "응답 중단")
        elif kind in ("PreToolUse", "PostToolUse"):
            tool = event.get("tool_name")
            args = event.get("tool_input") or {}
            if not isinstance(args, dict):
                return
            if tool == "Bash":
                append(folder, who, "activity", "셸 명령 시작" if kind == "PreToolUse" else "셸 명령 종료")
                return
            paths = [args.get("file_path")] if tool == "Read" else conflicts.targets(event)
            for path in paths:
                item = conflicts.identify(root, event["cwd"], path)
                if item:
                    name = conflicts.display(item[2]).strip('"')
                    action = "읽기" if tool == "Read" else ("편집 요청" if kind == "PreToolUse" else "편집 도구 종료")
                    append(folder, who, "read" if tool == "Read" else "edit", action + " · " + name)
                    break
    finally:
        os.close(fd)
