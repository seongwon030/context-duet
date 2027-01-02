"""Review only ContextDuet user hooks with the installed Codex app-server."""
import json
import os
from pathlib import Path
import re
import queue
import threading
import shlex
import shutil
import subprocess
import sys
import time

def shell_matcher():
    return "^(Bash|PowerShell|Powershell|powershell|pwsh)$" if sys.platform == "win32" else "^Bash$"


def expected():
    return {("preToolUse", "^apply_patch$"), ("preToolUse", shell_matcher()),
            ("postToolUse", None), ("userPromptSubmit", None), ("stop", None)}


MANUAL = "Codex /hooks → review only the five relay/scripts/autosave.py entries."


class Unsupported(RuntimeError):
    """The local CLI cannot provide the hooks API."""


def codex_path():
    # npx prepends project and ancestor node_modules/.bin directories. Do
    # not run project tools when inspecting or writing the user's trust.
    paths = []
    for part in os.get_exec_path():
        folder = Path(part)
        if folder.is_absolute() and folder.parts[-2:] != ("node_modules", ".bin"):
            paths.append(part)
    os.environ["PATH"] = os.pathsep.join(paths)
    if os.name == "nt":
        # Never search the working directory for a user-level configuration tool.
        for folder in map(Path, paths):
            binary = folder / "codex.exe"
            if binary.is_file():
                return str(binary)
            entry = folder / "node_modules/@openai/codex/bin/codex.js"
            if entry.is_file() and (folder/"codex.cmd").is_file():
                node = next((p/"node.exe" for p in map(Path, paths) if (p/"node.exe").is_file()), None)
                if node:
                    return [str(node), str(entry)]
        raise Unsupported("Codex CLI not found on the user PATH")
    exe = shutil.which("codex") if paths else None
    if not exe:
        raise Unsupported("Codex CLI not found on the user PATH")
    return exe


