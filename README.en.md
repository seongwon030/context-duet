<h1 align="center">
  <a href="https://seongwon030.github.io/context-duet/en.html">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="site/assets/wordmark-dark.svg">
      <img src="site/assets/wordmark-light.svg" width="330" alt="ContextDuet">
    </picture>
  </a>
</h1>

**Codex and Claude Code. One shared project.** Each agent edits its own Git worktree. ContextDuet shares decisions and code excerpts between them, then automatically merges changes that pass your checks.

[한국어](README.md) · **English** · [Website](https://seongwon030.github.io/context-duet/en.html) · [User guide](docs/always.md)

[![npm](https://img.shields.io/npm/v/context-duet?color=cb3837)](https://www.npmjs.com/package/context-duet) ![macOS, Windows, Linux](https://img.shields.io/badge/macOS%20%7C%20Windows%20%7C%20Linux-252931) [![MCP Registry](https://img.shields.io/badge/MCP-Registry-5a67d8)](https://registry.modelcontextprotocol.io/?q=ContextDuet) [![MIT License](https://img.shields.io/badge/license-MIT-16856a)](LICENSE)

[![Codex and Claude Code share shipping and coupon thresholds and merge both edits to the same file](site/assets/demo-en.gif)](https://seongwon030.github.io/context-duet/media/duet-en.mp4)

**[▶ Watch the 30-second demo](https://seongwon030.github.io/context-duet/media/duet-en.mp4)** · A silent animation based on a 7.0.2 checkout run.

## How does ContextDuet compare with Orca?

Both let agents work in parallel in separate Git worktrees.

- **[Orca](https://orca.dev/docs)** runs multiple agents in one IDE and lets you compare their changes. For example, you can ask Codex to review and merge Claude’s work.
- **ContextDuet** connects your existing Codex and Claude Code sessions through hooks that automatically share decisions and code excerpts as you work. Enable [project merge](docs/always.md#project-merge) to resolve conflicts across files and try up to two repairs if a registered check fails. Ambiguous conflicts stay open for review.

## Install

Install Git, Python 3.9+, Node.js and npm. Sign in to both apps. The macOS menu bar also requires Xcode Command Line Tools.

```sh
npx context-duet@8.0.0 preview
npx context-duet@8.0.0 install
npx context-duet@8.0.0 doctor
```

Codex hooks run outside the sandbox. Review and approve the [five hooks](docs/reference.md#install). Check that `doctor` reports **5/5** for both Codex and Claude Code.

**Connect the project** once per working branch. Start in the original Git folder with at least one commit and a clean working tree. For web projects, install development dependencies in the original checkout first.

> By default, ContextDuet saves chats unencrypted in `~/.relay/` and shares chat and code excerpts with the other model. Add `--no-share` to skip enabling sharing. [Storage and privacy](docs/reference.md#storage-and-privacy)

```sh
npx context-duet@8.0.0 setup --parallel
```

For separate calculations in the same function, opt into [Codex conflict resolution](docs/always.md#resolve-conflicts-inside-a-function). Your project check must pass before publication.

## Start working

Open **the same original folder and branch** in both apps. Start a new chat in each and give each app a task. New chats connect automatically.

| App | Example prompt |
| --- | --- |
| Codex | Show the shipping fee and final total on the checkout page. |
| Claude Code | Apply the member discount in the orders API and document the response fields in `NOTES.md`. |

When Claude Code records the new field name `amountKRW` in `NOTES.md`, Codex can pick it up on the next prompt or after a tool call and update the checkout page.

Run `npx context-duet@8.0.0 always menu` to find the dashboard. When both apps finish, changes that pass checks merge automatically. **You decide when to commit.** Resolve conflicts on the dashboard and [register project tests](docs/reference.md#register-a-project-test) before editing if you want them to run.

[Same-variable conflicts](docs/always.md#same-variable) · [Web preview](docs/overlay.md) · [Handoffs and MCP](docs/reference.md#manual-handoffs-and-mcp) · [Conflicts and undo](docs/duet.md) · [Compare with ContextRelay and others](docs/reference.md#how-contextduet-compares) · [Troubleshooting](docs/usage.md#troubleshooting-and-removal)
