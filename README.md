# Relay

**English** · [한국어](README.ko.md)

Switch between **Codex** and **Claude Code** without retyping what you decided, what changed, or what still needs testing.

Relay is a local plugin built from a shared skill and five hook entries. Both agents work in the same Git worktree. Relay passes short excerpts or a saved handoff between them. It needs no server, extra model, or seCall account.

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

3. Review the [installer](install.py) and [hook code](relay/scripts/autosave.py), then run `python3 install.py install`. It copies the skill into each app’s user profile and registers five hook entries.
4. Reopen both apps. In Codex, open `/hooks` and review the entries pointing to `relay/scripts/autosave.py` for `UserPromptSubmit`, `Stop`, `PreToolUse`, and `PostToolUse`. There are two `PreToolUse` entries, one for native edits and one for `^Bash$`. Trust those entries if the commands match your installation. Check that Claude Code has hooks enabled too.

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

Each agent receives new excerpts at its next ordinary prompt or after a tool finishes, even during an ongoing turn. Relay does not wake an idle agent or replay pre-connection messages. Let one agent finish editing a file before the other takes over.

## Prevent stale edits

**Guard is on by default** for each member of an automatic or named Live connection. Even a lone member must read an existing file in that session before editing it. If Codex reads a file and Claude Code changes it, Relay rejects Codex’s stale edit before execution, even after Claude finishes its turn. The reverse works too. A pending edit temporarily reserves the file. Different lines in the same file count as one target.

After a denial, wait for any ongoing edit to finish. Ask Claude Code to use a full **Read** or Codex to run **`cat path/to/file`** as a standalone command. Relay checks the returned text against the current file. Reapply only the intended change, preserving the other edit. If the changes disagree, stop and resolve the conflict. A fresh read cannot guarantee that the next edit preserves the other agent’s intent.

| Current Live connection, both apps | Codex | Claude Code |
| --- | --- | --- |
| Check mode | `$relay live mode status` | `/relay live mode status` |
| Isolate shell commands by default | `$relay live mode strict` | `/relay live mode strict` |
| Only warn about overlap | `$relay live mode warn` | `/relay live mode warn` |
| Restore protection | `$relay live mode guard` | `/relay live mode guard` |

- Coverage is limited to the same Git worktree and branch. Relay checks Codex `apply_patch` and Claude Code `Edit`, `Write`, `MultiEdit`, and `NotebookEdit`. Upgrading from 3.4, 3.5, 3.6 or 3.7 keeps all five registrations. From 3.3, review the new Relay `^Bash$` entry in Codex `/hooks`.
- This is a hook check, not a filesystem lock. Unrecognized shell writes, external editors, unlinked turns, subagents, sensitive prompts excluded from sharing, missed hooks and oversized events (about 16 MiB) can bypass it. Split patches above 256 targets or 32 MiB of file data. A verified read requires the full text of a file up to 8 MiB. If a file was deleted, stop and confirm before recreating it.
- Pending edits last up to 90 seconds. Overlap warnings last up to 10 minutes or until turn end. Guard keeps up to 1,024 recent path and inode records per Live connection across turns, with fingerprints and session identifiers. After that limit, read unrecognized existing files before editing. Notices may include short relative paths. Guard metadata contains no file contents or patch bodies. Local file backups are stored separately.

## Strict mode for indirect writes

Use `live mode strict` in either connected chat after joining Live. For project pairing send an ordinary request first. Check `live mode status` for **strict**. Both apps use the setting for this Live connection. A new connection starts in `guard`. Use `live mode guard` to switch back. Switching modes invalidates outstanding isolation requests.

For example, `python3 -m entry` can import a module that overwrites a file. An `npm run build` script can do the same several calls later. Strict routes both through a temporary copy, even if Relay cannot predict which files they will change. The runner compares the actual changes, checks for conflicts and backs up eligible files before applying them. One conflict holds the entire batch. Use the backup and restore commands below to recover an earlier version. Native edit tools retain stale-file checks.

