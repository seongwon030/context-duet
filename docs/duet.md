# Parallel work with Codex and Claude Code

[README](../README.en.md) · [한국어](duet.ko.md)

[Live Overlay](overlay.md)

## Start a session

Sign in to both tools, [install and approve the hooks](../README.en.md#install), and open a trusted Git checkout on macOS, Linux or Windows on a branch with a commit. Start with a clean working tree, including untracked files. The original checkout must have protection mode and the dedicated writer off.

```sh
python3 -I -S -B ~/.codex/skills/relay/scripts/duet.py booking
```

The package entry point is `npx context-duet@8.1.3 duet booking`. Open the full URL printed in the terminal. Its fragment holds the private access key. Keep it private. Only one dashboard may own the same session.

## Choose one workflow

| Mode | Steps | When the changes land |
| --- | --- | --- |
| Direct | Copy the two paths and open **each agent's own folder** in Codex desktop and Claude Code. Give each app its assignment. | Review the diffs and confirm both completion buttons to start verification and publication. |
| Automatic | Enter one goal and choose 자동 실행. A read-only Codex planner splits the task, then both CLIs work in parallel. 역할 직접 지정 lets you specify both roles yourself. | Verification and publication start when both CLIs report success. |

Try “In booking.py change duration to 25 and seats to 12. Take one function each.” Automatic execution uses your logged-in accounts and model quotas. Codex uses workspace-write. Claude Code gets restricted file tools. Planning times out after two minutes and workers after 15 minutes each. Failure or cancellation leaves work in the separate folders.

The dashboard uses Korean labels. To name a direct task, start an app prompt with `[작업] Adjust seat capacity` on its own line. Installed hooks report tool events. Without hooks, Git changes still appear. Existing chats keep their original working directories. Do not mix the two workflows in one session.

To adopt an existing clean, detached worktree at the same commit, pass `--codex-tree /absolute/path` or `--claude-tree /absolute/path` at creation. Use dedicated folders. Duet coordinates two separate working copies. The existing Live feature shares excerpts within a single worktree. A Duet session does not forward private chat excerpts between the two folders.

## Merge, verify and recover

- ContextDuet combines supported JS and TS functions, JSX props, CSS declarations, JSON and YAML keys, and Markdown sections. It can follow an unambiguous file move when one side preserves the original bytes and the other edits them.
- While conflicts remain, verified independent changes can land first. With a code dispute, this generally means unlinked documentation or simple constant modules with registered checks. Moves, deletions and configuration changes wait.
- With only a final check registered, the whole batch waits for conflict resolution. To enable early publication, [register a partial check](reference.md#register-a-project-test) and keep the configuration unchanged until the final merge. Undo a partial publication from 6.0 before merging again, since its receipt lacks the original check configuration.
- Choose a whole file, pick a side per region or use **직접 편집** to edit the disputed text. ContextDuet runs validation again. If the files change, review the new revision. Undo also restores earlier partial results from this session.
- Prepare dependencies in the original checkout. The checker follows static module paths and exports and uses local TypeScript for configured projects. Root npm manifest changes can regenerate and check the lockfile offline. Missing cache entries and failed checks can stop publication. Register your own build and business rules. For example, a Python project can run the following check.

```sh
python3 -I -S -B ~/.codex/skills/relay/scripts/relay.py verify set -- python3 -B -m unittest
```

The test runs in an isolated copy with limited dependencies and environment. Changes land uncommitted. Use 원본 되돌리기 before staging, committing or editing the results. If the files or checkout drift, publication or rollback may stop. See [recovery](protection.md) for interrupted transactions. Stop the server with Ctrl+C. Use the same name to reopen or a fresh name for another batch after cleaning the original checkout. Each session supports one publication. No automatic commits or pushes.

## Limits and storage

- The web validation copy supports up to 50,000 files and 512 MiB. Choose a whole version for binary conflicts. Review supports UTF-8 text and supported PNG, JPEG, GIF, WebP, WOFF and WOFF2 assets up to 1 MiB each, 512 paths and 64 MiB total for baseline and both versions. Existing snapshot and isolation limits also apply. Sensitive paths, special files, execution-bit changes and ambiguous staging can block publication. Untracked .omc runtime records and new Git-ignored files stay out.
- Worktrees share Git objects and configuration. They separate ordinary file edits and do not confine processes. Use trusted repositories, stay inside the assigned checkout and keep the original branch stable. External writers and semantic conflicts can still affect results.
- The dashboard listens only on 127.0.0.1. It sends diffs to your browser. Automatic goals and roles go to the models. Session data, up to 500 activity entries and rollback data stay under ~/.relay. Keep credentials out of prompts.
- Worktrees under ~/.contextduet and recovery records remain after shutdown. Use `git worktree list`, preserve needed edits, then use `git worktree remove <path>` only for clean, dedicated worktrees.
