# File protection and recovery

[← ContextDuet](../README.en.md) · **English** · [한국어](protection.ko.md)

Start with **guard**, the default for Live, when switching between apps. To restrict direct writes from terminals and editors, choose one of the macOS options.

| Scope | Option | Coverage and limits |
| --- | --- | --- |
| Live pair | [guard](#prevent-stale-edits) | Checks recognized edits. |
| Live pair | [strict](#strict-mode-for-indirect-writes) | Isolates shell commands by default. Native edits still use guard checks. |
| macOS worktree | [protect](#optional-worktree-protection-on-macos) | Blocks direct writes but briefly unlocks during replacement. |
| macOS worktree | [Dedicated writer](#optional-dedicated-writer-on-macos) | Blocks ordinary user writes even during swaps. Requires administrator approval at startup. |

**What do you need to recover?** [One file](#file-backups-and-restore) · [A project snapshot](#project-snapshots) · [An interrupted batch](#recover-an-interrupted-batch) · [Chat context](usage.md#save-and-recover)

## Prevent stale edits

**Guard is on by default** for each member of an automatic or named Live connection. Even a lone member must read an existing file in that session before editing it. If Codex reads a file and Claude Code changes it, ContextDuet rejects Codex’s stale edit before execution, even after Claude finishes its turn. The reverse works too. A pending edit temporarily reserves the file. Different lines in the same file count as one target.

After a denial, wait for any ongoing edit to finish. Ask Claude Code to use a full **Read** or Codex to run **`cat path/to/file`** as a standalone command. ContextDuet checks the returned text against the current file. Reapply only the intended change, preserving the other edit. If the changes disagree, stop and resolve the conflict. A fresh read cannot guarantee that the next edit preserves the other agent’s intent.

Mode changes apply to both apps in the current Live pair.

| Goal | Codex | Claude Code |
| --- | --- | --- |
| Check mode | `$relay live mode status` | `/relay live mode status` |
| Isolate shell commands by default | `$relay live mode strict` | `/relay live mode strict` |
| Only warn about overlap | `$relay live mode warn` | `/relay live mode warn` |
| Restore protection | `$relay live mode guard` | `/relay live mode guard` |

<details>
<summary>Supported tools, hook and history limits</summary>

- Coverage is limited to the same Git worktree and branch. ContextDuet checks Codex `apply_patch` and Claude Code `Edit`, `Write`, `MultiEdit`, and `NotebookEdit`. Upgrading from 3.4, 3.5, 3.6 or 3.7 keeps all five registrations. From 3.3, review the new ContextDuet `^Bash$` entry in Codex `/hooks`.
- This is a hook check, not a filesystem lock. Unrecognized shell writes, external editors, unlinked turns, subagents, sensitive prompts excluded from sharing, missed hooks and oversized events (about 16 MiB) can bypass it. Split patches above 256 targets or 32 MiB of file data. A verified read requires the full text of a file up to 8 MiB. If a file was deleted, stop and confirm before recreating it.
- Pending edits last up to 90 seconds. Overlap warnings last up to 10 minutes or until turn end. Guard keeps up to 1,024 recent path and inode records per Live connection across turns, with fingerprints and session identifiers. After that limit, read unrecognized existing files before editing. Notices may include short relative paths. Guard metadata contains no file contents or patch bodies. Local file backups are stored separately.

</details>

## File backups and restore

In the same worktree and branch, use the following commands.

| Goal | Codex | Claude Code |
| --- | --- | --- |
| List versions | `$relay backup src/Home.tsx` | `/relay backup src/Home.tsx` |
| Restore a selected version | `$relay restore src/Home.tsx <version>` | `/relay restore src/Home.tsx <version>` |

Choose the full hash from a `backup` row. The `current` row shows the current hash or `missing`. Restoration replaces the entire file and saves its previous contents first. A pending edit, a changed current hash or a damaged backup stops restoration. Existing permission bits are retained. A recreated file is private (0600). For the CLI, run the following with your own path and hashes. Claude Code uses `~/.claude` in place of `~/.codex`.

```sh
python3 -B ~/.codex/skills/relay/scripts/relay.py backup -- src/Home.tsx
python3 -B ~/.codex/skills/relay/scripts/relay.py restore --expect CURRENT -- src/Home.tsx VERSION
```

ContextDuet snapshots eligible files before and after detected edits on Live turns, including the first active auto member. Read-only commands do not create versions. The latest five distinct contents per path are kept under `~/.relay/<worktree>/.backups` (up to 512 versions and 64 MiB per worktree). Backups are unencrypted, owner-only local copies, separate from chat excerpts. Turning off Live stops new snapshots and leaves saved copies in place.

Only regular UTF-8 text files up to 1 MiB qualify. Git-ignored paths, binary data, common secret filenames, detected credentials and hard links are excluded. Filters can miss secrets. Avoid Live for sensitive work. Backups restore contents only. They are not a Git history or a guarantee against concurrent external writes.

## Shell command checks

Shell checks and backups run automatically in Live. For each connected agent, guard checks common shell writes before execution. It recognizes literal targets in `>`, `>>`, `tee`, `sed -i`, `cp`, `mv`, `rm`, and file operations such as `git restore -- path` or `git checkout -- path`. Guard may reject a recognized write if a variable, wildcard, directory or earlier `cd` makes the destination uncertain. Use one explicit path per command. In `warn` mode, backups still run.

In guard mode ContextDuet parses a subset of shell syntax. Unrecognized scripts, indirect writes, complex commands, branch switches and external terminals can escape detection. After a missed write you can recover a version **only if it was saved earlier**.

## Python and Node script protection

Live checks scripts by default. If Claude Code saved a file after Codex read it and Codex then runs `python3 update.py`, guard rejects the whole command before execution when a detected target is stale. This works in both directions. Detected writes use the same automatic backup rules as other edits.

- Hooks inspect Python syntax trees and JavaScript tokens without executing the code. They support directly invoked UTF-8 files inside the worktree, `python3 -c`, `node -e`, and simple here-documents. Source limit is 128 KiB.
- Examples include Python `open` in write mode, `Path.write_text`, `write_bytes`, Node `writeFileSync`, `appendFile`, and `fs.promises.writeFile`. Guard can reject a recognized write when its target is uncertain. Even inactive branches can trigger checks.
- Inspection is partial. Indirect imports, aliases, computed calls, external scripts, `python -m` and `npm run` can escape detection. Missed writes may have no new backup.

### Automatic isolation in guard mode

On an active Live turn, run a trusted script as usual, for example `python3 update.py` or `node update.cjs`. When ContextDuet recognizes dynamic evaluation or a child process (Python `exec`, `eval`, `subprocess`, Node `Function`, `eval`, `child_process`), it rewrites the single command to a one-use runner. This also covers the first active auto member. The hook itself never runs the script. In `warn`, only static target checks and backups remain.

1. The app checks permissions. If macOS blocks nested isolation, review the rewritten `auto_isolate.py` command and approve only that invocation. Never grant a blanket exception or rerun the original directly. A ticket is bound to this turn, directory, branch and arguments for five minutes. Use separate commands without redirection or shell expansion.
2. The runner executes in a disposable copy with the preview limits below. On success it checks every changed file against the original snapshot, active edit reservations and the latest version seen by this session. A conflict, unsupported output or failed run stops the batch. Read the full current file, preserve the other edits and revise the script before retrying. Reading a file confirms its version. It does not merge edits.
3. Eligible additions, edits and deletions are applied automatically with backups. Use `backup` and `restore` above to recover. The batch supports up to 32 regular UTF-8 files of at most 1 MiB each with existing parent directories. Replacements are atomic per file. Rollback after an error is best effort and external writers can still race.

Isolation uses sandbox-exec on macOS, Bubblewrap on Linux and a local Linux Docker engine on Windows or when Bubblewrap is absent on Linux. Bubblewrap needs user namespaces. For Docker, prepare `node:20` locally first. The runner does not pull images. Run `doctor` before registering checks. If the backend cannot start, execution stops. Use trusted scripts only. A missing hook, excluded prompt or unrecognized invocation does not receive this protection.

### Optional isolated preview

Use this to preview a trusted script. Each explicit preview runs once in a disposable copy, shows script output and added, changed or deleted regular files, then discards the copy. **Changes are never applied automatically.**

| Runtime | Codex | Claude Code |
| --- | --- | --- |
| Python | `$relay isolate python3 tools/update.py` | `/relay isolate python3 tools/update.py` |
| Node | `$relay isolate node tools/update.js` | `/relay isolate node tools/update.js` |

From a terminal, try `python3 -B ~/.codex/skills/relay/scripts/relay.py isolate python3 tools/update.py`. The preview uses the selected backend to restrict writes outside the temporary folder and network access. It stops if unavailable or nested isolation is denied. Scripts can read external files and print output. Only run trusted code.

The copy includes tracked files and non-ignored untracked files in the current worktree. It skips `.git`, links, and common sensitive filenames. Limits are 10,000 files, 128 MiB and 60 seconds. A limited environment and missing ignored dependencies or configuration can change the result.

## Strict mode for indirect writes

Use `live mode strict` in either connected chat after joining Live. For project pairing send an ordinary request first. Check `live mode status` for **strict**. Both apps use the setting for this Live connection. A new connection starts in `guard`. Use `live mode guard` to switch back. Switching modes invalidates outstanding isolation requests.

For example, `python3 -m entry` can import a module that overwrites a file. An `npm run build` script can do the same several calls later. Strict routes both through a temporary copy, even if ContextDuet cannot predict which files they will change. The runner compares the actual changes, checks for conflicts and backs up eligible files before applying them. One conflict holds the entire batch. Use the backup and restore commands below to recover an earlier version. Native edit tools retain stale-file checks.

- Only a small set of standalone reads such as `cat file.txt`, `pwd` and `ls` go directly to system binaries. ContextDuet also recognizes its own checked CLI operations (including backup and restore) and exact one-use runner retries. Redirections, pipelines, project executables and unknown commands run inside the copy via `/bin/sh -c`. The shell's final exit code determines success. Run independent changes separately. Only file contents are published. Permission changes are discarded. Deletions are held if the run also leaves output outside the temporary project.
- The same isolation, trust, permission and file limits described above apply. Review the actual runner and arguments before approving a one-time execution. There is no direct fallback if isolation fails. Network access is restricted, and the copy excludes Git metadata and ignored dependencies. Git commands, shell-specific syntax and builds may fail. Scripts can still read external files. Use only trusted code.
- Strict applies to the active Live connection and hooked commands. An existing strict member without a valid linked turn may be blocked. Send an ordinary request without sensitive content. External terminals, other tools, inactive sessions and missing hooks remain outside this protection.

## Optional worktree protection on macOS

Run the following from a **separate terminal** in the Git worktree you want to protect. Protection is off by default. It works without enabling Live or sharing prompts. Save open documents and stop existing writes first. Use the command that matches your project in place of the Python example.

- The macOS user-immutable flag locks the worktree root, tracked and non-ignored regular files and their parent directories. Git metadata, ignored files and unrelated directories are outside the file inventory. Creating files inside locked directories is restricted. Existing locks, links, submodules, other owners, an unsupported filesystem, over 20,000 entries or a ContextDuet store on another volume can prevent activation. Avoid projects with special metadata. Publication replaces file contents and can lose extended attributes or ACLs.
- This protects against accidental overwrites. Owners can clear user flags. ContextDuet briefly unlocks the target and its parent during publication and recovery. A concurrent external process can race this interval. Scripts run only in the copy, never during that interval. Use trusted code and approve only the specific rewritten command if macOS disallows nested isolation.

**Define this function once per terminal.** The writer service and recovery examples below use the same function.

```sh
relay_cli() { python3 -I -S -B "$HOME/.codex/skills/relay/scripts/relay.py" "$@"; }
```

**Enable the standard lock.** Skip this step if you plan to use the dedicated writer.

```sh
relay_cli protect on
relay_cli protect status
```

Read the original and get its current hash with `backup`. Replace `CURRENT` and the example command with your own values.

```sh
relay_cli backup -- src/Home.tsx
```

```sh
relay_cli protect run --expect src/Home.tsx CURRENT -- python3 -m entry
```

While enabled, ordinary writes, replacements and renames of locked originals fail, including in editors and terminals. Both agents use isolated Bash commands even outside Live. Native edit tools are blocked. The terminal uses `protect run --` followed by an executable and arguments. Each invocation runs in its own disposable copy, with the isolation limits below. The hook and terminal share version checks and backups.

- Repeat `--expect PATH HASH` for each affected path. The command runs in the copy and the hash is checked before publishing. Use `relay_cli restore --expect CURRENT -- src/Home.tsx VERSION` for an explicit restore.

- Run **`relay_cli protect off`** in that same worktree before moving the project, changing branches, removing hooks, editing ignore rules or deleting ContextDuet state. Protection survives process exit and Live disconnection. If interrupted, check `protect status`, use `protect off` to release recorded locks, and verify the files and backups before resuming. Keep the private lock journal under `~/.relay` intact. It records relative paths and file identities.

### Optional dedicated writer on macOS

Use this **instead of** `protect on` when another process might write during publication or restore. Start in a separate terminal at the repository root using the `relay_cli` function above. Save your work, close writers and stop existing protection first.

- Use a standalone checkout under a private parent directory you own (mode 0700). The checkout must have its own user-owned `.git` directory. Install ContextDuet outside it. macOS must allow the system helper to access that location. Check the path in the administrator prompt. No system account or permanent startup item is installed.
- Startup replaces protected files with fresh inodes and temporarily transfers ownership of them and their directories. It needs the system Python, up to 128 MiB of source files and no extended ACLs, links, special flags or reserved tool directories in the inventory. Keep the parent private throughout. Git metadata, ignored files, the parent itself and privileged or deliberately uncooperative clients are outside this protection. Do not move the checkout, change branches, stage the temporary `.relay-writer` journal or delete ContextDuet state. Ordinary Git may report different ownership until you stop.

```sh
relay_cli service start
relay_cli service status
```

Read the file, check its current hash and substitute that value for `CURRENT` in your command.

```sh
relay_cli backup -- src/Home.tsx
```

```sh
relay_cli protect run --expect src/Home.tsx CURRENT -- python3 -m entry
```

Stop the service when you finish.

```sh
relay_cli service stop
```

- A privileged supervisor handles ownership and waits for a worker confined to the checkout under a separate temporary UID. The worker receives versioned file requests on a local Unix socket. It checks each file again and atomically replaces it without letting ordinary processes write during the swap. The isolation, backup, `--expect` and `restore` commands above still apply. In a restricted Codex session, local socket access may require individual approval for the exact ContextDuet restore command. Never run the original script with elevated permissions.
- Each replacement is atomic. A batch can be interrupted partway through. Check the transaction procedure below after an interruption. If normal shutdown fails, run `relay_cli service recover` at the same root to return ownership, then check `service status`. Recovery may ask for administrator authentication. It does not rewind file contents. Use `restore` for that. Original paths regain their recorded modes and new files default to 0600.

## Pre-publication checks and project recovery

For direct edits, guard and strict hooks check reads and stale versions. New files need no prior read. Warn mode only warns. **The checks and batch recovery below apply when ContextDuet publishes from a copy.** Use worktree protection or the writer service to route edits through that path.

- If the original changes during isolation, ContextDuet compares the starting, current and proposed versions. Only independent changes merge. Overlapping conflicts and removal of recorded peer additions stop publication. Line comparisons cannot establish intent.
- ContextDuet checks Python syntax, some local dependencies and relative JavaScript-family imports. It checks changed JS syntax when Node is available. Use project tests for TypeScript types, dynamic references and other gaps.

### Register a project test

Register a trusted command for this worktree and branch with e.g. `relay_cli verify set -- python3 -m unittest discover`. Only a registered command runs as a project test. It must pass in an isolated copy within 60 seconds without network or ignored dependencies. Output is suppressed. Use `relay_cli verify status` and `relay_cli verify off` to inspect or disable it.

### Recover an interrupted batch

ContextDuet compares file state across protection startup and shutdown. Pause external edits during transitions. Replacements happen per file so intermediate states may be visible. An unfinished journal blocks new publications. Inspect `relay_cli transaction status`, then roll back with `relay_cli transaction recover`. Recovery refuses to overwrite later changes. Ownership and chat recovery are separate operations.

### Project snapshots

Run `relay_cli snapshot save`, find the saved ID with `relay_cli snapshot list` and get the current ID with `relay_cli snapshot status`. Substitute both IDs in `relay_cli snapshot restore SAVED --expect CURRENT` in the same worktree and branch. ContextDuet saves a rescue copy first. **Restore can delete eligible files added since the snapshot.** Parent folders must exist.

ContextDuet keeps eight local, unencrypted snapshots. Each supports up to 10,000 plain text files, 1 MiB per file and 64 MiB total. Exclusions include Git-ignored files, untracked hidden paths, binaries and suspected credentials. Sensitive data detection is imperfect. Recovery after power or disk loss is not guaranteed.