- Only a small set of standalone reads such as `cat file.txt`, `pwd` and `ls` go directly to system binaries. Relay also recognizes its own checked CLI operations (including backup and restore) and exact one-use runner retries. Redirections, pipelines, project executables and unknown commands run inside the copy via `/bin/sh -c`. The shell's final exit code determines success. Run independent changes separately. Only file contents are published. Permission changes are discarded. Deletions are held if the run also leaves output outside the temporary project.
- The same macOS isolation, trust, permission and file limits described below apply. Review the actual runner and arguments before approving a one-time execution. There is no direct fallback if isolation fails. Network access is restricted, and the copy excludes Git metadata and ignored dependencies. Git commands, shell-specific syntax and builds may fail. Scripts can still read external files. Use only trusted code.
- Strict applies to the active Live connection and hooked commands. An existing strict member without a valid linked turn may be blocked. Send an ordinary request without sensitive content. External terminals, other tools, inactive sessions and missing hooks remain outside this protection.

## Optional worktree protection on macOS

Run the following from a **separate terminal** in the Git worktree you want to protect. Protection is off by default. It works without enabling Live or sharing prompts. Save open documents and stop existing writes first. Use the command that matches your project in place of the Python example.

```sh
relay_cli() { python3 -I -S -B "$HOME/.codex/skills/relay/scripts/relay.py" "$@"; }
relay_cli protect on
relay_cli protect status
relay_cli backup -- src/Home.tsx
relay_cli protect run --expect src/Home.tsx CURRENT -- python3 -m entry
```

While enabled, ordinary writes, replacements and renames of locked originals fail, including in editors and terminals. Both agents use isolated Bash commands even outside Live. Native edit tools are blocked. The terminal uses `protect run --` followed by an executable and arguments. Each invocation runs in its own disposable copy, with the isolation limits below. The hook and terminal share version checks and backups.

- Read each existing file first. To replace CURRENT in the terminal example, copy its current hash from `backup` and use `relay_cli protect run --expect src/Home.tsx CURRENT -- python3 -m entry`. Repeat `--expect PATH HASH` for each affected path. The command runs in the copy and the hash is checked before publishing. Use `relay_cli restore --expect CURRENT -- src/Home.tsx VERSION` for an explicit restore.
- Run **`relay_cli protect off`** in that same worktree before moving the project, changing branches, removing hooks, editing ignore rules or deleting Relay state. Protection survives process exit and Live disconnection. If interrupted, check `protect status`, use `protect off` to release recorded locks, and verify the files and backups before resuming. Keep the private lock journal under `~/.relay` intact. It records relative paths and file identities.
- The macOS user-immutable flag locks the worktree root, tracked and non-ignored regular files and their parent directories. Git metadata, ignored files and unrelated directories are outside the file inventory. Creating files inside locked directories is restricted. Existing locks, links, submodules, other owners, an unsupported filesystem, over 20,000 entries or a Relay store on another volume can prevent activation. Avoid projects with special metadata. Publication replaces file contents and can lose extended attributes or ACLs.
- This protects against accidental overwrites. Owners can clear user flags. Relay briefly unlocks the target and its parent during publication and recovery. A concurrent external process can race this interval. Scripts run only in the copy, never during that interval. Use trusted code and approve only the specific rewritten command if macOS disallows nested isolation.

### Optional dedicated writer on macOS

Use this **instead of** `protect on` when another process might write during publication or restore. Start in a separate terminal at the repository root using the `relay_cli` function above. Save your work, close writers and stop existing protection first.

```sh
relay_cli service start
relay_cli service status
relay_cli backup -- src/Home.tsx
relay_cli protect run --expect src/Home.tsx CURRENT -- python3 -m entry
# When finished
relay_cli service stop
```

