# ContextDuet

[![MIT License](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/seongwon030/context-duet/blob/main/LICENSE)

**English** · [한국어](README.ko.md) · [Install](#install) · [Connect your chats](#connect-your-chats) · [Commands](docs/usage.md) · [File protection](docs/protection.md)

**Build in Codex, review in Claude Code, then pick up where you left off in Codex.** ContextDuet is a local plugin that shares short conversation excerpts between the two apps in the same Git worktree.

![Codex shares the Monday start rule, Claude Code spots a missing Sunday test, and Codex adds the test.](docs/assets/live-en.svg)

## How ContextDuet compares

**Use ContextDuet when you want to keep both chats open and switch between them.** Pair them with Live to share excerpts of new prompts and replies in both directions. No separate server is required.

| Related tool | How does the workflow differ? |
| --- | --- |
| [ContextRelay](https://github.com/alber70g/contextrelay#readme) | Agents use MCP and a local daemon to request work from each other and track handoffs. ContextDuet hooks deliver excerpts on the next prompt or after a tool finishes. An idle chat stays idle. |
| [OpenAI Codex plugin](https://github.com/openai/codex-plugin-cc#readme) | Delegate work to Codex from inside Claude Code. With ContextDuet, you prompt each app directly and pick up the other app's findings. |
| [session-handoff](https://github.com/yuzushi-dev/session-handoff#readme) | Start a new session with a handoff or migrate supported chat history. ContextDuet Live keeps both sessions open and shares excerpts from the time you connect. |
| [CoordKit](https://github.com/angantakpe/coordkit#readme) | Coordinate agents with conflict warnings by default and optional blocking. ContextDuet Live blocks stale edits by default if a file changes after an agent reads it. |
| [seCall](https://github.com/hang-in/seCall#readme) | Search past chats and organize them into a local wiki. ContextDuet passes recent decisions to the other chat and works independently of seCall. |

Use seCall to find **why you chose Monday last month**. Use ContextDuet to ask the other app to **test the Monday rule you just agreed on**.

## Install

> Already using Relay? Keep using `$relay` and `/relay`. After upgrading from 4.2.2 or earlier, [select previous handoffs to import](docs/usage.md#manage-saved-history) and reconnect Live. Backups stay in place.

You'll need Git, Python 3.9+, and the Codex and Claude Code CLIs under the same macOS account.

**1. Preview the changes in a terminal.** Sign in to both apps first. Preview leaves your settings untouched. Install creates missing `~/.codex/hooks.json` and `~/.claude/settings.json` files and keeps existing settings.

```sh
npx context-duet@4.3.0 preview
```

**2. Review the [installer](install.py) and [hook code](relay/scripts/autosave.py), then install.**

```sh
npx context-duet@4.3.0 install
```

**MCP only** · Start `npx -y context-duet@4.3.0 mcp` over stdio from the Git worktree. Find [ContextDuet in the official MCP Registry](https://registry.modelcontextprotocol.io/?q=ContextDuet) under `io.github.seongwon030/contextduet`. This exposes three manual handoff tools for Codex without installing skills or hooks. Skip this if you already registered the server during setup.

<details>
<summary>Install with Git without npm</summary>

```sh
git clone https://github.com/seongwon030/context-duet.git
cd context-duet
python3 install.py preview
```

Review the files, then run `python3 install.py install` in the same directory.

</details>

**3. Review the Codex hooks together.** Check the installation path and the five entries below. Enter `y` to approve them. These hooks run outside the Codex sandbox. The default is no. Other hooks keep their existing trust settings.

**4. For desktop handoffs**, enter `y` at the second prompt to register the local `contextduet` MCP server once. Open fresh chats in both apps in the same Git worktree. If you skipped this step, run `npx context-duet@4.3.0 mcp-install`.

To approve later, run `npx context-duet@4.3.0 trust`. Check the installation with `npx context-duet@4.3.0 doctor`. If your Codex version cannot check the hooks automatically, open `/hooks` and review only the five entries for this installation’s `relay/scripts/autosave.py`.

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

## Connect your chats

Open **the same folder and branch of your project** in both apps. Automatic pairing is off by default.

> [!IMPORTANT]
> Automatic pairing includes future chats. Excerpts become part of the other AI service's input. To share only between two specific chats, [pair them by name](docs/usage.md#pair-two-specific-chats).

Enable pairing **once in either chat**. In Claude Code, use `/relay live auto on`. In Codex, enter the following on its own line.

```text
$relay live auto on
```

Check that ContextDuet reports automatic pairing is on. Try these prompts in order, waiting for each app to finish before switching.

| Step | Chat | Example prompt |
| --- | --- | --- |
| 1 | Codex | Add a weekly chart. Start each week on Monday and keep the storage format unchanged. |
| 2 | Claude Code | Review the new chart. Are we missing any tests around the start of a new week? |
| 3 | Codex | Add the tests the review identified. |

Each app gets new excerpts on its next prompt or after a tool finishes. ContextDuet doesn't wake an idle app.

Each branch pairs one chat per app. If the previous chat is still working, ContextDuet waits. Send another prompt after it finishes to try again.

## Common commands

**Manual handoff** · After MCP setup, open Codex normally and type `$relay send weekly`. In Claude Code, use `/relay resume weekly` and then `/relay send weekly`. Back in the Codex app, type `$relay resume weekly` to read the new revision.

Enter one line at a time in chat. Start with `$relay` in Codex or `/relay` in Claude Code and add the command below. For example, save with `$relay send weekly` in Codex, then open it with `/relay resume weekly` in Claude Code.

| Goal | Command |
| --- | --- |
| Check automatic pairing | `live auto status` |
| Turn off project pairing | `live auto off` |
| Save decisions and next steps | `send weekly` |
| Read the saved handoff | `resume weekly` |
| Find an interrupted chat | `recover --list` |

`resume` and `recover` bring back context. To roll back a file, use [file backups and restore](docs/protection.md#file-backups-and-restore).

## When both apps edit the same file

Live uses **guard** by default. If one app reads a file and the other changes it, ContextDuet blocks the stale edit. Read the entire file again and apply just the intended change, keeping the other app's work.

![Codex reads a file, Claude Code switches the start day to Monday, and ContextDuet blocks the stale edit. Codex reads again and keeps Monday.](docs/assets/guard-en.gif)

This is an illustrated example. Codex can refresh its view with a standalone `cat path/to/file` command. Claude Code can use a full `Read`.

Default hooks can't stop external terminal writes or guarantee that a new edit preserves the other app's intent. [Compare protection modes](docs/protection.md), including shell isolation and the optional macOS writer service.

## Storage and privacy

ContextDuet stores unencrypted data under `~/.relay/`. Once you use ContextDuet in a worktree, autosave may include **unpaired chats** there. Keep sensitive information out of your prompts.

- [Pairing vs. autosave, retention and hook removal](docs/usage.md)
- [Edit protection, backups and project snapshots](docs/protection.md)
- [Troubleshooting](docs/usage.md#troubleshooting-and-removal)

## License

ContextDuet is available under the [MIT License](https://github.com/seongwon030/context-duet/blob/main/LICENSE). Include the copyright and permission notices in all copies or substantial portions of the software.
