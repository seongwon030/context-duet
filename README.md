# Relay

**English** · [한국어](README.ko.md) · [Install](#install) · [Connect your chats](#connect-your-chats) · [Commands](docs/usage.md) · [File protection](docs/protection.md)

**Build in Codex, review in Claude Code, then pick up where you left off in Codex.** Relay is a local plugin that shares short conversation excerpts between the two apps in the same Git worktree.

![Codex shares the Monday start rule, Claude Code spots a missing Sunday test, and Codex adds the test.](docs/assets/live-en.svg)

Both apps can read the files. Relay carries over **why you made a change and what still needs work**. You don't need a separate server or a seCall account.

## Install

You'll need Git, Python 3.9+, and the Codex and Claude Code CLIs under the same macOS account.

**1. Preview the changes in a terminal.** Set up both apps first. Check for `~/.codex/hooks.json` and `~/.claude/settings.json`. If either file is missing, create it with `{}` as its contents. Keep existing settings intact.

```sh
git clone https://github.com/seongwon030/relay.git
cd relay
python3 install.py preview
```

**2. Review the [installer](install.py) and [hook code](relay/scripts/autosave.py), then install.**

```sh
python3 install.py install
```

**3. Reopen both apps and check the hooks.** In Codex, open `/hooks`. Review and trust only the five entries that run `relay/scripts/autosave.py` from your installation. Make sure Claude Code has hooks enabled too.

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

Check that Relay reports automatic pairing is on. Try these prompts in order, waiting for each app to finish before switching.

| Step | Chat | Example prompt |
| --- | --- | --- |
| 1 | Codex | Add a weekly chart. Start each week on Monday and keep the storage format unchanged. |
| 2 | Claude Code | Review the new chart. Are we missing any tests around the start of a new week? |
| 3 | Codex | Add the tests the review identified. |

Each app gets new excerpts on its next prompt or after a tool finishes. Relay doesn't wake an idle app.

Each branch pairs one chat per app. If the previous chat is still working, Relay waits. Send another prompt after it finishes to try again.

## Common commands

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

Live uses **guard** by default. If one app reads a file and the other changes it, Relay blocks the stale edit. Read the entire file again and apply just the intended change, keeping the other app's work.

<details>
<summary>GIF example · What if Codex tries to overwrite Claude Code's edit?</summary>

![Codex reads a file, Claude Code switches the start day to Monday, and Relay blocks the stale edit. Codex reads again and keeps Monday.](docs/assets/guard-en.gif)

This is an illustrated example. Codex can refresh its view with a standalone `cat path/to/file` command. Claude Code can use a full `Read`.

</details>

Default hooks can't stop external terminal writes or guarantee that a new edit preserves the other app's intent. [Compare protection modes](docs/protection.md), including shell isolation and the optional macOS writer service.

## Storage and privacy

Relay stores unencrypted data under `~/.relay/`. Once you use Relay in a worktree, autosave may include **unpaired chats** there. Keep sensitive information out of your prompts.

- [Pairing vs. autosave, retention and hook removal](docs/usage.md)
- [Edit protection, backups and project snapshots](docs/protection.md)
- [Troubleshooting](docs/usage.md#troubleshooting-and-removal)
