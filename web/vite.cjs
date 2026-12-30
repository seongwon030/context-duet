const fs = require('node:fs')
const path = require('node:path')
const instrument = require('./instrument.cjs')

module.exports = function contextDuet({ repoRoot = '.' } = {}) {
  let root
  return {
    name: 'context-duet',
    enforce: 'pre',
    apply(_, { command, mode, isPreview }) {
      return command === 'serve' && !isPreview && mode !== 'production'
    },
    configResolved(config) {
      root = path.resolve(config.root, repoRoot)
    },
    transformIndexHtml() {
      const children = fs.readFileSync(path.join(__dirname, 'extension/bridge.js'), 'utf8')
      return [{ tag: 'script', injectTo: 'body', children }]
    },
    transform(code, id) {
      if (id.includes('\0') || /[?&](raw|url|worker|sharedworker)\b/.test(id)) return null
      return instrument(code, id.split('?')[0], root)
    },
  }
}
