# ContextDuet

**English** · [한국어](README.ko.md) · [Install](#install) · [Parallel editing](#parallel-editing) · [Experiment](#five-tasks-three-workflows) · [Commands](docs/usage.md) · [MIT](LICENSE)

**Run Codex and Claude Code side by side in one Git project on macOS.** Give each app a task in its own chat. ContextDuet keeps edits in separate worktrees, shares decisions through hooks and checks the combined changes before updating your original checkout.

![Codex adds shipping and Claude Code adds discounts to billing.py. The dashboard shows the combined diff, a passing test and an undo button.](docs/assets/dashboard-en.gif)

*The 5.3.0 dashboard replaying the billing edits from our [experiment](#five-tasks-three-workflows). The interface is in Korean. English captions explain each step.*

## Install

Use the same macOS account for both apps. Install Git, Python 3.9+, Node.js with npm, the Codex and Claude Code CLIs, and Xcode Command Line Tools for Swift. Sign in to both apps.

1. Preview the [installer](install.py) changes and review the [hooks](relay/scripts/autosave.py). Then install from a terminal.

   ```sh
   npx context-duet@5.3.1 preview
   npx context-duet@5.3.1 install
   ```

2. Review the five Codex hooks before accepting the first prompt. **They run outside the Codex sandbox.** The second prompt is optional and registers MCP for [manual desktop handoffs](#manual-handoffs).
3. Check the installation. Look for five trusted Codex hooks and five registered Claude Code hooks. To approve later, run `npx context-duet@5.3.1 trust` or review the ContextDuet entries in Codex `/hooks`.

   ```sh
   npx context-duet@5.3.1 doctor
   ```

<details>
<summary>Which five hooks should I see?</summary>

| Hook | Purpose |
| --- | --- |
| `UserPromptSubmit` | Handle pairing commands and deliver new excerpts |
| `PreToolUse` · edits | Check whether the agent read the file and whether it changed since |
| `PreToolUse` · `^Bash$` | Inspect shell writes and route commands to isolation |
| `PostToolUse` | Record reads and edits and deliver new excerpts |
| `Stop` | Save an excerpt of the completed reply |

</details>

<details>
<summary>Install with Git without npm</summary>

```sh
git clone https://github.com/seongwon030/context-duet.git
cd context-duet
python3 install.py preview
```

Review the files, then run `python3 install.py install` in the same directory.

</details>

> Already using Relay? Keep using `$relay` and `/relay`. After upgrading from 4.2.2 or earlier, [select previous handoffs to import](docs/usage.md#manage-saved-history) and reconnect Live. Backups stay in place.

## Parallel editing

From the root of a trusted, **clean Git checkout on a branch**, run once per project. Setup adds a macOS login item and menu bar app.

> [!IMPORTANT]
> Setup enables autosave and sharing on the enrolled checkout and branch, including future conversations. Excerpts of prompts, replies and changed code may reach the other model provider. Add `--no-share` to the command below to skip enabling sharing. Existing Live settings stay in place.

```sh
npx context-duet@5.3.1 setup --parallel
```

**Before starting either task**, register your project check in the original checkout. This example uses Python’s unittest discovery. Only register trusted commands.

```sh
python3 -I -S -B ~/.codex/skills/relay/scripts/relay.py verify set -- python3 -B -m unittest
```

Open the **same original folder** in fresh chats in both apps. Hooks direct each app to its own working folder. Give the two apps separate prompts, for example in a project with a `payable()` function.

| Chat | What to ask |
| --- | --- |
| Codex | Add shipping to `billing.py`. Use the original price to decide whether shipping is free. |
| Claude Code | In `billing.py`’s `payable()` function, apply the member discount and coupon to the merchandise only. |

![Two worktrees exchange decisions and submit a combined candidate. Passing checks allow an update. A conflict or failed check keeps both versions for review.](docs/assets/parallel-en.svg)

- **While editing**, use the menu bar to see each app’s files, diffs and recent activity. Updates arrive on the next prompt or after a tool call. Delivery, an optional acknowledgment and adoption in code are separate. An idle app stays idle.
- **Just before a turn ends**, an unseen decision document, API contract or failure report can trigger one more pass. Missing acknowledgments alone never trigger a retry.
- **When both apps finish editing**, ContextDuet validates the combined changes. Ordinary merges can proceed without a registered project test. Combining conflicting edits inside one Python function requires a passing registered test and a supported pattern, such as a transformed price plus an independent shipping charge based on the original price.
- **After a successful merge**, review the uncommitted changes in the original checkout. Commit them yourself or undo from the dashboard. Ambiguous conflicts and failed checks leave both worktrees available for review.

Run `npx context-duet@5.3.1 always status` to check enrollment or `npx context-duet@5.3.1 always off` to disconnect. [Read a peer’s changes and manage the menu bar](docs/always.md) · [Review conflicts and undo](docs/duet.md)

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

## Other ways to work

| Goal | Start here |
| --- | --- |
| See who is editing each part of a website | [Live Overlay](docs/overlay.md) for Chromium or React with Vite or Next.js. Switch between the original, each worktree and the merged view. |
| Split one goal between both CLIs | Run `npx context-duet@5.3.1 duet booking` and open the private local URL. [Direct and automatic sessions](docs/duet.md) |
| Edit one shared checkout | Choose `setup` without `--parallel` on a fresh project. [Shared mode](docs/always.md) applies edits directly. |
| Share context between two existing chats | Use [named Live pairing](docs/usage.md#pair-two-specific-chats), or enable `$relay live auto on` in Codex or `/relay live auto on` in Claude Code for future chats on this checkout and branch. |

## Manual handoffs

After MCP registration, open Codex normally. Send `$relay send weekly`, then use `/relay resume weekly` and `/relay send weekly` in Claude Code. Back in Codex, run `$relay resume weekly`. If you skipped registration, use `npx context-duet@5.3.1 mcp-install` and open a fresh chat.

**MCP only** · From the Git worktree, start `npx -y context-duet@5.3.1 mcp` over stdio. [ContextDuet in the official MCP Registry](https://registry.modelcontextprotocol.io/?q=ContextDuet) provides three manual handoff tools. This option installs no hooks or menu bar.

![Codex and Claude Code hand off a weekly chart and its missing Sunday test.](docs/assets/live-en.svg)

### Chat commands

Prefix each command with `$relay` in Codex or `/relay` in Claude Code.

| Goal | Command |
| --- | --- |
| Check automatic pairing | `live auto status` |
| Turn off project pairing | `live auto off` |
| Save decisions and next steps | `send weekly` |
| Read the saved handoff | `resume weekly` |
| Find an interrupted chat | `recover --list` |

`resume` and `recover` bring back context. To roll back a file, use [file backups and restore](docs/protection.md#file-backups-and-restore).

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

## Storage and privacy

ContextDuet stores unencrypted data under `~/.relay/`. Once you use ContextDuet in a worktree, autosave may include **unpaired chats** there. Keep sensitive information out of your prompts.

- [Pairing vs. autosave, retention and hook removal](docs/usage.md)
- [Edit protection, backups and project snapshots](docs/protection.md)
- [Troubleshooting](docs/usage.md#troubleshooting-and-removal)

## License

ContextDuet is available under the [MIT License](https://github.com/seongwon030/context-duet/blob/main/LICENSE). Include the copyright and permission notices in all copies or substantial portions of the software.
