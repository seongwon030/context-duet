# Relay

**English** · [한국어](README.ko.md)

Switch between **Codex** and **Claude Code** without retyping what you decided, what changed, or what still needs testing.

Relay is a local plugin built from a shared skill and four hooks. Both agents work in the same Git worktree. Relay passes short excerpts or a saved handoff between them. It needs no server, extra model, or seCall account.

| When you want to… | Use | What the other agent gets |
| --- | --- | --- |
| Switch between two open chats | **Live** | New requests and replies from the paired chat |
| Pick up after a crash or start a fresh chat | **Recover** | Recent checkpoints and a comparison with the working tree |
| Hand off a decision for later | **Send / Resume** | A named, versioned note with decisions, constraints, tests, and next steps |

## Install

Tested on macOS with Git, Python 3.9+ and both CLIs under one local account. The hooks use Unix file locks. Relay uses the Python standard library.

1. Set up both apps. The installer expects existing JSON settings at `~/.codex/hooks.json` and `~/.claude/settings.json`. If a file is missing, create it with `{}` after setting up the app. Keep existing files intact.
2. In a terminal, clone Relay and preview the files that will change.

   ```sh
   git clone https://github.com/seongwon030/relay.git
   cd relay
   python3 install.py preview
   ```

3. Review the [installer](install.py) and [hook code](relay/scripts/autosave.py), then run `python3 install.py install`. It copies the skill into each app’s user profile and registers four hooks.
4. Reopen both apps. In Codex, open `/hooks` and review the entries pointing to `relay/scripts/autosave.py` for `UserPromptSubmit`, `Stop`, `PreToolUse`, and `PostToolUse`. Trust those entries if the commands match your installation. Check that Claude Code has hooks enabled too.

## Pair new chats automatically

Open the project and enable this **once in either chat**. It is off by default. Enter each command on its own line in the chat.

| Action | Codex | Claude Code |
| --- | --- | --- |
| Enable project pairing | `$relay live auto on` | `/relay live auto on` |
| Check status | `$relay live auto status` | `/relay live auto status` |
| Disable across this worktree | `$relay live auto off` | `/relay live auto off` |

For example, enable it in Codex and say “We decided the weekly chart starts on Monday.” Open a fresh Claude Code chat in **the same worktree and branch** and ask “Write a test for the start day we chose.” A new Codex chat can likewise pick up Claude’s recent work on its first ordinary prompt.

- The setting applies to all branches in this worktree. Each branch pairs one chat per app. Detached or unknown branches pause automatic sharing. Earlier messages from before opt-in stay out.
- If the previous chat in that app is still working, the new prompt is not shared. Retry with another prompt after it finishes. To rejoin a replaced chat, use `live auto on` there. If a missing completion event keeps blocking a switch, turning project pairing off and back on resets automatic pairs on all branches.
- Pairs expire after 24 hours of inactivity. The setting persists and new prompts start a fresh pair. `live off` excludes the current pair from auto pairing. `live auto off` leaves autosave and manual pairs intact.
- A new chat about a different task on the same branch can still receive excerpts from the other app. For separate tasks, use a separate worktree or explicitly pair the two chats before sending ordinary prompts.

## Pair two specific chats

Named pairing works independently, takes precedence and does not carry over to a new chat. To replace a named chat, disconnect and pair again or use a new name.

Open **the same project folder** in both apps. A second clone or another Git worktree has its own Relay state. Enter each command on its own line **in the chat**.

| | Codex | Claude Code |
| --- | --- | --- |
| Pair | `$relay live on weekly` | `/relay live on weekly` |
| Check | `$relay live status` | `/relay live status` |
| Disconnect both | `$relay live off` | `/relay live off` |

The first chat waits. The second confirms the connection. Now try these prompts in order.

1. **Codex** — “Add a weekly chart. Weeks start on Monday. Keep the storage format unchanged.”
2. **Claude Code** — “Review the chart Codex just added. Improve the labels and tell me which edge cases still need tests.”
3. **Codex** — “Read the updated files and add the missing tests. Keep Claude’s label changes.”

Each agent receives new excerpts at its next ordinary prompt or after a tool finishes, even during an ongoing turn. Relay does not wake an idle agent, replay pre-connection messages, or prevent concurrent edits. Let one agent finish editing a file before the other takes over.

## Same-file warnings

When two Live partners edit the same file in the same worktree and branch, Relay warns about possible overlap. This works with both named and automatic pairs. After upgrading from 3.1, review and approve the new Relay `PreToolUse` entry in Codex `/hooks`.

The second editor gets a warning through the pre-edit hook. The first gets a notice on the next tool callback or at turn end. The host controls when messages appear. Warnings are in Korean. They never block or undo an edit. Even changes to different lines can overlap at the file level. Re-read the file and diff before editing further.

- Relay checks Codex `apply_patch` and Claude Code `Edit`, `Write`, `MultiEdit` and `NotebookEdit`, up to 256 target paths per call. Shell commands, external editors, unpaired chats, subagents and prompts excluded by sensitive-text filters are outside its coverage.
- An edit intent counts for 90 seconds and a post-edit record for up to 10 minutes. The claim ends when the turn finishes. A cancelled edit can briefly trigger a warning.
- Conflict metadata uses file identifiers and expiry times. Queued notices may include short relative paths. The detector stores no patch bodies or tool output.

## Save and recover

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

- Relay stores data under `~/.relay/`, outside the project, with owner-only permissions and no additional encryption. Autosave can start when you first use Relay in a worktree. It covers ordinary turns in that worktree, including unpaired sessions. **Enabling project pairing opts future chats into sharing.**
- Autosave retains the latest three turns per session, up to 600 characters per request and 1,000 per reply, plus Git state. Inactive checkpoints drop out of the list after seven days and are pruned on a later save. Named handoffs persist separately.
- Live shares up to 400 characters per request and 600 per reply from those recent turns. **Excerpts become part of the receiving AI service’s input.** Tool output is not forwarded directly, but replies can quote it. Sensitive-text filters can miss secrets.
- `live off` ends the pair. `auto off` also stops checkpointing and disconnects all pairs in this worktree. Neither erases saved data or messages already received.

## Troubleshooting and removal

If a chat shows no connection status, check the worktree, matching names, hook approvals and `auto status`. If you previously disabled autosave, run `auto on` before pairing. If delivery is missing, verify important decisions with a saved handoff.

From the Relay checkout, run `python3 -B -m unittest discover -s relay-tests` to test in temporary repositories. To remove Relay’s hook registrations, run `python3 install.py remove-hooks` with the same Python interpreter used to install. The skill files and saved context remain.