- Use a standalone checkout under a private parent directory you own (mode 0700). The checkout must have its own user-owned `.git` directory. Install Relay outside it. macOS must allow the system helper to access that location. Check the path in the administrator prompt. No system account or permanent startup item is installed.
- Startup replaces protected files with fresh inodes and temporarily transfers ownership of them and their directories. It needs the system Python, up to 128 MiB of source files and no extended ACLs, links, special flags or reserved tool directories in the inventory. Keep the parent private throughout. Git metadata, ignored files, the parent itself and privileged or deliberately uncooperative clients are outside this protection. Do not move the checkout, change branches, stage the temporary `.relay-writer` journal or delete Relay state. Ordinary Git may report different ownership until you stop.
- A privileged supervisor handles ownership and waits for a worker confined to the checkout under a separate temporary UID. The worker receives versioned file requests on a local Unix socket. It checks each file again and atomically replaces it without letting ordinary processes write during the swap. The isolation, backup, `--expect` and `restore` commands above still apply. In a restricted Codex session, local socket access may require individual approval for the exact Relay restore command. Never run the original script with elevated permissions.
- Each replacement is atomic. A batch can be interrupted partway through. Check the transaction procedure below after an interruption. If normal shutdown fails, run `relay_cli service recover` at the same root to return ownership, then check `service status`. Recovery may ask for administrator authentication. It does not rewind file contents. Use `restore` for that. Original paths regain their recorded modes and new files default to 0600.

## Pre-publication checks and project recovery

For direct edits, guard and strict hooks check reads and stale versions. New files need no prior read. Warn mode only warns. **The checks and batch recovery below apply when Relay publishes from a copy.** Use worktree protection or the writer service to route edits through that path.

- If the original changes during isolation, Relay compares the starting, current and proposed versions. Only independent changes merge. Overlapping conflicts and removal of recorded peer additions stop publication. Line comparisons cannot establish intent.
- Relay checks Python syntax, some local dependencies and relative JavaScript-family imports. It checks changed JS syntax when Node is available. Use project tests for TypeScript types, dynamic references and other gaps.
- Register a trusted command for this worktree and branch with e.g. `relay_cli verify set -- python3 -m unittest discover`. Only a registered command runs as a project test. It must pass in an isolated copy within 60 seconds without network or ignored dependencies. Output is suppressed. Use `relay_cli verify status` and `relay_cli verify off` to inspect or disable it.
- Relay compares file state across protection startup and shutdown. Pause external edits during transitions. Replacements happen per file so intermediate states may be visible. An unfinished journal blocks new publications. Inspect `relay_cli transaction status`, then roll back with `relay_cli transaction recover`. Recovery refuses to overwrite later changes. Ownership and chat recovery are separate operations.

Run `relay_cli snapshot save`, find the saved ID with `relay_cli snapshot list` and get the current ID with `relay_cli snapshot status`. Substitute both IDs in `relay_cli snapshot restore SAVED --expect CURRENT` in the same worktree and branch. Relay saves a rescue copy first. **Restore can delete eligible files added since the snapshot.** Parent folders must exist.

Relay keeps eight local, unencrypted snapshots. Each supports up to 10,000 plain text files, 1 MiB per file and 64 MiB total. Exclusions include Git-ignored files, untracked hidden paths, binaries and suspected credentials. Sensitive data detection is imperfect. Recovery after power or disk loss is not guaranteed.

## Shell protection and file backups

Both features run automatically in Live. For each connected agent, guard checks common shell writes before execution. It recognizes literal targets in `>`, `>>`, `tee`, `sed -i`, `cp`, `mv`, `rm`, and file operations such as `git restore -- path` or `git checkout -- path`. Guard may reject a recognized write if a variable, wildcard, directory or earlier `cd` makes the destination uncertain. Use one explicit path per command. In `warn` mode, backups still run.

In guard mode Relay parses a subset of shell syntax. Unrecognized scripts, indirect writes, complex commands, branch switches and external terminals can escape detection. After a missed write you can recover a version **only if it was saved earlier**.

| In the same worktree and branch | Codex | Claude Code |
| --- | --- | --- |
| List versions | `$relay backup src/Home.tsx` | `/relay backup src/Home.tsx` |
| Restore a selected version | `$relay restore src/Home.tsx <version>` | `/relay restore src/Home.tsx <version>` |

Choose the full hash from a `backup` row. The `current` row shows the current hash or `missing`. Restoration replaces the entire file and saves its previous contents first. A pending edit, a changed current hash or a damaged backup stops restoration. Existing permission bits are retained. A recreated file is private (0600). For the CLI, run the following with your own path and hashes. Claude Code uses `~/.claude` in place of `~/.codex`.

