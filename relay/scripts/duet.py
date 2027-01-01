"""Local coordinator for two independent Git checkouts and one reviewed publication."""
import argparse
import contextlib
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import threading
import time
import unicodedata

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import backups
import portable_fs
import duet_events as events
import live
import privacy
import safety
import protect
import relay
import transaction
from repo_state import git

SIDES = ("codex", "claude")
NAMES = {"codex":"Codex", "claude":"Claude Code"}
LABELS = {"task":"작업 중", "working":"작업 중", "edit":"편집 중", "read":"읽는 중",
          "reply":"응답 완료", "interrupted":"중단", "error":"오류", "done":"완료"}
ENDING = ("merged", "restored")
ERRORS = (ValueError, OSError, subprocess.SubprocessError, sqlite3.Error, RuntimeError)


def check_text(value, length):
    if (not isinstance(value,str) or not value.strip() or len(value)>length
            or "\0" in value or privacy.sensitive(value) or privacy.EXCERPT.search(value)):
        raise ValueError("작업 내용을 확인하세요. 민감정보와 긴 식별자는 제외하세요.")
    return value.strip()


def branch(root):
    return git(root, "symbolic-ref", "--short", "HEAD").decode().strip()


def clean(root):
    entries = git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all").split(b"\0")
    if any(e and not e.startswith(b"?? .omc/") for e in entries):
        raise ValueError("커밋되지 않은 변경이 있습니다. 깨끗한 Git 작업 폴더에서 시작하세요.")


def worktrees(root, name, base, custom, folder):
    location = Path.home().resolve() / ".contextduet"
    if location.resolve().is_relative_to(root):
        raise ValueError("작업 폴더는 홈 디렉터리 밖의 별도 프로젝트여야 합니다.")
    project = location / folder.parent.parent.parent.name
    for path in (location, project):
        relay.checked(path, directory=True, create=True)
    # The root's store key and checkout identity distinguish clones and re-created repositories.
    destination = project / (folder.parent.parent.name[-16:] + "-" + name)
    portable_fs.mkdir_private(destination, exist_ok=False)
    relay.checked(destination, directory=True)
    trees = {}
    created = []
    try:
        for who in SIDES:
            if custom.get(who):
                tree = Path(custom[who]).expanduser().resolve(strict=True)
                if (tree == root or tree in trees.values() or not (tree/".git").is_file()
                        or relay.repository(tree) != tree or live.branch_id(tree) is not None
                        or git(tree, "rev-parse", "--path-format=absolute", "--git-common-dir")
                        != git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
                        or git(tree, "rev-parse", "HEAD").decode().strip() != base):
                    raise ValueError("같은 커밋에서 분리한 전용 Git 작업 폴더를 지정하세요.")
                clean(tree)
            else:
                tree = destination / who
                git(root, "-c", "core.hooksPath=/dev/null", "worktree", "add", "-q", "--detach", str(tree), base)
                created.append(tree)
            trees[who] = tree
        return trees
    except Exception:
        for tree in created:
            with contextlib.suppress(*ERRORS):
                git(root, "-c", "core.hooksPath=/dev/null", "worktree", "remove", str(tree))
        with contextlib.suppress(OSError):
            destination.rmdir()
        raise


