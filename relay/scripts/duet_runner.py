"""One automatic duet. Prompts travel over stdin; CLI transcripts stay private."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import suppress
import json
import os
import signal
import subprocess
import sys
import threading
import time

import privacy
import portable_service

PLAN_SECONDS = 120
WORK_SECONDS = 900
CODEX = ['codex', 'exec', '--ephemeral', '--ignore-user-config', '--sandbox']
PLANNER = [*CODEX, 'read-only', '-c', 'model_reasoning_effort="low"', '-']
WORKERS = {
    'codex': [*CODEX, 'workspace-write', '-'],
    'claude': ['claude', '-p', '--restricted', '--strict-mcp-config', '--no-session-persistence',
               '--tools', 'Read,Edit,Write', '--permission-mode', 'acceptEdits',
               '--output-format', 'json', '--effort', 'low'],
}
PLAN = """Split the following goal into exactly two independent assignments in separate
copies of the same Git tree. Honor explicit assignments. Specify concrete files and
non-overlapping changes. Claude has only Read, Edit and Write. Use no tools unless
you must inspect the tree. Output ONLY a JSON object with keys "codex" and "claude",
each a different, concise, self-contained instruction in the user's language.
Start each instruction with a short task title on its own line.
Do not include secrets. Goal follows.\n"""
WORK = """Implement only your assignment now, in this working directory. The other
agent works independently on the same base. Do not access other trees, change Git
state, commit, push, deploy, delegate, or request extra permissions. The goal is
context only. If blocked or incomplete reply DUET_BLOCKED. Only after completing
your assignment reply exactly DUET_DONE without any other text.\n"""


def _terminate(process):
    if sys.platform == 'win32':
        process.kill()  # Exiting the wrapper closes its job, including all descendants.
        return
    # Kill the group even if its leader has exited and a child still owns stdout.
    with suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGTERM)
        time.sleep(.15)
        # macOS can report EPERM for a group containing only a zombie.
        with suppress(PermissionError):
            os.killpg(process.pid, signal.SIGKILL)


def _invoke(command, tree, prompt, seconds, stop, abort):
    if stop.is_set() or abort.is_set():
        raise ValueError('작업을 취소했습니다.')
    try:
        if sys.platform == 'win32':
            command = [portable_service.executable(command[0]), *command[1:]]
        with portable_service.spawn(command, cwd=tree, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
            deadline = time.monotonic() + seconds
            data = prompt.encode()
            try:
                while True:
                    if stop.is_set() or abort.is_set():
                        raise ValueError('작업을 취소했습니다.')
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise ValueError('작업 제한 시간을 초과했습니다.')
                    try:
                        output, _ = process.communicate(data, timeout=min(.2, remaining))
                        break
                    except subprocess.TimeoutExpired:
                        data = None  # communicate resumes the original buffered input
                if process.returncode:
                    raise ValueError(f'{command[0]} 실행 실패 (종료 코드 {process.returncode})')
                return output.decode('utf-8', errors='replace').strip()
            except BaseException:
                _terminate(process)
                raise
    except OSError:
        raise ValueError(f'{command[0]} 실행 파일과 작업 폴더를 확인하세요.') from None


def _json(text):
    try:
        value = json.loads(text)
    except (ValueError, RecursionError):
        value = None
    if not isinstance(value, dict):
        raise ValueError('실행 도구의 응답 형식을 확인할 수 없습니다.')
    return value


def _validate(tasks):
    if (not isinstance(tasks, dict) or tasks.keys() != WORKERS.keys()
            or any(not isinstance(t, str) or not t.strip() or len(t) > 4096 or '\x00' in t
                   for t in tasks.values())
            or tasks['codex'].strip() == tasks['claude'].strip()):
        raise ValueError('Codex와 Claude에 서로 다른 작업을 지정하세요.')


def _title(task):
    first = task.strip().splitlines()[0]
    if (not first.isprintable() or '```' in task or privacy.sensitive(task)
            or privacy.EXCERPT.search(task)):
        return '담당 작업 배정됨'
    return first[:100]


def _check_result(who, output):
    if who == 'claude':
        result = _json(output)
        if (result.get('type') != 'result' or result.get('subtype') != 'success'
                or result.get('is_error') is not False or result.get('permission_denials')):
            raise ValueError('Claude 실행 결과 또는 파일 권한을 확인하세요.')
        output = result.get('result')
    if not isinstance(output, str) or output.strip() != 'DUET_DONE':
        raise ValueError(f'{who} 작업 완료를 확인할 수 없습니다.')


def run(trees, goal, tasks, emit, stop):
    """Plan unless both assignments are supplied. Return only after both CLIs stop."""
    abort = threading.Event()
    try:
        planned = not tasks
        if planned:
            emit('system', 'activity', 'Codex가 두 작업을 나누고 있습니다.')
            tasks = _json(_invoke(PLANNER, trees['codex'], PLAN + goal, PLAN_SECONDS, stop, abort))
        _validate(tasks)
        if planned and any(privacy.sensitive(task) for task in tasks.values()):
            raise ValueError('자동 배정 결과에 민감한 정보가 있어 전달을 중단했습니다.')
    except ValueError as exc:
        emit('system', 'error', str(exc))
        raise

    def worker(who):
        prompt = WORK + json.dumps({'goal': goal, 'assignment': tasks[who]}, ensure_ascii=False)
        emit(who, 'working', '작업 시작')
        try:
            output = _invoke(WORKERS[who], trees[who], prompt, WORK_SECONDS, stop, abort)
            _check_result(who, output)
        except ValueError as exc:
            emit(who, 'error', str(exc))
            raise
        emit(who, 'done', '작업 완료')

    for who in WORKERS:
        emit(who, 'task', _title(tasks[who]))
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(worker, who) for who in WORKERS]
        try:
            for future in as_completed(futures):
                future.result()
        finally:
            abort.set()
    if stop.is_set():
        raise ValueError('작업을 취소했습니다.')
