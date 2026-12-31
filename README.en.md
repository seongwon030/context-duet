# ContextDuet

**Give Codex and Claude Code separate tasks in one Git project.** Each app edits its own Git worktree. ContextDuet shares decisions and code excerpts as they work, then checks the combined changes and applies them to your original checkout.

[한국어](README.md) · **English** · [User guide](docs/always.md)

[![npm](https://img.shields.io/npm/v/context-duet?color=cb3837)](https://www.npmjs.com/package/context-duet) ![macOS, Windows, Linux](https://img.shields.io/badge/macOS%20%7C%20Windows%20%7C%20Linux-252931) [![MCP Registry](https://img.shields.io/badge/MCP-Registry-5a67d8)](https://registry.modelcontextprotocol.io/?q=ContextDuet) [![MIT License](https://img.shields.io/badge/license-MIT-16856a)](LICENSE)

![Codex adds shipping and Claude Code adds discounts. The dashboard shows the merged calculation.](docs/assets/dashboard-en.gif)

*Checkout demo on the 5.3.2 dashboard with English captions.*

## Install

Install Git, Python 3.9+, Node.js and npm. Sign in to both apps. The macOS menu bar also requires Xcode Command Line Tools.

```sh
npx context-duet@7.0.2 preview
npx context-duet@7.0.2 install
npx context-duet@7.0.2 doctor
```

Codex hooks run outside the sandbox. Review and approve the [five hooks](docs/reference.md#install). Check that `doctor` reports **5/5** for both Codex and Claude Code.

**Connect the project** once per working branch. Start in the original Git folder with at least one commit and a clean working tree. For web projects, install development dependencies in the original checkout first.

> By default, ContextDuet saves chats unencrypted in `~/.relay/` and shares chat and code excerpts with the other model. Add `--no-share` to skip enabling sharing. [Storage and privacy](docs/reference.md#storage-and-privacy)

```sh
npx context-duet@7.0.2 setup --parallel
```

## Start working

Open **the same original folder and branch** in both apps. Start a new chat in each and give each app a task. New chats connect automatically.

| App | Example prompt |
| --- | --- |
| Codex | Show the shipping fee and final total on the checkout page. |
| Claude Code | Apply the member discount in the orders API and document the response fields in `NOTES.md`. |

When Claude Code records the new field name `amountKRW` in `NOTES.md`, Codex can pick it up on the next prompt or after a tool call and update the checkout page.

Run `npx context-duet@7.0.2 always menu` to find the dashboard. When both apps finish, changes that pass checks merge automatically. **You decide when to commit.** Resolve conflicts on the dashboard and [register project tests](docs/reference.md#register-a-project-test) before editing if you want them to run.

[Web preview](docs/overlay.md) · [Handoffs and MCP](docs/reference.md#manual-handoffs-and-mcp) · [Conflicts and undo](docs/duet.md) · [Compare with ContextRelay and others](docs/reference.md#how-contextduet-compares) · [Troubleshooting](docs/usage.md#troubleshooting-and-removal)