```sh
python3 -B ~/.codex/skills/relay/scripts/relay.py backup -- src/Home.tsx
python3 -B ~/.codex/skills/relay/scripts/relay.py restore --expect CURRENT -- src/Home.tsx VERSION
```

Relay snapshots eligible files before and after detected edits on Live turns, including the first active auto member. Read-only commands do not create versions. The latest five distinct contents per path are kept under `~/.relay/<worktree>/.backups` (up to 512 versions and 64 MiB per worktree). Backups are unencrypted, owner-only local copies, separate from chat excerpts. Turning off Live stops new snapshots and leaves saved copies in place.

Only regular UTF-8 text files up to 1 MiB qualify. Git-ignored paths, binary data, common secret filenames, detected credentials and hard links are excluded. Filters can miss secrets. Avoid Live for sensitive work. Backups restore contents only. They are not a Git history or a guarantee against concurrent external writes.

## Python and Node script protection

Live checks scripts by default. If Claude Code saved a file after Codex read it and Codex then runs `python3 update.py`, guard rejects the whole command before execution when a detected target is stale. This works in both directions. Detected writes use the same automatic backup rules as other edits.

- Hooks inspect Python syntax trees and JavaScript tokens without executing the code. They support directly invoked UTF-8 files inside the worktree, `python3 -c`, `node -e`, and simple here-documents. Source limit is 128 KiB.
- Examples include Python `open` in write mode, `Path.write_text`, `write_bytes`, Node `writeFileSync`, `appendFile`, and `fs.promises.writeFile`. Guard can reject a recognized write when its target is uncertain. Even inactive branches can trigger checks.
- Inspection is partial. Indirect imports, aliases, computed calls, external scripts, `python -m` and `npm run` can escape detection. Missed writes may have no new backup.

### Automatic isolation in guard mode

On an active Live turn, run a trusted script as usual, for example `python3 update.py` or `node update.cjs`. When Relay recognizes dynamic evaluation or a child process (Python `exec`, `eval`, `subprocess`, Node `Function`, `eval`, `child_process`), it rewrites the single command to a one-use runner. This also covers the first active auto member. The hook itself never runs the script. In `warn`, only static target checks and backups remain.

1. The app checks permissions. If macOS blocks nested isolation, review the rewritten `auto_isolate.py` command and approve only that invocation. Never grant a blanket exception or rerun the original directly. A ticket is bound to this turn, directory, branch and arguments for five minutes. Use separate commands without redirection or shell expansion.
2. The runner executes in a disposable copy with the preview limits below. On success it checks every changed file against the original snapshot, active edit reservations and the latest version seen by this session. A conflict, unsupported output or failed run stops the batch. Read the full current file, preserve the other edits and revise the script before retrying. Reading a file confirms its version, it does not merge edits.
3. Eligible additions, edits and deletions are applied automatically with backups. Use `backup` and `restore` above to recover. The batch supports up to 32 regular UTF-8 files of at most 1 MiB each with existing parent directories. Replacements are atomic per file. Rollback after an error is best effort and external writers can still race.

Both isolation modes require macOS and `sandbox-exec`. Use trusted scripts only. A missing hook, excluded prompt or unrecognized invocation does not receive this protection.

### Optional isolated preview

Use this to preview a trusted script. Each explicit preview runs once in a disposable copy, shows script output and added, changed or deleted regular files, then discards the copy. **Changes are never applied automatically.**

| Runtime | Codex | Claude Code |
| --- | --- | --- |
| Python | `$relay isolate python3 tools/update.py` | `/relay isolate python3 tools/update.py` |
| Node | `$relay isolate node tools/update.js` | `/relay isolate node tools/update.js` |

From a terminal, try `python3 -B ~/.codex/skills/relay/scripts/relay.py isolate python3 tools/update.py`. The preview uses macOS `sandbox-exec` to restrict writes outside the temporary folder and network access. It stops if unavailable or nested isolation is denied. Scripts can read external files and print output. Only run trusted code.

The copy includes tracked files and non-ignored untracked files in the current worktree. It skips `.git`, links, and common sensitive filenames. Limits are 10,000 files, 128 MiB and 60 seconds. A limited environment and missing ignored dependencies or configuration can change the result.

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