class Session:
    def __init__(self, root, name, custom=None, *, resume=False):
        self.root = root.resolve()
        self.name = unicodedata.normalize("NFC", name)
        if not relay.NAME.fullmatch(self.name) or not portable_fs.valid_relative(self.name):
            raise ValueError("세션 이름은 한글, 영문 소문자, 숫자, _와 -를 사용해 48자 이내로 지정하세요.")
        self.store = relay.storage(self.root, True)
        history = relay.history(self.root, self.store, True)
        self.folder = history.resolve() / ".duets" / self.name
        for path in (self.folder.parent, self.folder):
            relay.checked(path, directory=True, create=True)
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.resolving = False
        self.worker = None
        self.scan = {"files":[], "revision":""}
        self.scanned = 0
        self.scan_error = ""
        try:
            self.fd = portable_fs.lock_folder(self.folder, blocking=False)
        except BlockingIOError:
            raise ValueError("같은 세션의 대시보드가 이미 실행 중입니다.") from None
        try:
            self._load(custom or {}, resume)
        except Exception:
            os.close(self.fd)
            self.fd = None
            raise

    def _load(self, custom, resume):
        state = protect.load(self.folder, "session")
        if state is None:
            if not resume:
                clean(self.root)
            if relay.checked(self.store/protect.MARK):
                raise ValueError("보호 모드 또는 전용 서비스가 켜져 있으면 새 협업 세션을 만들 수 없습니다.")
            transaction.ready(self.store)
            scope = backups.scope(self.root)
            ref = git(self.root, "rev-parse", "HEAD").decode().strip()
            trees = worktrees(self.root, self.name, ref, custom, self.folder)
            state = dict(base=ref, scope=scope, branch=branch(self.root), name=self.name,
                         trees={k:str(p) for k,p in trees.items()},
                         ids={k:live.worktree_id(p) for k,p in trees.items()},
                         phase="open", goal="", tasks={}, confirmed={}, tested=False,
                         message="")
        elif custom and any(str(Path(v).expanduser().resolve()) != state["trees"][k]
                            for k,v in custom.items() if v):
            raise ValueError("기존 세션의 전용 폴더를 변경할 수 없습니다.")
        self.data = state
        self.trees = {k:Path(p) for k,p in state["trees"].items()}
        if state["phase"] == "merging" and relay.checked(self.folder / ".duet-undo"):
            transaction.ready(self.store)
            receipt = protect.load(self.folder, ".duet-undo")
            if receipt["scope"] != state["scope"] or receipt["base"] != state["base"]:
                raise ValueError("복구 기록의 기준이 다릅니다.")
            for name, (_, mode, version) in receipt["entries"].items():
                data, access = backups.read_file(self.root, name, assets=True)
                if transaction.version(data) != version or (data is not None and access != mode):
                    raise ValueError("중단 후 원본이 바뀌었습니다. 자동으로 복구하지 않습니다.")
            state.update(phase="merged",message="완료된 병합 기록을 확인했습니다.")
        elif state["phase"] == "merging" and relay.checked(self.folder / ".duet-partial"):
            transaction.ready(self.store)
            state.update(phase="conflict", message="먼저 반영된 변경이 있습니다. 남은 충돌을 검토하세요.")
        elif state["phase"] in ("running","merging"):
            state.update(phase="stopped",message="중단된 세션입니다. 작업 폴더와 원본을 확인하세요.",confirmed={})
        self._check()
        with events.connection(self.folder, init=True):
            pass
        if state["phase"] not in ENDING:
            for who, tree in self.trees.items():
                record = relay.history(tree, relay.storage(tree, True), True)
                link = dict(who=who, folder=str(self.folder), tree=str(tree))
                old = protect.load(record, events.MARK)
                if old and old != link:
                    raise ValueError("이미 다른 세션에 연결한 전용 작업 폴더입니다.")
                protect.save(record, link, events.MARK)
        self._save()
        self.emit("system", "activity", "세션 연결 · " + self.name)

    def _check(self):
        if (backups.scope(self.root) != self.data["scope"]
                or git(self.root,"rev-parse","HEAD").decode().strip() != self.data["base"]
                or relay.checked(self.store/protect.MARK)):
            raise ValueError("원본 브랜치, 커밋 또는 보호 상태가 변경되었습니다.")
        if self.data["phase"] in ENDING:
            return
        self.check_trees()

    def check_trees(self):
        for who, path in self.trees.items():
            if (path.resolve() != path or not (path / ".git").is_file()
                    or live.worktree_id(path) != self.data["ids"][who]):
                raise ValueError("에이전트의 Git 작업 폴더가 변경되었습니다.")

    def _save(self):
        transaction.persist(self.folder, "session", self.data)

    def emit(self, who, kind, text):
        if kind == "working":
            with self.lock:
                self.data["message"] = "두 작업 폴더에서 변경을 확인하고 있습니다."
        events.append(self.folder, who, kind, text)

    def _phase(self, phase, message):
        self.data.update(phase=phase, message=message)
        self._save()
        self.emit("system", "activity", message)

    def _refresh(self, force=False):
        if self.data["phase"] in ENDING or self.data["phase"] == "merging":
            return
        if not force and time.monotonic() - self.scanned < .8:
            return
        import duet_merge
        try:
            self._check()
            new = duet_merge.scan(self.root, self.data["base"], self.trees, folder=self.folder,
                                  rejected=self.data.get("rejected"))
        except ERRORS as exc:
            self.scan_error = str(exc) if isinstance(exc, ValueError) else "작업 트리 상태 확인 실패"
            self.scanned = time.monotonic()
            if force:
                raise ValueError(self.scan_error) from exc
            return
        self.scan_error = ""
        previous = {x["path"]:x for x in self.scan["files"]}
        self.scan = new
        self.scanned = time.monotonic()
        for who, stamp in list(self.data["confirmed"].items()):
            if stamp != new["sides"][who]:
                self.data["confirmed"].pop(who)
                self._phase("open", NAMES[who] + " 변경을 다시 확인하세요.")
        if new["revision"] != getattr(self,"last_revision",None):
            for who in SIDES:
                changed = [f["path"] for f in new["files"] if f[who] and f[who] != previous.get(f["path"],{}).get(who)]
                if changed:
                    self.emit(who,"change","변경 · " + ", ".join(changed[:3]))
            for row in new["files"]:
                if row["composed"]:
                    self.emit("system", "activity", f'병합 후보 · {row["reason"]} · {row["path"]}')
            self.last_revision = new["revision"]

    def state(self):
        with self.lock:
            self._refresh()
            records = events.recent(self.folder)
            d = self.data
            published = self.scan.get("published", [])
            if d["phase"] in ("conflict","failed"):
                partial = protect.load(self.folder,".duet-partial")
                if partial:
                    published = sorted(partial["entries"])
            agents = {}
            for who in SIDES:
                status, task = "대기", d["tasks"].get(who,"")
                for row in records:
                    if row["who"] == who:
                        if row["kind"] == "task":
                            task = row["text"]
                        status = LABELS.get(row["kind"], status)
                done = who in d["confirmed"]
                if done:
                    status = "완료"
                elif d["phase"] == "stopped":
                    status = "중단"
                if not task:
                    paths = [row["path"] for row in self.scan["files"] if row[who]]
                    if paths:
                        task = "변경 · " + ", ".join(paths[:3])
                agents[who] = dict(path=str(self.trees[who]),task=task,status=status,done=done,
                                   stamp=self.scan.get("sides",{}).get(who))
            return dict(project=self.root.name, name=self.name, branch=d["branch"], phase=d["phase"],
                        message=self.scan_error or d["message"], scanError=self.scan_error, goal=d["goal"], tested=d["tested"],
                        events=records, files=self.scan["files"], revision=self.scan["revision"], agents=agents,
                        canRetry=(d["phase"]=="stopped" and bool(self.scan.get("project"))
                                  and d.get("projectRevision")==self.scan.get("revision")),
                        projectSteps=d.get('projectSteps', []), projectCalls=d.get('projectCalls', 0),
                        published=published, agentUsage=d.get("agentUsage"), resolving=self.resolving,
                        canMerge=(len(d["confirmed"])==2 and not self.scan_error and d["phase"] in ("conflict","failed")
                                  and (not d.get('projectRevision') or any(f['conflict'] for f in self.scan['files']))))

    def _background(self, work, *, stage=None):
        def execute():
            try:
                work()
            except Exception as exc:
                with self.lock:
                    msg = str(exc) if isinstance(exc,ValueError) else "작업 실패 · Git 폴더와 실행 환경을 확인하세요."
                    phase = "failed" if len(self.data["confirmed"])==2 else "stopped"
                    if self.data["phase"] == "merged":
                        phase = "merged"  # refused undo must not enable a second publish
                    if phase == "failed" and stage:
                        msg = ("부분 반영 실패 · " if stage == "partial" else "최종 반영 실패 · ") + msg
                        if isinstance(exc, safety.CandidateFailure) and exc.path and any(
                                f["composed"] and f["path"] == exc.path for f in self.scan["files"]):
                            revision = self.scan["revision"]
                            old = self.data.get("rejected")
                            paths = set(old["paths"]) if isinstance(old, dict) and old["revision"] == revision else set()
                            self.data["rejected"] = dict(revision=revision, paths=sorted(paths | {exc.path}))
                            self.scanned = 0
                    self._phase(phase, events.label(msg,240))
        self.worker = threading.Thread(target=execute, name="duet-operation", daemon=True)
        self.worker.start()

    def _run(self, goal, tasks):
        import duet_runner
        duet_runner.run(self.trees, goal, tasks, self.emit, self.stop)
        with self.lock:
            if self.stop.is_set():
                raise ValueError("작업을 취소했습니다. 원본을 유지합니다.")
            self._refresh(True)
            if not self.scan["files"]:
                raise ValueError("두 에이전트가 반영할 변경을 만들지 않았습니다.")
            self.data["confirmed"] = self.scan["sides"].copy()
            self._begin_merge({})

    def _begin_project(self):
        import project_merge
        revision = self.scan["revision"]
        previous = self.data.get("projectRevision")
        if previous and previous != revision:
            self._phase("conflict", "중단된 작업의 기준이 바뀌었습니다. 변경을 다시 확인하세요.")
            return
        approval = getattr(self, "approval", None)
        self.data.update(projectRevision=revision, tested=False)
        self.resolving = True
        self._phase("merging", "프로젝트 병합 준비")

        def publish_project():
            try:
                result, partial = project_merge.execute(self, revision, approval)
                with self.lock:
                    self.data["tested"] = result["tested"]
                    for item in self.scan["files"]:
                        if item["path"] in result.get("resolved", {}):
                            item.update(conflict=False, composed=True, reason="프로젝트 검사 통과",
                                        candidate=result["resolved"][item["path"]])
                    if partial:
                        self._phase("conflict", f'{result["count"]}개 파일을 먼저 반영했습니다. 나머지는 검토하세요.')
                        self._refresh(True)
                    else:
                        self._phase("merged", f'프로젝트 최종 검사 통과 · {result["count"]}개 파일을 원본에 반영했습니다.')
            except project_merge.Hold as exc:
                with self.lock:
                    self._phase("conflict", events.label(str(exc),240))
            finally:
                with self.lock:
                    self.resolving = False
        self._background(publish_project, stage="final")

    def _begin_merge(self, choices):
        import duet_merge
        conflicts = {f["path"] for f in self.scan["files"] if f["conflict"]}
        if self.data.get("projectRevision") and not choices and (
                not self.scan.get("project") or self.scan["revision"] != self.data["projectRevision"]):
            raise ValueError("중단된 프로젝트 검사 설정 또는 작업이 변경되었습니다.")
        if self.scan.get("project") and not choices and self.data["phase"] in ("open","running","stopped"):
            return self._begin_project()
        automatic = bool(conflicts and not choices and (self.scan.get("agent") or self.scan.get("intent"))
                         and not self.data.get("rejected") and self.data["phase"] in ("open", "running"))
        partial = bool(conflicts and not choices and self.scan.get("independent"))
        if conflicts and not choices and not partial and not automatic:
            self._phase("conflict", "같은 구간을 수정했습니다. 파일별로 반영할 변경을 선택하세요.")
            return
        if not automatic and not partial and (set(choices) != conflicts or any(v not in SIDES and not isinstance(v,dict) for v in choices.values())):
            raise ValueError("충돌한 각 파일의 변경을 선택하세요.")
        revision = self.scan["revision"]
        self.data["tested"] = False
        self._phase("merging", "함수 내부 충돌을 확인하고 있습니다." if automatic else
                    "부분 반영 후보를 검증하고 있습니다." if partial else "최종 병합 후보를 검증하고 있습니다.")
        def publish():
            self._check()
            approval = getattr(self, "approval", None)
            selected = choices
            guards = []
            detail = ""
            if automatic:
                import agent_merge
                import intent_merge
                args = self.root, self.data["base"], self.trees, self.folder, revision
                def inputs(intent=False):
                    return duet_merge.resolution_inputs(*args, conflicts, approval, intent=intent)
                def trial(candidate):
                    return duet_merge.merge(*args, candidate, approval=approval, trial=True)["passed"]
                def record(usage):
                    with self.lock:
                        self.data["agentUsage"] = usage
                        self._save()
                with self.lock:
                    self.resolving = True
                try:
                    selected = {}
                    if self.scan.get("intent") and len(conflicts) == 1:
                        rows = inputs(True)
                        if rows:
                            name, = conflicts
                            try:
                                group = intent_merge.calculation(name, rows[name][:3])
                            except ValueError:
                                group = None
                            if group:
                                registered = protect.load(self.store, safety.CONFIG)
                                selected, detail = intent_merge.resolve(
                                    self.root, approval, name, group, registered, trial, self.stop,
                                    record, consent=lambda: inputs(True) == rows, guards=guards)
                    if not detail and self.scan.get("agent"):
                        rows = inputs()
                        selected = agent_merge.propose(rows, self.stop, record, consent=lambda: inputs() == rows)
                finally:
                    with self.lock:
                        self.resolving = False
                if self.stop.is_set():
                    raise ValueError("자동 해결이 중단되었습니다.")
                if not selected and not partial:
                    with self.lock:
                        self._phase("conflict", detail or "계산을 안전하게 합칠 수 없습니다. 충돌 구간을 검토하세요.")
                    return
            is_partial = partial and not selected
            result = duet_merge.merge(self.root,self.data["base"],self.trees,self.folder,revision,selected,
                                      partial=is_partial, approval=approval, rejected=self.data.get("rejected"),
                                      evidence=guards[0] if guards else None)
            with self.lock:
                self.data["tested"] = result["tested"]
                for item in self.scan["files"]:
                    if item["path"] in result.get("resolved", {}):
                        item.update(conflict=False, composed=True,
                                    reason=(detail or "Codex가 양쪽 계산을 조합했습니다.") if automatic else "검토한 변경을 반영했습니다.",
                                    candidate=result["resolved"][item["path"]])
                if is_partial:
                    self._phase("conflict",f'{result["count"]}개 파일을 먼저 반영했습니다. 남은 충돌을 검토하세요.')
                    self._refresh(True)
                    return
                label = ((detail or "Codex 자동 해결") + " · ") if automatic and selected else ""
                self._phase("merged",label + f'{result["count"]}개 파일을 원본 작업 폴더에 반영했습니다.')
        self._background(publish, stage="partial" if partial else "final")

    def action(self, payload):
        if not isinstance(payload,dict):
            raise ValueError("요청 형식을 확인하세요.")
        with self.lock:
            action, phase = payload.get("action"), self.data["phase"]
            if action == "cancel" and (phase=="running" or self.resolving):
                self.stop.set()
                return
            if self.worker and self.worker.is_alive():
                raise ValueError("진행 중인 작업을 기다리세요.")
            if action=="retry" and phase=="stopped" and self.data.get("projectRevision"):
                self._refresh(True)
                if (not self.scan.get("project") or self.scan["revision"] != payload.get("revision")
                        or self.data["projectRevision"] != self.scan["revision"]):
                    raise ValueError("중단된 작업의 변경과 설정을 다시 확인하세요.")
                self.data["confirmed"] = self.scan["sides"].copy()
                self._begin_project()
            elif action == "run" and phase=="open":
                goal = check_text(payload.get("goal"),4000)
                tasks = payload.get("tasks",{})
                if not isinstance(tasks,dict) or (tasks and set(tasks)!=set(SIDES)):
                    raise ValueError("두 에이전트의 할 일을 모두 입력하세요.")
                tasks = {k:check_text(v,2000) for k,v in tasks.items()}
                self._refresh(True)
                if self.scan["files"] or self.data["confirmed"]:
                    raise ValueError("이미 직접 작업한 폴더입니다. 새 세션에서 실행하세요.")
                self.data.update(goal=goal, tasks=tasks)
                self._phase("running","두 에이전트에게 작업을 배분합니다.")
                self._background(lambda: self._run(goal,tasks))
            elif action=="done" and phase=="open" and payload.get("who") in SIDES:
                who = payload["who"]
                try:
                    self._refresh(True)
                except ValueError as e:
                    self._phase("open",str(e))
                    raise
                if self.scan["sides"][who] != payload.get("stamp"):
                    raise ValueError("검토 중 파일이 변경되었습니다. 다시 확인하세요.")
                if not self.scan["files"] and set(self.data["confirmed"]) | {who} == set(SIDES):
                    raise ValueError("반영할 변경이 없습니다.")
                self.data["confirmed"][who] = self.scan["sides"][who]
                self._save()
                self.emit(who, "done", "변경 확인 완료")
                if len(self.data["confirmed"])==2:
                    self._begin_merge({})
            elif action=="merge" and phase in ("conflict","failed"):
                self._refresh(True)
                if (len(self.data["confirmed"])!=2 or self.scan["revision"]!=payload.get("revision")
                        or not isinstance(payload.get("choices"),dict)):
                    raise ValueError("변경을 다시 확인하세요.")
                if self.data.get("projectRevision") and not payload["choices"]:
                    raise ValueError("프로젝트 보류 사유를 해결한 뒤 다시 검증하세요.")
                self._begin_merge(payload["choices"])
            elif action=="undo" and (phase=="merged" or (phase in ("conflict","failed") and relay.checked(self.folder/".duet-partial"))):
                def restore():
                    import duet_merge
                    self._check()
                    duet_merge.undo(self.root, self.folder)
                    with self.lock:
                        self._phase("restored","원본을 병합 전 상태로 복구했습니다.")
                self._background(restore)
            else:
                raise ValueError("지금 실행할 수 없는 작업입니다.")

    def join(self, timeout):
        deadline = time.monotonic()+timeout
        while self.worker and self.worker.is_alive() and time.monotonic()<deadline:
            self.worker.join(max(0,deadline-time.monotonic()))

    def close(self):
        if self.fd is not None:
            self.stop.set()
            self.join(60)
            os.close(self.fd)
            self.fd = None

    def __enter__(self):
        return self

    def __exit__(self,*exc):
        self.close()


