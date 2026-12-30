const { test } = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')

function vite(options) {
  const plugin = require('../web/vite.cjs')(options)
  plugin.configResolved({ root: '/repo/client', command: 'serve', mode: 'development' })
  return plugin
}

test('Vite preserves TypeScript and component props while marking each DOM element with its own source line', () => {
  const plugin = vite()
  const code = `'use client'
export const Row = ({n}: {n: number}) => <UI.Row><div>
  {n && <b>{n}</b>}</div><Widget/></UI.Row>`
  const id = '/repo/client/src/Row.tsx?t=42'
  const out = plugin.transform(code, id)
  assert.equal(out.code, code
    .replace('<div>', '<div data-duet-source="src/Row.tsx" data-duet-line="2">')
    .replace('<b>', '<b data-duet-source="src/Row.tsx" data-duet-line="3">'))
  assert.deepEqual(out.map.sourcesContent, [code])
  assert.equal(plugin.transform(out.code, id), null)
})

test('Vite preserves explicit labels and escapes JSX attributes relative to the repo', () => {
  const plugin = vite({ repoRoot: '..' })
  const code = `const demo = "<b>";
const view = <><svg/><i data-duet-source="manual"/>{/* <b/> */}</>`
  const out = plugin.transform(code, '/repo/client/src/A&B".jsx')
  assert.equal(out.code, code.replace('<svg/>', '<svg data-duet-source="client/src/A&amp;B&quot;.jsx" data-duet-line="2"/>'))
})

test('Vite excludes dependencies, virtual, raw, unrelated and outside-root files', () => {
  const plugin = vite()
  for (const id of ['node_modules/p/a.jsx', '.next/rebuild.js', 'a.jsx?raw', 'a.jsx?url', 'a.css', '../a.tsx']) {
    assert.equal(plugin.transform('const view = <div/>', '/repo/client/' + id), null, id)
  }
  assert.equal(plugin.transform('const view = <div/>', '\0virtual.jsx'), null)
  assert.equal(plugin.transform('const view = <', '/repo/client/a.jsx'), null)
})

test('Vite stays out of builds, preview and production mode', () => {
  const plugin = vite()
  assert.equal(plugin.apply({}, { command: 'serve', mode: 'development' }), true)
  assert.equal(plugin.apply({}, { command: 'build', mode: 'development' }), false)
  assert.equal(plugin.apply({}, { command: 'serve', mode: 'production' }), false)
  assert.equal(plugin.apply({}, { command: 'serve', isPreview: true }), false)
})

test('Vite injects the local bridge in the development page', () => {
  const [script] = vite().transformIndexHtml('<html></html>')
  assert.equal(script.tag, 'script')
  assert.equal(script.children, require('node:fs').readFileSync(
    path.join(__dirname, '../web/extension/bridge.js'), 'utf8'))
})

function nextConfig() {
  return require('../web/next.cjs')({
    reactStrictMode: true,
    webpack(config) {
      return { ...config, custom: true }
    },
  })
}

test('Next preserves project config, adds no webpack hooks in production builds', () => {
  const next = nextConfig()
  assert.equal(next.reactStrictMode, true)
  assert.deepEqual(next.webpack({}, { dev: false }), { custom: true })
  const original = process.env.NODE_ENV
  try {
    process.env.NODE_ENV = 'production'
    assert.deepEqual(require('../web/next.cjs')({}), {})
  } finally {
    if (original === undefined) delete process.env.NODE_ENV
    else process.env.NODE_ENV = original
  }
})

test('Next adds bridge only to dev browser entries, with matching SSR and client labels', async () => {
  const next = nextConfig()
  const entry = async () => ({ 'main.js': ['user'], main: 'pages', 'main-app': ['app'] })
  const bridge = path.resolve(__dirname, '../web/extension/bridge.js')
  for (const isServer of [true, false]) {
    const config = next.webpack({ module: { rules: [] }, entry }, { dev: true, isServer })
    assert.equal(config.custom, true)
    const entries = await config.entry()
    assert.deepEqual(entries['main.js'], isServer ? ['user'] : ['user', bridge])
    assert.deepEqual(entries['main-app'], isServer ? ['app'] : ['app', bridge])
    const [rule] = config.module.rules
    assert.equal(rule.enforce, 'pre')
    const loader = require(rule.loader)
    const result = loader.call({
      rootContext: '/repo', resourcePath: '/repo/app/page.js', getOptions: () => rule.options,
      callback(err, code, map) {
        assert.ifError(err)
        assert.ok(map.mappings)
        return code
      },
    }, 'export default () => <main/>')
    assert.equal(result, 'export default () => <main data-duet-source="app/page.js" data-duet-line="1"/>')
  }
})
