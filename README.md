# ContextDuet

**Give Codex and Claude Code separate tasks in one Git project on macOS, Windows or Linux.** Each app can pick up decisions the other makes as they work.

Open the same folder in both apps. In parallel mode, ContextDuet gives each app its own Git worktree, checks their combined changes, then applies them to your original checkout.

<div align="center">

[![npm](https://img.shields.io/npm/v/context-duet?color=cb3837)](https://www.npmjs.com/package/context-duet)
![macOS, Windows, Linux](https://img.shields.io/badge/macOS%20%7C%20Windows%20%7C%20Linux-252931)
[![MCP Registry](https://img.shields.io/badge/MCP-Registry-5a67d8)](https://registry.modelcontextprotocol.io/?q=ContextDuet)
[![MIT License](https://img.shields.io/badge/license-MIT-16856a)](LICENSE)

**English** · [한국어](README.ko.md) · [Quick start](#quick-start) · [User guide](docs/usage.md)

</div>

![Codex adds shipping and Claude Code adds a discount. The dashboard shows the combined calculation and the test result.](docs/assets/dashboard-en.gif)

*The 5.3.2 dashboard replaying the [billing experiment](#five-tasks-three-workflows). The interface is in Korean with English captions.*

**Web merges** · If Codex adds a test ID and Claude adds an accessible name to the same button, ContextDuet checks both changes together. If they set the return window to 14 and 30 days, the existing value stays in place. Pick a side or edit the disputed region on the [dashboard](docs/duet.md) to run the checks again.

## Contents

- [Why ContextDuet](#why-contextduet) · [Features](#features)
- [Quick start](#quick-start) · [Live dashboard](#live-dashboard)
- [Manual handoffs and MCP](#manual-handoffs-and-mcp) · [Stale edits in a shared folder](#stale-edits-in-a-shared-folder)
- [How ContextDuet compares](#how-contextduet-compares) · [Experiment](#five-tasks-three-workflows)
- [Commands](#commands) · [Storage and privacy](#storage-and-privacy) · [Release notes](#release-notes)

---

## Why ContextDuet

Codex builds a signup button while Claude Code updates the API. At exactly 6 p.m. the server stops accepting applications, but the button still lets people apply. Git merges the two files cleanly.

Both apps need the same rule. **Applications close at 6 p.m. sharp.** When one app records that decision in `NOTES.md`, ContextDuet passes the added lines to the other chat. Register a test for the cutoff and ContextDuet can check both changes together before they reach the original checkout.

## Features

| What you want to do | Where to start |
| --- | --- |
| Work in both apps at once | Set up [parallel mode](#quick-start) once. New chats on the same checkout and branch connect automatically. |
| Share decisions as they change | [Live](docs/always.md) delivers excerpts of prompts, replies and code changes. A final check catches decisions that arrive just before a turn ends. |
| See who is editing what | Compare diffs on the [dashboard](#live-dashboard). The [web overlay](docs/overlay.md) shows work areas and lets you switch previews. |
| Split one goal between two CLIs | Use [Duet](docs/duet.md) to assign roles and start both agents. |
| Switch apps halfway through a task | Save decisions and next steps in a [named handoff](#manual-handoffs-and-mcp) and resume it in the other app. |

## Quick start

### Install

Install Git, Python 3.9+, Node.js and npm under one user account. Sign in to Codex and Claude Code. Basic collaboration works on native Windows without WSL. The Mac menu bar requires Xcode Command Line Tools.

| OS | Project status | Isolation for registered tests and scripts |
| --- | --- | --- |
| macOS | Menu bar and local status page | sandbox-exec |
| Windows | Per-user login service and local status page | Docker Desktop with Linux containers |
| Linux | XDG autostart and local status page | Bubblewrap, or Docker when absent |

For Docker, run `docker pull node:20` on the local engine first. Check isolation with `doctor`. A required check that cannot run in isolation holds the merge. The optional `protect` file locks and dedicated writer for external writes are macOS-only.

> **7.0 test branch** · The npm examples below apply after publication. To try the branch now, build from Git below and replace `npx context-duet@7.0.0` with `node "/absolute/path/to/context-duet/cli.cjs"`.

```sh
npx context-duet@7.0.0 preview
npx context-duet@7.0.0 install
```

1. Review the [installer](install.py) and [hooks](relay/scripts/autosave.py). **Codex hooks run outside the sandbox.** Approve the five ContextDuet hooks in your terminal.
2. For manual handoffs in Codex desktop, accept the MCP registration prompt. You can skip it for parallel editing.
3. Run `npx context-duet@7.0.0 doctor`. Look for five trusted Codex hooks and five registered Claude Code hooks. To approve pending hooks, run `npx context-duet@7.0.0 trust`.

<details>
<summary>Which five hooks should I see?</summary>

| Hook | Purpose |
| --- | --- |
| `UserPromptSubmit` | Handle pairing commands and deliver new excerpts |
| `PreToolUse` · edits | Check whether the agent read the file and whether it changed since |
| `PreToolUse` · Bash · Windows PowerShell | Inspect shell writes and route commands to isolation |
| `PostToolUse` | Record reads and edits and deliver new excerpts |
| `Stop` | Check for late decisions and save a final reply excerpt |

</details>

<details>
<summary>Build from a Git checkout</summary>

```sh
git clone --branch test/7.0-portable https://github.com/seongwon030/context-duet.git
cd context-duet
npm ci
npm run build
node cli.cjs preview
```

Review the files, then run `node cli.cjs install` in the same directory.

</details>

> Already using Relay? Keep using `$relay` and `/relay`. After upgrading from 4.2.2 or earlier, [select previous handoffs to import](docs/usage.md#manage-saved-history) and reconnect Live. Backups stay in place.

### Connect a project

In the original folder of a trusted Git project, switch to a branch with at least one commit. Start with a clean working tree, including untracked files.

> [!IMPORTANT]
> Setup enables autosave and Live sharing by default. Future chats on this checkout and branch can connect too. The other model provider may process excerpts of prompts, replies and code. Add `--no-share` to skip enabling sharing. Existing Live settings stay in place.

```sh
npx context-duet@7.0.0 setup --parallel
```

Setup starts the service and registers it for your next desktop login. To let both apps edit the original checkout directly, choose [shared mode](docs/always.md) by omitting `--parallel` during setup.

### Register a project test

Before either app starts editing, register a trusted test command in the original checkout. For example, in a Python project using unittest, run the following command.

```sh
python3 -I -S -B ~/.codex/skills/relay/scripts/relay.py verify set -- python3 -B -m unittest
```

With only a final check, ContextDuet waits for conflict resolution and checks the complete batch. To publish independent files early, register a regression check that can run before the new feature is complete.

```sh
python3 -I -S -B ~/.codex/skills/relay/scripts/relay.py verify set-partial -- python3 -B -m unittest tests.test_regression
```

The final check still runs on the combined result. If a failure cannot be attributed to a file, publication pauses and the candidates remain available for retry. Use `verify off-partial` to remove just the regression check. Register it again after replacing the final command with `verify set`.

Ordinary merges can proceed without a registered project test. To combine **overlapping edits in one Python function**, ContextDuet requires a supported pair of independent calculations and a passing registered test.

### Give each app a task

Open the **same original folder** in both apps and start fresh chats. Suppose your checkout has a `billing.py` file with a `payable()` function. Try these prompts.

| App | Prompt |
| --- | --- |
| Codex | Add shipping to `payable()`. Charge 350 if the original price is below 5,000. Otherwise shipping is free. |
| Claude Code | In `payable()`, give members 12% off the merchandise, then subtract the coupon. Keep shipping out of the discount. |

Hooks direct each app to its own working folder. You can start the next chat without typing another pairing command.

![Separate worktrees share decisions. Combined edits reach the original only after checks pass.](docs/assets/parallel-en.svg)

## Live dashboard

Run `npx context-duet@7.0.0 always menu` and open the private local URL. On macOS you can also select your project in the menu bar and click **대시보드 열기** (Open dashboard).

- **전달** counts batches delivered to an app. **응답 표식** counts optional markers the app returned in its replies. Zero markers can still mean the work is complete.
- Expand **병합 후보** (merge candidate) to compare the combined code with each app’s edits. After a successful update, the file row reads **원본 반영 완료** (applied).
- Changes remain uncommitted. Review and commit them or click **원본 되돌리기** (undo). If a check fails or a conflict needs a decision, both worktrees stay available for review.

A review-only turn can count when both apps finish normally and the files match the recorded revisions. See [merge requirements](docs/always.md) and [web previews](docs/overlay.md).

## Manual handoffs and MCP

When you work in one app at a time, give the task a name. If you skipped MCP registration for Codex desktop, run `npx context-duet@7.0.0 mcp-install` and open a new chat.

| Step | Chat | Command |
| --- | --- | --- |
| Save the weekly chart work | Codex | `$relay send weekly` |
| Pick it up and add tests | Claude Code | `/relay resume weekly` |
| Save the test results and next steps | Claude Code | `/relay send weekly` |
| Read the latest handoff | Codex | `$relay resume weekly` |

![Codex and Claude Code pass a weekly chart and its missing Sunday test back and forth.](docs/assets/live-en.svg)

The [official MCP Registry entry](https://registry.modelcontextprotocol.io/?q=ContextDuet) exposes `send`, `list` and `resume`. For MCP alone, use `npx -y context-duet@7.0.0 mcp` as a stdio command from your Git worktree. This installs no hooks or menu bar app.

## Stale edits in a shared folder

Live uses **guard** by default. If one app reads a file and the other changes it, ContextDuet blocks the stale edit. Read the entire file again and apply just the intended change, keeping the other app's work.

![Codex reads a file, Claude Code switches the start day to Monday, and ContextDuet blocks the stale edit. Codex reads again and keeps Monday.](docs/assets/guard-en.gif)

This is an illustrated example. Codex can refresh its view with a standalone `cat path/to/file` command. Claude Code can use a full `Read`.

Default hooks can't stop external terminal writes or guarantee that a new edit preserves the other app's intent. [Compare protection modes](docs/protection.md), including shell isolation and the optional macOS writer service.

## How ContextDuet compares

| Related tool | How does the workflow differ? |
| --- | --- |
| [ContextRelay](https://github.com/alber70g/contextrelay#readme) | Agents use MCP and a local daemon to request work from each other and track handoffs. ContextDuet hooks deliver excerpts on the next prompt or after a tool finishes. An idle chat stays idle. |
| [OpenAI Codex plugin](https://github.com/openai/codex-plugin-cc#readme) | Delegate work to Codex from inside Claude Code. With ContextDuet, you prompt each app directly and pick up the other app's findings. |
| [session-handoff](https://github.com/yuzushi-dev/session-handoff#readme) | Start a new session with a handoff or migrate supported chat history. ContextDuet Live keeps both sessions open and shares excerpts from the time you connect. |
| [CoordKit](https://github.com/angantakpe/coordkit#readme) | Coordinate agents with conflict warnings by default and optional blocking. ContextDuet Live blocks stale edits by default if a file changes after an agent reads it. |
| [seCall](https://github.com/hang-in/seCall#readme) | Search past chats and organize them into a local wiki. ContextDuet passes recent decisions to the other chat and works independently of seCall. |

## Five tasks, three workflows

We ran five synthetic project tasks with Codex desktop and Claude Code CLI on macOS. Each row used the same starting commit, role prompts and checks across all three workflows. Each cell shows additional checks passed out of six.

| Task | Shared folder + Git/MD | Git worktrees + MD | ContextDuet 5.3 |
| --- | ---: | ---: | ---: |
| Switch API response fields mid-task | 6/6 | 3/6 | 6/6 |
| Edit the same billing function | 6/6 | Conflict | 6/6 |
| Avoid a failed keying strategy | 6/6 | 6/6 | 6/6 |
| Align server and UI at a deadline | 6/6 | 4/6 | 6/6 |
| Split six queue and UI changes | 6/6 | 6/6 | 6/6 |
| **Tasks completed** | **5/5** | **2/5** | **5/5** |
| Median time to both replies | 26.5 s | 78.7 s | 30.0 s |

**The shared folder worked well here.** Choose parallel mode when you want separate edits and a chance to catch integration failures before they reach the original. In the deadline task, Git merged two different files cleanly even though the button still accepted applications at the instant the server closed.

<details>
<summary>How we scored the 15 runs</summary>

One run per task and workflow, using fresh delegated Codex app chats and fresh Claude Code CLI sessions. Codex handled the client, Claude the server. Plain worktrees started with the same notes and had no mid-task sync or intermediate commits. A conflict had no combined score. Completion required the integration check, all six extra checks and both agents’ notes. Parallel mode also had to apply the result automatically. The last row tests functionality. We observed dashboard activity separately. Timing excludes setup, merging and grading. These single runs cannot establish a general success rate or speed advantage.

</details>

## Commands

| Where | Command | Purpose |
| --- | --- | --- |
| Terminal | `npx context-duet@7.0.0 always status` | Check project enrollment |
| Terminal | `npx context-duet@7.0.0 always off` | Disconnect this project |
| Terminal | `npx context-duet@7.0.0 duet booking` | Start a session with one goal for both CLIs |
| Codex / Claude Code | `$relay live on weekly` / `/relay live on weekly` | [Pair two specific chats](docs/usage.md#pair-two-specific-chats) |
| Codex / Claude Code | `$relay recover --list` / `/relay recover --list` | Find an interrupted chat |

## Storage and privacy

ContextDuet stores unencrypted data under `~/.relay/`. Once you use ContextDuet in a worktree, autosave may include **unpaired chats** there. Keep sensitive information out of your prompts.

- [Pairing vs. autosave, retention and hook removal](docs/usage.md)
- [Edit protection, backups and project snapshots](docs/protection.md)
- [Troubleshooting](docs/usage.md#troubleshooting-and-removal)

## Release notes

- **7.0.0** · Add Windows and Linux collaboration and separate platform-specific protection and isolation.
- **6.1.0** · Separate partial and final checks and retain unrelated merge candidates on failure.
- **6.0.0** · Merge web files by structure, check types, apply independent changes early and resolve conflicts by region.
- **5.3.2** · The dashboard separates delivery counts from response markers. File rows and expanded diffs reflect a completed merge or undo.
- **5.3.1** · In parallel mode with sharing enabled, an unseen decision document, API contract or failure report can trigger one more pass just before a turn ends. Completed chats stay idle.
- **5.3.0** · Apps share decisions and code across worktrees. ContextDuet can combine supported Python calculations after a project test passes.

## License

ContextDuet is available under the [MIT License](https://github.com/seongwon030/context-duet/blob/main/LICENSE). Include the copyright and permission notices in all copies or substantial portions of the software.
