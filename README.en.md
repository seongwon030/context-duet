<h1 align="center">
  <a href="https://contextduet.pages.dev/en">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="site/assets/wordmark-dark.svg">
      <img src="site/assets/wordmark-light.svg" width="330" alt="ContextDuet">
    </picture>
  </a>
</h1>

**Split the work between Codex and Claude Code. ContextDuet handles the checks and the merge.**

Codex and Claude Code work in separate Git worktrees. ContextDuet shares decisions and code excerpts between them, then runs your registered checks and merges passing changes without another prompt.

[한국어](README.md) · **English** · [Website](https://contextduet.pages.dev/en) · [User guide](docs/always.md)

[![npm](https://img.shields.io/npm/v/context-duet?color=cb3837)](https://www.npmjs.com/package/context-duet) ![macOS, Windows, Linux](https://img.shields.io/badge/macOS%20%7C%20Windows%20%7C%20Linux-252931) [![MCP Registry](https://img.shields.io/badge/MCP-Registry-5a67d8)](https://registry.modelcontextprotocol.io/?q=ContextDuet) [![MIT License](https://img.shields.io/badge/license-MIT-16856a)](LICENSE)

[Watch the 30-second demo](https://contextduet.pages.dev/media/duet-en.mp4) · [Compare with Orca and other tools](https://contextduet.pages.dev/en#tools)

## Install

Install Git, Python 3.9+, Node.js and npm. Sign in to both apps. The macOS menu bar also requires Xcode Command Line Tools.

```sh
npx context-duet@8.1.1 preview
npx context-duet@8.1.1 install
npx context-duet@8.1.1 doctor
```

Codex hooks run outside the sandbox. Review and approve the [five hooks](docs/reference.md#install). Check that `doctor` reports **5/5** for both Codex and Claude Code.

**Connect the project** once per working branch. Start in the original Git folder with at least one commit and a clean working tree. For web projects, install development dependencies in the original checkout first.

> By default, ContextDuet saves chats unencrypted in `~/.relay/` and shares chat and code excerpts with the other model. Add `--no-share` to skip enabling sharing. [Storage and privacy](docs/reference.md#storage-and-privacy)

```sh
npx context-duet@8.1.1 setup --parallel
```

**Optional** · Enable [project merge](docs/always.md#project-merge) to attempt conflict resolution and repairs, then rerun checks. This requires Live sharing and a registered check. ContextDuet may send code and requirements to Codex in up to four additional calls per task. Charges may apply.

## Start working

Open **the same original folder and branch** in both apps. Start a new chat in each and give each app a task. New chats connect automatically.

Run `npx context-duet@8.1.1 always menu` for the dashboard address. ContextDuet preserves both versions of unresolved conflicts for review there. You review and commit the final changes.

[Same-variable conflicts](docs/always.md#same-variable) · [Web preview](docs/overlay.md) · [Handoffs and MCP](docs/reference.md#manual-handoffs-and-mcp) · [Conflicts and undo](docs/duet.md) · [Compare with ContextRelay and others](docs/reference.md#how-contextduet-compares) · [Troubleshooting](docs/usage.md#troubleshooting-and-removal)
