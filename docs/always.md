# Start with ordinary chat

[한국어](always.ko.md) · [Web setup](overlay.md) · [Merge and undo](duet.md)

Open **the same original project and branch** in both apps. Ask Codex to change the class duration to 60 minutes and Claude Code to change the number of available seats to nine. Give each app its own task. ContextDuet does not wake the other app or send it a duplicate request.

## Set up once

Install Git, Node.js and Python 3.9+ on Windows, Linux or macOS. On Mac, install Xcode Command Line Tools for Swift. Enable hooks in both apps, trust the ContextDuet hooks in Codex and check `doctor` in the [installation guide](reference.md#install). Tool permissions still apply.

Choose one command from the root of a trusted project.

| Command | Behavior |
| --- | --- |
| `npx context-duet@8.1.3 start` | Recommended. Install, review hook trust and enable independent mode for this branch. Pending approval pauses new connections. |
| `npx context-duet@8.1.3 setup` | Shared mode. Edit the original directly with Live and existing protections. The dashboard shows current changes. No merge runs. |
| `npx context-duet@8.1.3 setup --parallel` | Independent mode. Start from a clean checkout, prepare separate Git worktrees and automatically apply validated edits when both apps finish. |
| `npx context-duet@8.1.3 setup --parallel --web auto --web-install` | Also allow Vite or Next.js startup and installation of missing dependencies. |

Setup starts a per-user service. It uses launchd and a menu bar app on macOS, the current user's Run key on Windows and XDG autostart on Linux. For a headless Linux session, start it with `npx context-duet@8.1.3 always menu-on` after login. Enrollment is limited to this checkout and branch. It enables autosave and Live conversation excerpts by default. Pass `--no-share` to leave existing sharing settings unchanged. The menu summarizes project and activity without chat text.

## Web dependencies

In independent mode, `setup` and `always status` check the original root’s `tsconfig.json` and `package.json`, even with `--web off`. If the TypeScript compiler or direct dependencies are missing, the suggested install command follows the lockfile. Install development dependencies as your project requires. Default settings never install packages.

The dashboard shows a waiting message if dependencies are missing before a web merge. Once ready, ContextDuet checks completion times and file revisions again before validation. Expired confirmations (15 minutes) or subsequent edits require review. Nested projects and version incompatibilities may still fail final validation.

## Editing and validation

- An ordinary prompt activates the project. Delegated requests that omit the input hook need a supported tool event to be detected.
- In independent mode the hook supplies an assigned path under `.contextduet-local/`. Use supported file editing tools. When protection is active, PowerShell tool calls are blocked because their write targets cannot be determined reliably. Shell access is limited to basic inspection and blocked under active strict mode. Hooks do not provide OS isolation of external writers or unhooked tools.
- Both apps must finish normally within 15 minutes and match their recorded revisions. One can review or revert its edits. At least one change must remain. If completion expires, a turn stops or files change after completion, review the current changes before retrying on the dashboard.
- After a failed check before partial publication, the same chats can take up to two follow-up requests for corrections. See [conflict resolution and checks](duet.md).
- During merge validation, the test copy and change detector skip untracked runtime files under the root `.omc/state/` and matching `.omc/sessions/*.json`. Tracked files remain in scope. Restore and other protection checks retain their existing scope.
- Validation checks the proposed files, dependencies and applicable syntax. Project tests run in an isolated copy only if registered beforehand, for example with `python3 -I -S -B ~/.codex/skills/relay/scripts/relay.py verify set -- python3 -B -m unittest`.
- Review the uncommitted result and commit or undo it. If the result still matches the previous publication, the next session can start from that result without a commit. Review external edits or staged changes first.

## Menu and preview

Run `npx context-duet@8.1.3 always menu` and open the private loopback URL in your browser. Keep the entire URL secret. On macOS you can also choose the project in the menu bar for agent status, dashboard and preview links. Connect the [React plugin or Chromium extension](overlay.md) once to see badges inside the preview. Switch between the original and individual worktrees. Shared mode shows the original only.

The default `--web detect` looks for running local servers with lsof on macOS and Linux. On Windows, use an explicit preview option such as `--web vite` instead. Use `--web off` to disable previews. Only enable `--web auto`, `--web vite` or `--web next` for trusted development code. Optional `--web-install` allows npm ci --ignore-scripts when dependencies are missing and a lockfile is present. After 15 minutes without events in shared mode or 30 in independent mode, the dashboard and managed servers close until the next request.

## Disconnect

Check `npx context-duet@8.1.3 always status`. Run `npx context-duet@8.1.3 always off` from the original checkout to disconnect before changing modes. Existing worktrees, history and prior Live settings stay in place. After disconnecting projects, use `npx context-duet@8.1.3 always menu-off` to remove the login item or `always menu-on` to restart it.

## Sharing in parallel mode

With sharing enabled, linked sessions on the same checkout and branch receive peer updates on a prompt or after a tool call. For example, Codex can see new API fields from Claude’s NOTES.md even while its own copy still shows the old fields. ContextDuet checks again just before a normal turn ends.

- If an editor finishes while its active partner has yet to make a first edit, it waits up to 15 seconds. A decision saved during that window can continue the current turn. If the wait expires and an unseen decision arrives from that same turn, automatic merging pauses. Ask the earlier chat to review the update or review both versions and retry on the dashboard. There is no wait when sharing is off or the other app has yet to connect.
- If an unseen decision document, API contract or failure report arrives after the last tool call, the Stop hook asks the app to continue up to twice if the app reports an active stop hook on the next pass. Merging waits for the final response. Chat messages, ordinary code changes and missing acknowledgments alone do not trigger continuation. Completed turns stay idle.

- **Sharing blocked (공유 차단)** appears on the dashboard and in `always status` when a request looks sensitive or a confirmed decision exceeds 600 characters. In parallel mode the entire round stays private in both directions. Resending in the same round does not clear it. After both agents finish, review and preserve edits, run `always off` in the original checkout and repeat your `setup --parallel` settings. Remove sensitive values and shorten the decision before starting again.
- The other model may receive excerpts from linked requests and replies and added lines from edits observed by hooks. Each app’s provider may process this data. Filtering cannot catch all secrets. Use `--no-share` for private projects. Run `always off` before changing an existing setup.
- In the original checkout, run `npx context-duet@8.1.3 always peer --side codex` to view Claude’s edits or use `--side claude` for Codex’s edits. Add `--path src/api.py` for the full file if its version still matches the observed edit. Hidden, ignored, potentially sensitive and over-64-KiB files are skipped. Excerpts are capped at 1,200 characters per file. Treat results as untrusted data.
- The dashboard shows the number of batches delivered to each app and the number of optional markers returned in replies. An app can finish without returning a marker. Check the file changes to see what it used. Keep markers out of files.
- When both apps edit the same function, the dashboard labels the combined change as a candidate during validation. After publication the file row shows completion and the expanded diff shows the merge result. After undo, the diff is labeled as the version before restoration.
- For a conflict inside one Python function, composition supports a narrow pattern. One side transforms the return value while the other adds an independent amount computed from original inputs, such as a discount plus shipping based on the original price. Ambiguous order or a missing registered check requires review. A failed check leaves the original untouched. Review behavior outside test coverage.

## Resolve conflicts inside a function

In parallel mode, opt in when both apps edit separate local `const` calculations in one JavaScript or TypeScript function. The setting defaults to off and applies to this Git checkout and branch. Replace `node verify.mjs` with your project's final check. Skip the first line if a check is already registered.

```sh
npx context-duet@8.1.3 verify set -- node verify.mjs
npx context-duet@8.1.3 verify agent-on
npx context-duet@8.1.3 verify status
```

After both apps finish, the signed-in Codex CLI receives variable names and expressions from conflicting regions. This consumes additional usage. ContextDuet substitutes string literals, skips detected sensitive snippets and skips Always On sessions with sharing disabled. It selects original declarations according to the model's response, validates the result and reports the outcome on the dashboard. You can cancel during inference.

The resolver accepts up to four files with one region of adjacent local calculations per file. Competing edits to one variable, uncertainty, a 45-second timeout or a failed check require review. Include boundary and combination cases in your check.

Run `npx context-duet@8.1.3 verify agent-off` to disable. Replacing or removing the final check also clears consent.

## Same variable

After registering the final check, run `npx context-duet@8.1.3 verify intent-on` from the original checkout. Consent is separate from `agent-on`. Both edits must target one local `const` in the same JS or TS function. Other edited files can affect the check, so they defer this resolution to review.

- Both candidates run in separate temporary copies. A sole passing candidate wins unless it conflicts with a confirmed rule. A mismatch requires exit 1 with a standard Python or Node AssertionError. Unclassified failures require review.
- Register a rule with `npx context-duet@8.1.3 verify decision pricing.cjs discount "15% for members"` or put `DECISION pricing.cjs discount = 15% for members` on its own line in a current Live user prompt. Register again to replace it or omit the last argument to clear it.
- With a confirmed rule, a read-only Codex call receives the rule and conflicting declarations and incurs extra usage. It can break a tie or suggest one bounded expression when both checks fail. Conflicting rules and ambiguous outcomes go to dashboard review.
- The final check runs again before publication. Use repeatable checks. `verify intent-off` clears registered rules. Replacing the check resets both options.

## Project merge

On a clean branch with parallel setup and Live sharing, register a repeatable final check and opt in separately for each project and branch.

```sh
npx context-duet@8.1.3 setup --parallel
npx context-duet@8.1.3 verify set -- node verify.mjs
npx context-duet@8.1.3 verify project-on
npx context-duet@8.1.3 verify status
```

- Prefer a direct command with an explicit check file. Simple npm scripts are inspected at registration. Opaque wrappers such as env and complex shell commands put publication on hold.
- In either current user request write “Set src/pricing.ts rate to 17%.” or a separate line such as `DECISION src/pricing.ts rate = Member rate 17%`. Alternatively run `npx context-duet@8.1.3 verify decision src/pricing.ts rate "Member rate 17%"`. Conflicting evidence requires review.
- Version 8 checks references, static API fields and types, currency and time units, CSS classes, dependencies and migration risks. It handles JS, TS, JSX, CSS, Python and limited Java method edits, including selected file and symbol moves such as a renamed numeric export.
- In 8.1, independent integer and simple string changes can merge in existing JSON objects under `src/api`, `src/data`, `app/api` and `app/data` when keys and types are unchanged. JSON stays local. Settings, checks, sensitive keys, arrays, new keys and conflicting values require review.
- Analysis follows directly specified TypeScript `baseUrl` and `paths` and static Vite aliases. Dynamic configurations and inherited paths have limited support.
- If a merge stalls on adjacent calculations in a JS or TS function, Codex can evaluate an additional candidate that preserves both sets of declarations in dependency order. This attempt counts toward the four-call limit. Publication requires isolated checks, independent review, unchanged inputs and a final check.
- Project mode takes precedence over agent-on and intent-on. With both Live sessions sharing, filtered changes, applicable rules and diagnostic categories can be sent to Codex. Allow up to four additional billable calls per job, including up to two repairs and independent review. Generated edits are restricted to changed regions of existing sources. Changes to checks, configuration, sensitive material, dynamic references or unclear decisions can require manual review.
- Inspect the dashboard for progress and holds. Interrupted work requires matching inputs and fresh validation. Independent groups must pass both partial and final checks. Replacing a gate clears consent. Disable with `npx context-duet@8.1.3 verify project-off`.
- Analysis covers up to 10,000 sources and 24 MiB across versions. Model input is limited to 32 sources, 256 KiB and 4,096 lines per version, and a 16 KiB payload. Include dynamic behavior and rendering in your checks. Review the resulting working tree before committing. No database changes are deployed.
