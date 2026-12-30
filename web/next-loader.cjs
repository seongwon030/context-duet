const path = require('node:path')
const instrument = require('./instrument.cjs')

module.exports = function duetLoader(code, map) {
  const root = path.resolve(this.rootContext, this.getOptions().repoRoot)
  const result = instrument(code, this.resourcePath, root)
  return this.callback(null, result?.code ?? code, result?.map ?? map)
}
