const path = require('node:path')
const { parse } = require('@babel/parser')
const MagicString = require('magic-string')

const ignored = new Set(['html', 'head', 'body', 'base', 'meta', 'title', 'link', 'script', 'style'])

function visit(node, edit) {
  if (node.type === 'JSXOpeningElement') {
    const { name, attributes } = node
    if (name.type === 'JSXIdentifier' && /^[a-z]/.test(name.name) && !ignored.has(name.name)
      && !attributes.some(a => ['data-duet-source', 'data-duet-line'].includes(a.name?.name))) {
      edit(name.end, node.loc.start.line)
    }
  }
  for (const child of Object.values(node)) {
    if (Array.isArray(child)) {
      for (const item of child) if (item?.type) visit(item, edit)
    } else if (child?.type) visit(child, edit)
  }
}

// Preserve directives, comments and user formatting. Leave unsupported syntax
// to the app's own compiler so diagnostics and non-JSX transforms stay intact.
module.exports = function instrument(code, file, root) {
  if (!path.isAbsolute(file) || !/\.[jt]sx?$/.test(file) || !code.includes('<')) return null
  const relative = path.relative(root, file).split(path.sep).join('/')
  if (path.isAbsolute(relative) || /(^|\/)(\.\.|node_modules|\.next)(\/|$)/.test(relative)) return null
  let tree
  try {
    tree = parse(code, {
      sourceType: 'unambiguous',
      plugins: ['jsx', 'decorators-legacy', ...(/\.tsx?$/.test(file) ? ['typescript'] : [])],
    })
  } catch (error) {
    if (error instanceof SyntaxError) return null
    throw error
  }
  const source = relative.replaceAll('&', '&amp;').replaceAll('"', '&quot;')
  const output = new MagicString(code)
  visit(tree.program, (offset, line) => {
    output.appendLeft(offset, ` data-duet-source="${source}" data-duet-line="${line}"`)
  })
  if (!output.hasChanged()) return null
  return {
    code: output.toString(),
    map: output.generateMap({ source: file, includeContent: true, hires: true }),
  }
}
