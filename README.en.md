<h1 align="center">
  <a href="https://seongwon030.github.io/context-duet/en.html">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="site/assets/wordmark-dark.svg">
      <img src="site/assets/wordmark-light.svg" width="330" alt="ContextDuet">
    </picture>
  </a>
</h1>

**Give Codex and Claude Code a task each. ContextDuet merges their work.**

Keep using both apps. Each edits a separate Git worktree and receives decisions and code excerpts from the other. When both finish, ContextDuet runs checks and applies the changes that pass to your original checkout.

[한국어](README.md) · **English** · [Website](https://seongwon030.github.io/context-duet/en.html) · [User guide](docs/always.md)

[![npm](https://img.shields.io/npm/v/context-duet?color=cb3837)](https://www.npmjs.com/package/context-duet) ![macOS, Windows, Linux](https://img.shields.io/badge/macOS%20%7C%20Windows%20%7C%20Linux-252931) [![MCP Registry](https://img.shields.io/badge/MCP-Registry-5a67d8)](https://registry.modelcontextprotocol.io/?q=ContextDuet) [![MIT License](https://img.shields.io/badge/license-MIT-16856a)](LICENSE)

[![Codex and Claude Code share shipping and coupon thresholds and merge both edits to the same file](site/assets/demo-en.gif)](https://seongwon030.github.io/context-duet/media/duet-en.mp4)

**[▶ Watch the 30-second demo](https://seongwon030.github.io/context-duet/media/duet-en.mp4)** · A silent animation based on a 7.0.2 checkout run.

## How does ContextDuet compare with Orca?

We tested both workflows on the same checkout project. **On the second run, both workflows resolved conflicts in three files and passed all 54 checks.** The difference was who handled the merge.

| Tool | Where you work | How we merged in this experiment |
| --- | --- | --- |
| [Orca](https://orca.dev/docs) | Compare multiple agents’ changes in one IDE. | We asked Codex to bring in Claude’s changes and merge them with its own. |
| **ContextDuet** | Hooks connect the two apps you already use. | The service merged JSON and CSS. Codex resolved a calculation conflict in one function and reviewed the result in a separate call. |

With [project merge](docs/always.md#project-merge) enabled and a final check registered, ContextDuet can try up to two repairs and rerun the check. If the requirements are ambiguous, it keeps both versions for review. [Test setup and first run](https://seongwon030.github.io/context-duet/en.html#comparison)

## Install

Install Git, Python 3.9+, Node.js and npm. Sign in to both apps. The macOS menu bar also requires Xcode Command Line Tools.

```sh
npx context-duet@8.1.0 preview
npx context-duet@8.1.0 install
npx context-duet@8.1.0 doctor
```

Codex hooks run outside the sandbox. Review and approve the [five hooks](docs/reference.md#install). Check that `doctor` reports **5/5** for both Codex and Claude Code.

**Connect the project** once per working branch. Start in the original Git folder with at least one commit and a clean working tree. For web projects, install development dependencies in the original checkout first.

> By default, ContextDuet saves chats unencrypted in `~/.relay/` and shares chat and code excerpts with the other model. Add `--no-share` to skip enabling sharing. [Storage and privacy](docs/reference.md#storage-and-privacy)

```sh
npx context-duet@8.1.0 setup --parallel
```

**Optional** · To resolve conflicts across files, run these commands before editing. Replace `node verify.mjs` with your project’s actual check. ContextDuet may send relevant code and requirements to Codex in up to four additional calls per task, which may incur charges.

```sh
npx context-duet@8.1.0 verify set -- node verify.mjs
npx context-duet@8.1.0 verify project-on
```

## Start working

Open **the same original folder and branch** in both apps. Start a new chat in each and give each app a task. New chats connect automatically.

| App | Example prompt |
| --- | --- |
| Codex | Show the shipping fee and final total on the checkout page. |
| Claude Code | Apply the member discount in the orders API and document the response fields in `NOTES.md`. |

When Claude Code records the new field name `amountKRW` in `NOTES.md`, Codex can pick it up on the next prompt or after a tool call and update the checkout page.

Run `npx context-duet@8.1.0 always menu` to find the dashboard. When both apps finish, changes that pass checks merge automatically. **You decide when to commit.** Resolve conflicts on the dashboard and [register project tests](docs/reference.md#register-a-project-test) before editing if you want them to run.

[Same-variable conflicts](docs/always.md#same-variable) · [Web preview](docs/overlay.md) · [Handoffs and MCP](docs/reference.md#manual-handoffs-and-mcp) · [Conflicts and undo](docs/duet.md) · [Compare with ContextRelay and others](docs/reference.md#how-contextduet-compares) · [Troubleshooting](docs/usage.md#troubleshooting-and-removal)
