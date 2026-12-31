# Pairing and handoffs

[← ContextDuet](../README.en.md) · **English** · [한국어](usage.ko.md)

Type one command at a time **in the chat**. Start with `$relay` in Codex or `/relay` in Claude Code. For file rollback, see [file protection and recovery](protection.md).

| Goal | Choose | What's available |
| --- | --- | --- |
| Continue in new chats | [Project pairing](#pair-new-chats-automatically) | New excerpts from the same worktree and branch |
| Share between two chats | [Named pairing](#pair-two-specific-chats) | Excerpts after both chats join under the same name |
| Keep a decision for later | [Send and Resume](#save-and-recover) | A named handoff with decisions, constraints, tests and next steps |
| Continue after a crash | [Recover](#save-and-recover) | Recent checkpoints compared with the current Git state |

**Autosave and sharing are separate.** `auto on` records local checkpoints. `live auto on` enables automatic sharing with the other app. Read [privacy and limits](#privacy-and-limits) first.

## Pair new chats automatically

Open the project and enable this **once in either chat**. It is off by default. Enter each command on its own line in the chat.

| Action | Codex | Claude Code |
| --- | --- | --- |
| Enable project pairing | `$relay live auto on` | `/relay live auto on` |
| Check status | `$relay live auto status` | `/relay live auto status` |
| Disable across this worktree | `$relay live auto off` | `/relay live auto off` |

For example, enable it in Codex and say “We decided the weekly chart starts on Monday.” Open a fresh Claude Code chat in **the same worktree and branch** and ask “Write a test for the start day we chose.” A new Codex chat can likewise pick up Claude’s recent work on its first ordinary prompt.

### When a new chat takes over

ContextDuet skips Codex desktop’s suggested next message requests during autosave and Live sharing. If a suggestion displaced your chat in 4.3.0, enter `$relay live auto on` once in that chat to rejoin.

- The setting applies to all branches in this worktree. Each branch pairs one chat per app. Detached or unknown branches pause automatic sharing. Earlier messages from before opt-in stay out.
- If the previous chat in that app is still working, the new prompt is not shared. Retry with another prompt after it finishes. To rejoin a replaced chat, use `live auto on` there. If a missing completion event keeps blocking a switch, turning project pairing off and back on resets automatic pairs on all branches.
- Pairs expire after 24 hours of inactivity. The setting persists and new prompts start a fresh pair. `live off` excludes the current pair from auto pairing. `live auto off` leaves autosave and manual pairs intact.
- A new chat about a different task on the same branch can still receive excerpts from the other app. For separate tasks, use a separate worktree or explicitly pair the two chats before sending ordinary prompts.

## Pair two specific chats

Named pairing works independently, takes precedence and does not carry over to a new chat. To replace a named chat, disconnect and pair again or use a new name.

Open **the same project folder** in both apps. A second clone or another Git worktree has its own ContextDuet state. Enter each command on its own line **in the chat**.

| | Codex | Claude Code |
| --- | --- | --- |
| Pair | `$relay live on weekly` | `/relay live on weekly` |
| Check | `$relay live status` | `/relay live status` |
| Disconnect both | `$relay live off` | `/relay live off` |

The first chat waits. The second confirms the connection. Now try these prompts in order.

1. **Codex** — “Add a weekly chart. Weeks start on Monday. Keep the storage format unchanged.”
2. **Claude Code** — “Review the chart Codex just added. Improve the labels and tell me which edge cases still need tests.”
3. **Codex** — “Read the updated files and add the missing tests. Keep Claude’s label changes.”

Each agent receives new excerpts at its next ordinary prompt or after a tool finishes, even during an ongoing turn. ContextDuet does not wake an idle agent or replay pre-connection messages. Let one agent finish editing a file before the other takes over.

## Save and recover

**Codex desktop** · If you accepted MCP registration during setup, open the app normally and start a fresh chat in the same Git worktree. To register later, run `npx context-duet@7.0.1 mcp-install` once or use `python3 install.py mcp-install` from a Git installation.

Codex registers `contextduet` as a local stdio server in user settings. It runs outside the sandbox and only saves, lists and reads manual handoffs for the Git worktree it starts in. It accepts no arbitrary paths or shell commands. Claude Code continues to use `/relay`. Resume the latest revision before updating a task. If a save is uncertain, check `$relay list` first.

Check registration with `doctor`. Use `mcp-remove` to unregister this server and `remove-hooks` to remove hooks. Both preserve your records.

**For Codex CLI without MCP**, start a session from the Git worktree with the following command.

```sh
npx context-duet@7.0.1 codex
```

The launcher grants Codex write access to this checkout’s history subdirectory under `~/.relay/` via `--add-dir` for this run only. Backup and protection settings stay in the parent directory. Use this with trusted work. Other worktrees and global settings are unchanged. If a save failed in an existing chat, copy the handoff into the new session.

| Action | Codex | Claude Code |
| --- | --- | --- |
| Save a handoff | `$relay send weekly` | `/relay send weekly` |
| List handoffs | `$relay list` | `/relay list` |
| Read the latest revision | `$relay resume weekly` | `/relay resume weekly` |
| List automatic checkpoints | `$relay recover --list` | `/relay recover --list` |
| Recover one session | `$relay recover <id>` | `/relay recover <id>` |
| Check autosave | `$relay auto status` | `/relay auto status` |
| Enable / disable autosave | `$relay auto on` · `$relay auto off` | `/relay auto on` · `/relay auto off` |

- **For a deliberate handoff**, use `$relay send weekly` in Codex, then `/relay resume weekly` in Claude Code. Reverse the prefixes to send it back. Each save creates a revision. If another chat saved first, read the latest revision before retrying. The bundled skill currently writes handoff notes in Korean.
- **For an interrupted session**, replace `<id>` with the 12-character ID from the list. With just one checkpoint, `recover` alone works. An unfinished request may already have changed files. Both recovery commands read context and compare Git state without rolling files back.
- **For names**, use 1–48 lowercase Latin letters, Korean syllables, digits, hyphens, or underscores. Start with a letter or digit. Live names and saved handoffs are independent.

## Privacy and limits

- ContextDuet stores data under `~/.relay/`, outside the project, with owner-only permissions and no additional encryption. Autosave can start when you first use ContextDuet in a worktree. It covers ordinary turns in that worktree, including unpaired sessions. **Enabling project pairing opts future chats into sharing.**
- Autosave retains the latest three turns per session, up to 600 characters per request and 1,000 per reply, plus Git state. Checkpoints expire after seven days without updates. The next save, `auto` command, `recover` or `history status` in the checkout deletes expired files. There is no background timer. Named handoffs persist separately.
- Live shares up to 400 characters per request and 600 per reply from those recent turns. **Excerpts become part of the receiving AI service’s input.** Tool output is not forwarded directly, but replies can quote it. Sensitive-text filters can miss secrets.
- `live off` ends the pair. `auto off` also stops checkpointing and disconnects all pairs in this worktree. Neither erases saved data or messages already received.

## Manage saved history

ContextDuet separates records by checkout and Git directory identity. Replacing a repository at the same path starts with empty history and no inherited pairing or consent. After upgrading, restart both apps and reconnect Live before editing together. Re-enable any desired strict mode. Check `auto status` for the most recent hook failure category, event and timestamp.

Run these commands at a terminal inside the intended checkout. Replace `weekly` and the example ID with the exact target. Deleting a task removes every revision. Deleting a checkpoint removes that session’s saved turns. Stop active sharing before deleting its records.

```sh
python3 -B ~/.codex/skills/relay/scripts/relay.py history status
python3 -B ~/.codex/skills/relay/scripts/relay.py history delete weekly --confirm
python3 -B ~/.codex/skills/relay/scripts/relay.py history delete-auto 012345abcdef --confirm
```

For records from 4.2.2 or earlier, first verify that the previous checkout at this path was yours. `history legacy --confirm` lists old task names and unexpired session IDs. Use `history import weekly --confirm` or `history import-auto 012345abcdef --confirm` with the same Python command. Each import copies one selection, refuses collisions and leaves the original intact. No Live membership or consent is imported. Deleting a copy leaves the original and any messages already delivered intact.

Manual notes, checkpoints, backups and snapshots share credential and contact checks. Excerpts use additional checks for pasted data. Never include secrets in command arguments, including project verification commands. Hosts may retain tool input. The local MCP accepts lines of up to 256 KiB and lists up to 50 tasks at a time. Use the returned offset to continue.

## Troubleshooting and removal

Setup supports the default profile locations. If `CODEX_HOME` or `CLAUDE_CONFIG_DIR` points elsewhere, setup stops before changing the wrong profile.

`npx context-duet@7.0.1 doctor` checks installed files, hook registration in both apps and Codex trust. Also check that Claude Code allows hooks to run. Approval with `trust` requires an interactive terminal. Review any changed files or disabled hooks first. Git installs support `python3 install.py doctor` and `python3 install.py trust`.

If a chat shows no connection status, check the worktree, matching names, hook approvals and `auto status`. If you previously disabled autosave, run `auto on` before pairing. If delivery is missing, verify important decisions with a saved handoff.

If worktree protection or the writer service is active, [turn it off first](protection.md#optional-worktree-protection-on-macos).

To disable both integrations, run `npx context-duet@7.0.1 mcp-remove` and `npx context-duet@7.0.1 remove-hooks`. For a Git checkout, run the commands below in the checkout with the same Python interpreter you installed with.

```sh
python3 install.py mcp-remove
python3 install.py remove-hooks
```

The skill files and saved context remain. From a Git checkout, to run tests in temporary repositories, use `python3 -B -m unittest discover -s relay-tests`.
