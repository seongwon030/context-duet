'use strict';

// Read only literal config entries. Never import a project's config or plugins.
function entries(node) {
  if (node?.type !== 'ObjectExpression') return [];
  if (node.properties.some(p => p.computed || p.type !== 'ObjectProperty')) return [];
  return node.properties.map(p => [p.key.name ?? p.key.value, p.value]);
}
const field = (node, key) => entries(node).find(([name]) => name === key)?.[1];
const literal = node => node?.type === 'StringLiteral' ? node.value : undefined;

function tsConfig(source) {
  // JSONC permits comments and trailing commas. Only inspect compilerOptions.
  const root = require('@babel/parser').parseExpression(source);
  const options = field(root, 'compilerOptions');
  const paths = entries(field(options, 'paths')).map(([key, node]) =>
    [key, node.elements?.map(literal).filter(Boolean) || []]);
  return {baseUrl: literal(field(options, 'baseUrl')), paths: Object.fromEntries(paths)};
}

// The alias expression must be the top-level export itself. Babel rejects
// duplicate module bindings, so a matching value import identifies the helper.
function bindings(tree) {
  const names = new Map([['URL', 'url.URL'], ['__dirname', '__dirname']]);
  for (const node of tree.body) {
    const n = node.type === 'ExportNamedDeclaration' ? node.declaration : node;
    if (!n) continue;
    if (n.id) names.delete(n.id.name);
    for (const decl of n.declarations || []) {
      if (decl.id.type === 'Identifier') names.delete(decl.id.name);
      else { names.delete('URL'); names.delete('__dirname'); }
    }
    if (n.type !== 'ImportDeclaration' || n.importKind === 'type') continue;
    const source = n.source.value.replace(/^node:(path|url)$/, '$1');
    for (const item of n.specifiers) {
      if (item.importKind === 'type') continue;
      names.delete(item.local.name);
      if (!['path','url','vite'].includes(source)) continue;
      const key = item.imported?.name ?? item.imported?.value;
      names.set(item.local.name, key && key !== 'default' ? source + '.' + key : source);
    }
  }
  return n => {
    if (n.type === 'Identifier') return names.get(n.name);
    if (n.type === 'MemberExpression' && !n.computed && n.object.type === 'Identifier')
      return names.get(n.object.name) + '.' + n.property.name;
  };
}

function replacement(node, binding) {
  if (node?.type === 'StringLiteral') return node.value;
  if (node?.type !== 'CallExpression') return;
  const [first, second] = node.arguments;
  const fn = binding(node.callee);
  if (fn === 'url.fileURLToPath' && node.arguments.length === 1 &&
      first?.type === 'NewExpression' && binding(first.callee) === 'url.URL' && first.arguments.length === 2) {
    const [file, base] = first.arguments;
    if (base.type === 'MemberExpression' && !base.computed && base.property.name === 'url' &&
        base.object.type === 'MetaProperty' && base.object.meta.name === 'import' &&
        base.object.property.name === 'meta' && /^\.{1,2}\//.test(literal(file))) return file.value;
  }
  if (node.arguments.length === 2 && binding(first) === '__dirname' &&
      ['path.resolve','path.join'].includes(fn)) return literal(second);
}

// A later spread can override an explicit key. An earlier spread cannot.
const unknown = Symbol('unknown');
function option(obj, key) {
  if (obj?.type !== 'ObjectExpression') return unknown;
  let value, found = false;
  for (const prop of obj.properties) {
    if (prop.type === 'SpreadElement' || prop.computed) value = unknown;
    else if ((prop.key.name ?? prop.key.value) === key) {
      if (found || prop.type !== 'ObjectProperty') return unknown;
      found = true;
      value = prop.value;
    }
  }
  return value;
}

function viteAliases(tree) {
  let config = tree.body.find(n => n.type === 'ExportDefaultDeclaration')?.declaration;
  if (!config) return [];
  const binding = bindings(tree);
  const wrapped = config.type === 'CallExpression';
  const known = !wrapped || binding(config.callee) === 'vite.defineConfig';
  if (wrapped) config = config.arguments[0];
  if (config?.type !== 'ObjectExpression') return [];
  const resolve = option(config, 'resolve');
  if (!resolve) return [];
  const alias = option(resolve, 'alias');
  if (!alias) return [];
  if (alias === unknown) return [[null, null]];
  const pairs = alias.type === 'ArrayExpression'
    ? alias.elements.map(n => entries(n).length === 2
      ? [literal(field(n, 'find')), field(n, 'replacement')] : [null, null])
    : entries(alias);
  // Keep unresolved rules in order. An unknown matcher could intercept any
  // later alias, and an unknown replacement must not fall through to TS paths.
  const seen = new Set(), duplicates = new Set();
  for (const [key] of pairs) {
    if (seen.has(key)) duplicates.add(key);
    seen.add(key);
  }
  if (!pairs.length && (alias.type !== 'ObjectExpression' || alias.properties.length))
    return alias.type === 'ArrayExpression' ? [] : [[null, null]];
  return pairs.map(([key, node]) => {
    if (typeof key !== 'string' || !key) return [null, null];
    const target = known && !duplicates.has(key) && replacement(node, binding);
    return [key, target && !/^(?:\/|[\w-]+:)|\\/.test(target) ? target : null];
  });
}

module.exports = {tsConfig, viteAliases};