def rpc(method, params):
    """Keep stdin open until the reply. Closing it early can cancel pending RPCs."""
    init = {"id": 1, "method": "initialize", "params": {
        "clientInfo": {"name": "contextduet", "version": "1"},
        "capabilities": {"experimentalApi": True}}}
    messages = [init, {"method": "initialized", "params": {}},
                {"id": 2, "method": method, "params": params}]
    exe = codex_path()
    command = exe if isinstance(exe, list) else [exe]
    with subprocess.Popen([*command, "app-server", "--stdio"], cwd=Path.home(),
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as process:
        try:
            deadline = time.monotonic() + 10
            # Windows select() cannot wait on anonymous subprocess pipes.
            replies = queue.Queue(maxsize=32)
            def read_output():
                try:
                    while True:
                        line = process.stdout.readline(8*1024*1024 + 1)
                        replies.put(line, timeout=10)
                        if not line or not line.endswith(b"\n"):
                            break
                except (OSError, ValueError, queue.Full):
                    pass
            reader = threading.Thread(target=read_output, daemon=True)
            reader.start()
            for msg in messages:
                process.stdin.write(json.dumps(msg).encode()+b"\n")
                process.stdin.flush()
                if "id" not in msg:
                    continue
                while True:
                    try:
                        line = replies.get(timeout=max(0,deadline - time.monotonic()))
                    except queue.Empty:
                        raise RuntimeError("Codex app-server timed out") from None
                    if not line.endswith(b"\n") or len(line)>8*1024*1024:
                        raise RuntimeError("No usable reply from Codex app-server")
                    reply = json.loads(line)
                    if reply.get("id") == msg["id"]:
                        if "error" in reply:
                            if reply["error"].get("code") == -32601:
                                raise Unsupported("Codex does not support " + method)
                            raise RuntimeError("Codex rejected " + method)
                        break
            return reply["result"]
        finally:
            process.stdin.close()
            try:
                process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                process.kill()


def select(hooks, cfg, command):
    rows = [h for h in hooks if h.get("sourcePath") == str(cfg) and h.get("command") == command]
    pairs = {(h.get("eventName"), h.get("matcher")) for h in rows}
    if len(rows) != 5 or pairs != expected() or len({h["key"] for h in rows}) != 5:
        raise ValueError("Expected five distinct ContextDuet user hooks")
    for h in rows:
        if (h.get("source") != "user" or h.get("handlerType") != "command"
                or h.get("isManaged") is not False or h.get("enabled") is not True
                or h.get("async") or h.get("timeoutSec") != (20 if h.get("eventName") == "stop" else 3) or h.get("pluginId")
                or h.get("trustStatus") not in ("trusted", "untrusted", "modified")
                or not h["key"].startswith(str(cfg)+":")
                or not re.fullmatch(r"sha256:[0-9a-f]{64}", h.get("currentHash", ""))):
            raise ValueError("Unexpected or disabled ContextDuet hook")
    return rows


def persist(state):
    # Upsert only the keys returned by Codex, leaving other hook decisions alone.
    rpc("config/batchWrite", {"edits": [{"keyPath": "hooks.state",
        "mergeStrategy": "upsert", "value": state}]})


def confirm(pending, check, ask):
    if ask("Trust these ContextDuet hooks outside the sandbox? 승인 [y/N] ").strip().lower() not in ("y", "yes"):
        return False
    if check() != pending:
        raise ValueError("Hooks changed during review. Run trust again.")
    persist(pending)
    return True


def review(action, verify, cfg, command):
    interactive = sys.stdin.isatty() and sys.stdout.isatty()
    if action == "install" and not interactive:
        print("Installed. Run npx context-duet@8.1.3 trust in a terminal.")
        return
    if action == "trust" and not interactive:
        raise ValueError("Interactive terminal required. Run npx context-duet@8.1.3 trust.")

    def inspect(display=False):
        verify()
        entries = rpc("hooks/list", {"cwds": [str(Path.home().resolve())]})["data"]
        if len(entries) != 1 or entries[0].get("errors"):
            raise ValueError("Check Codex hook configuration")
        rows = select(entries[0]["hooks"], cfg, command)
        if display:
            print("Claude Code: 5/5 registered in settings.json")
            print("Codex user hooks ·", cfg)
            print(command)
            for row in rows:
                print(" ", row["eventName"], row.get("matcher") or "*", str(row["timeoutSec"])+"s", row["trustStatus"])
        return {h["key"]: {"trusted_hash": h["currentHash"]}
                for h in rows if h["trustStatus"] != "trusted"}

    pending = inspect(True)
    if pending and action != "doctor":
        if confirm(pending, inspect, input):
            pending = inspect()
    if pending:
        raise ValueError(f"Codex: {len(pending)} pending. " + MANUAL)
    print("Codex: 5/5 trusted. Reopen existing sessions. 기존 대화는 다시 여세요.")


def launch(args):
    """Only the current worktree's private state is added for this process."""
    if any(a.startswith(("-C", "--cd", "--add-dir")) for a in args):
        raise ValueError("Run in the target Git worktree without --cd or --add-dir.")
    exe = codex_path()
    sys.path.insert(0, str(Path(__file__).resolve().parent / "relay/scripts"))
    import relay
    root = relay.repository()
    store = relay.history(root, relay.storage(root, create=True), create=True)
    print("ContextDuet · Codex session write access ·", shlex.quote(str(store)),
          file=sys.stderr, flush=True)
    if os.name == "nt":
        command = exe if isinstance(exe, list) else [exe]
        return subprocess.call([*command, "--add-dir", str(store), *args])
    os.execv(exe, [exe, "--add-dir", str(store), *args])


def manage_mcp(action, script, verify):
    """Change one version-checked user key, leaving other server definitions intact."""
    target = {"command": sys.executable, "args": ["-I", "-S", "-B", str(script)]}
    cfg = str(Path.home().resolve()/".codex"/"config.toml")

    def status():
        data = rpc("config/read", {"includeLayers": True})
        users = [row for row in data["layers"] if row["name"]["type"] == "user"
                 and row["name"].get("file") == cfg]
        if len(users) != 1 or not users[0].get("version"):
            raise ValueError("Cannot identify the Codex user configuration")
        version = users[0]["version"]
        entry = users[0]["config"].get("mcp_servers", {}).get("contextduet")
        effective = data["config"].get("mcp_servers", {}).get("contextduet")
        if entry is None and effective is None:
            return "absent", version
        if (not isinstance(entry, dict) or not isinstance(effective, dict)
                or any(entry.get(k) != v or effective.get(k) != v for k, v in target.items())
                or any(effective.get(k) for k in ("cwd", "env", "env_vars"))
                or set(entry) - {"command", "args", "enabled"}):
            raise ValueError("Different contextduet MCP entry found. Left unchanged.")
        return ("registered" if effective.get("enabled", True) else "disabled"), version

    state, version = status()
    if action == "install" and state == "absent":
        print("Optional Codex desktop MCP · local send/resume/list ·", script)
        if input("Register outside the sandbox? MCP 등록 [y/N] ").strip().lower() in ("y", "yes"):
            action = "mcp-install"
            state, version = status()
    adding = action == "mcp-install" and state == "absent"
    removing = action == "mcp-remove" and state != "absent"
    if adding:
        verify()
    if adding or removing:
        rpc("config/batchWrite", {"expectedVersion": version, "edits": [
            {"keyPath": "mcp_servers.contextduet", "mergeStrategy": "replace",
             "value": target if adding else None}]})
        state, _ = status()
        if state != ("registered" if adding else "absent"):
            raise ValueError("MCP configuration change was not confirmed")
    print("Codex MCP · contextduet ·", state)
    if state == "absent" and action != "mcp-remove":
        print("Optional desktop handoffs: npx context-duet@8.1.3 mcp-install")
    if state == "disabled" and action == "mcp-install":
        raise ValueError("Enable the existing contextduet entry in Codex settings.")


def consent(root, opts, interactive):
    print("ContextDuet · Install/update user hooks for both apps and start the local background service.")
    print("두 앱의 훅과 백그라운드 서비스를 설치하거나 업데이트합니다. Codex hooks run outside the sandbox.")
    print("현재 브랜치 · Parallel worktrees and automatic publishing after checks ·", repr(str(root)))
    if opts.no_share:
        print("Live 및 자동 저장 설정 유지 · Existing sharing and autosave settings stay unchanged.")
    else:
        print("Live · 대화를 ~/.relay/에 암호화 없이 저장하고 대화와 코드 일부를 상대 모델과 공유합니다.")
        print("Save chats unencrypted in ~/.relay/ and share chat and code excerpts with the other model.")
    if opts.web_install:
        print("Preview · npm ci --ignore-scripts")
    if not opts.yes:
        if not interactive:
            raise ValueError("Run start in a terminal or pass --yes for installation and connection only.")
        if input("신뢰하는 프로젝트에서 진행할까요? Continue in this trusted project? [y/N] ").strip().lower() not in ("y", "yes"):
            raise ValueError("취소했습니다. No changes made.")