def main():
    import duet_server
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name")
    parser.add_argument("--port",type=int,default=0)
    parser.add_argument("--codex-tree")
    parser.add_argument("--claude-tree")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--web", choices=["vite","next"], help="Start three local dev servers in trusted checkouts")
    mode.add_argument("--web-ports", help="Attach running root,Codex,Claude development ports")
    parser.add_argument("--web-install", action="store_true", help="npm ci --ignore-scripts for missing node_modules")
    args = parser.parse_args()
    if args.web_install and not args.web:
        parser.error("--web-install requires --web")
    if args.port < 0 or args.port > 65535:
        parser.error("Invalid port")
    # Do not let npx choose project-local CLI shims for background workers.
    os.environ["PATH"] = os.pathsep.join(
        part for part in os.get_exec_path() if Path(part).is_absolute()
        and Path(part).parts[-2:] != ("node_modules", ".bin"))
    with Session(relay.repository(), args.name, {"codex":args.codex_tree,"claude":args.claude_tree}) as session:
        import duet_preview
        for who,path in session.trees.items():
            print(NAMES[who], path, flush=True)
        if args.web:
            previews = duet_preview.launch(session, args.web, args.web_install)
        else:
            config = duet_preview.attach(args.web_ports) if args.web_ports else None
            previews = contextlib.nullcontext(config)
        with previews as web, duet_server.Server(session, args.port, web) as server:
            print(server.url,flush=True)
            server.serve_forever()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except ERRORS as exc:
        sys.exit("ContextDuet · " + (str(exc) if isinstance(exc,ValueError) else "Git 상태와 실행 권한을 확인하세요."))
