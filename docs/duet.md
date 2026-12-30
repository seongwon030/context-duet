# Parallel work with Codex and Claude Code

[README](../README.md) · [한국어](duet.ko.md)

[Live Overlay](overlay.md)

## Start a session

Sign in to both tools, [install and approve the hooks](../README.md#install), and open a trusted macOS Git checkout on a branch with a commit. Start with a clean working tree, including untracked files. The original checkout must have protection mode and the dedicated writer off.

```sh
python3 -I -S -B ~/.codex/skills/relay/scripts/duet.py booking
```

The package entry point is `npx context-duet@5.3.2 duet booking`. Open the full URL printed in the terminal. Its fragment holds the private access key. Keep it private. Only one dashboard may own the same session.

## Choose one workflow

| Mode | Steps | When the changes land |
| --- | --- | --- |
| Direct | Copy the two paths and open **each agent's own folder** in Codex desktop and Claude Code. Give each app its assignment. | Review the diffs and confirm both completion buttons to start verification and publication. |
| Automatic | Enter one goal and choose 자동 실행. A read-only Codex planner splits the task, then both CLIs work in parallel. 역할 직접 지정 lets you specify both roles yourself. | Verification and publication start when both CLIs report success. |

Try “In booking.py change duration to 25 and seats to 12. Take one function each.” Automatic execution uses your logged-in accounts and model quotas. Codex uses workspace-write. Claude Code gets restricted file tools. Planning times out after two minutes and workers after 15 minutes each. Failure or cancellation leaves work in the separate folders.

The dashboard uses Korean labels. To name a direct task, start an app prompt with `[작업] Adjust seat capacity` on its own line. Installed hooks report tool events. Without hooks, Git changes still appear. Existing chats keep their original working directories. Do not mix the two workflows in one session.

To adopt an existing clean, detached worktree at the same commit, pass `--codex-tree /absolute/path` or `--claude-tree /absolute/path` at creation. Use dedicated folders. Duet coordinates two separate working copies. The existing Live feature shares excerpts within a single worktree. A Duet session does not forward private chat excerpts between the two folders.

## Merge, verify and recover

Changes to separate files and independent edits in one file merge automatically. For overlapping edits, compare both diffs and choose a **whole-file version** per conflict. To keep parts of each version, edit the worktrees yourself and confirm again. The controller checks supported syntax and dependencies. To test the candidate with your own command, register it in the original checkout first. For example, a standard-library Python project can use the following command.

```sh
python3 -I -S -B ~/.codex/skills/relay/scripts/relay.py verify set -- python3 -B -m unittest
```

The test runs in an isolated copy with limited dependencies and environment. Changes land uncommitted. Use 원본 되돌리기 before staging, committing or editing the results. If the files or checkout drift, publication or rollback may stop. See [recovery](protection.md) for interrupted transactions. Stop the server with Ctrl+C. Use the same name to reopen or a fresh name for another batch after cleaning the original checkout. Each session supports one publication. No automatic commits or pushes.

## Limits and storage

- Review supports regular UTF-8 files up to 1 MiB each, 512 paths and 64 MiB total for baseline and both versions. Existing snapshot and isolation limits also apply. Sensitive paths, special files, execution-bit changes and ambiguous staging can block publication. Untracked .omc runtime records and new Git-ignored files stay out.
- Worktrees share Git objects and configuration. They separate ordinary file edits and do not confine processes. Use trusted repositories, stay inside the assigned checkout and keep the original branch stable. External writers and semantic conflicts can still affect results.
- The dashboard listens only on 127.0.0.1. It sends diffs to your browser. Automatic goals and roles go to the models. Session data, up to 500 activity entries and rollback data stay under ~/.relay. Keep credentials out of prompts.
- Worktrees under ~/.contextduet and recovery records remain after shutdown. Use `git worktree list`, preserve needed edits, then use `git worktree remove <path>` only for clean, dedicated worktrees.
