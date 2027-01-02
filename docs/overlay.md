# Live Overlay

[한국어](overlay.ko.md) · [Parallel work and recovery](duet.md)

Open **웹 미리보기** in the dashboard to see agent activity over a running local site. The original page shows where each agent is working while their edits remain in separate checkouts.

## Choose a source mapper

**Without project edits**, install ContextDuet and enable Developer mode in Chromium at `chrome://extensions`. Choose Load unpacked, press ⌘⇧G in the picker and open `~/.codex/skills/relay/web/extension`. Reload the extension after upgrading. It inspects local HTTP frames and compares identifiers, classes, data-component and data-testid with changed filenames. A unique guess such as `seat-picker` → `SeatPicker.jsx` gets a **추정** label. Existing `data-duet-source="src/SeatPicker.jsx"` attributes take priority.

**For React source paths**, install the development adapter. The extension is optional. Commit configuration and lockfile changes before starting the session.

```sh
npm install -D context-duet@8.1.3
```

Place the plugin first in your existing Vite plugin list.

```js
// vite.config.mjs
import duet from 'context-duet/vite'
export default { plugins: [duet()] }
```

Wrap the existing Next.js config and use Webpack in development.

```js
// next.config.js
const withDuet = require('context-duet/next')
module.exports = withDuet({ /* existing settings */ })
```

For an app one directory below the repository root use `duet({repoRoot:'..'})` or `withDuet(config, {repoRoot:'..'})` and attach existing ports. The plugin annotates JSX host elements with source paths and line numbers in development. Production builds exclude the bridge and annotations. Keep dev dependencies available at build time for config imports.

## Start the three views

Complete [installation](../README.en.md), sign in to both apps, and use a clean branch of a trusted repository. Ignore generated files such as node_modules/, dist/ and .next/ in Git.

```sh
python3 -I -S -B ~/.codex/skills/relay/scripts/duet.py booking --web vite --web-install
```

- Use `--web next` for versions supporting `next dev --webpack`.
- Optional `--web-install` runs `npm ci --ignore-scripts` only in directories with package-lock.json and no node_modules. For other package managers or setup steps, first create the session with `duet.py booking`, prepare dependencies in both printed checkouts, press Ctrl+C, then reopen the same name with `--web vite` or `--web next`.
- To attach existing HTTP servers on 127.0.0.1, run them in the original, Codex and Claude checkouts in that order and reopen the session with `duet.py booking --web-ports 5173,5174,5175`. Verify the port assignment yourself. Restart the session if the connection drops.

## Inspect changes

1. Open the private dashboard URL and select **웹 미리보기**. Work directly in the two assigned directories or submit one goal on the dashboard.
2. Green marks Codex, orange Claude, purple a shared file and red a conflict. Select a badge or file to inspect tasks and diffs. Toggle each agent using the floating panel. Read and edit hooks can show brief activity before the first save.
3. Switch between the original and both working copies. In direct mode, confirm each agent's work on the dashboard. After validation the original becomes **병합 결과**. Review conflicts per file. Project tests run only if registered.
4. Press Ctrl+C to stop managed servers. Manually attached servers keep running.

## Limits

- Ownership follows changed files. Multiple components in one file and repeated instances can share a label. Up to 256 visible regions are reported. CSS, APIs and backend changes without a visible match remain in the file list.
- The merged view uses the actual published working tree. Switching servers opens their start page and can lose form state.
- Frame restrictions, login cookies or an inline script policy in Vite can limit the preview. Keep security controls in place. JSX in .js may be rejected by the existing Node syntax check. Prefer .jsx or .tsx and register project tests.
- Local use only. Development servers execute project code with your user permissions. Dashboard credentials and diffs stay in the parent viewer. The plugin and extension send geometry and source paths or identifier hints to the local parent. Use test accounts.
