'use strict';

// stdin contains [extension, base, left, right] or [extension, source] for
// validation only. No source, path, or parser diagnostics go to stderr.
const fs = require('node:fs');
const babel = require('@babel/parser');
const yaml = require('yaml');
const postcss = require('postcss');
const {tsConfig, viteAliases} = require('./aliases.cjs');

function check(ok) {
  if (!ok) throw new Error('review required');
}

function choose(base, left, right) {
  if (left === right || right === base) return left;
  if (left === base) return right;
  throw new Error('overlapping changes');
}

// Each group is a lossless partition into keyed children and literal gaps.
// We never regenerate an AST, round numbers, or discard comments.
function part(source, key, start, end, kind, children = []) {
  const node = { key, start, end, kind, text: source.slice(start, end) };
  if (!kind) return node;
  node.items = new Map();
  node.gaps = [];
  let pos = start;
  for (const child of children) {
    check(child.start >= pos && child.end <= end && !node.items.has(child.key));
    node.gaps.push(source.slice(pos, child.start));
    node.items.set(child.key, child);
    pos = child.end;
  }
  node.gaps.push(source.slice(pos, end));
  return node;
}

const equal = (a, b) => a.length === b.length && a.every((s, i) => s === b[i]);

function merge(base, left, right) {
  if (left?.text === right?.text || right?.text === base?.text) return left?.text;
  if (left?.text === base?.text) return right?.text;
  check(base?.kind && base.kind === left?.kind && base.kind === right?.kind);
  const nodes = [base, left, right];
  const [keys, a, b] = nodes.map(n => [...n.items.keys()]);
  for (const side of [left, right]) {
    check(equal(keys.filter(k => side.items.has(k)), [...side.items.keys()].filter(k => base.items.has(k))));
  }
  // JSX elements have positional identity. A different wrapper, inserted
  // sibling or changed parameter list can redirect a prop to another node.
  if (base.kind === 'jsx') {
    check(equal(keys, a) && equal(keys, b) && nodes.every(n => equal(n.gaps, base.gaps)));
  }
  if (base.kind === 'properties') checkCssOverlap(nodes);
  if (base.kind === 'function') {
    check(nodes.every(n => n.gaps[0] === base.gaps[0]));
  }
  // Dropping a binding may invalidate references added by the other edit.
  if (['function', 'module', 'members'].includes(base.kind)) {
    check(keys.every(k => left.items.has(k) && right.items.has(k)));
  }
  if (['function', 'module', 'props'].includes(base.kind)) {
    for (const side of [left, right]) {
      for (const [key, child] of side.items) {
        const original = base.items.get(key);
        if (child.text !== original?.text) check(!child.effect && !original?.effect);
      }
    }
  }
  const values = new Map();
  for (const key of new Set([...keys, ...a, ...b])) {
    const value = merge(...nodes.map(n => n.items.get(key)));
    if (value !== undefined) values.set(key, value);
  }
  // Existing layout, including delimiters, can be copied exactly. If only
  // one side changes the layout, require every gap on the other to be intact.
  const fits = list => list.length === values.size && list.every(k => values.has(k));
  if (equal(keys, a) && equal(keys, b)) {
    const gaps = base.gaps.map((g, i) => choose(g, left.gaps[i], right.gaps[i]));
    return keys.map((k, i) => gaps[i] + values.get(k)).join('') + gaps[keys.length];
  }
  for (const [template, other, order, otherOrder] of [[left, right, a, b], [right, left, b, a]]) {
    if (!fits(order)) continue;
    if ((equal(otherOrder, keys) && equal(other.gaps, base.gaps)) ||
        (equal(order, otherOrder) && equal(template.gaps, other.gaps))) {
      return order.map((k, i) => template.gaps[i] + values.get(k)).join('') + template.gaps[order.length];
    }
  }
  // Stitch additions in separate gaps using the delimiters from the
  // side that owns each gap. Reject a simultaneous edit to that delimiter.
  check(keys.every(k => left.items.has(k) && right.items.has(k)));
  let i = 0, j = 0, output = '';
  for (const [pos, anchor] of [...keys, undefined].entries()) {
    const ai = i, bj = j;
    while (a[i] !== anchor) i++;
    while (b[j] !== anchor) j++;
    if (i > ai && j > bj) return concurrent(nodes, values, keys, a, b);
    if (i > ai) {
      check(right.gaps[j] === base.gaps[pos]);
      for (let k = ai; k < i; k++) output += left.gaps[k] + values.get(a[k]);
      output += left.gaps[i];
    } else if (j > bj) {
      check(left.gaps[i] === base.gaps[pos]);
      for (let k = bj; k < j; k++) output += right.gaps[k] + values.get(b[k]);
      output += right.gaps[j];
    } else {
      output += choose(base.gaps[pos], left.gaps[i], right.gaps[j]);
    }
    if (anchor !== undefined) output += values.get(anchor);
    i++;
    j++;
  }
  return output;
}

// Concurrent additions require an order-independent group and uniform
// delimiters. Only hoisted function declarations qualify at module scope.
function concurrent(nodes, values, keys, a, b) {
  const [base, left, right] = nodes;
  const delimiters = { props: ' ', members: ', ', json: ',', yaml: '\n', properties: '; ', module: '\n' };
  const separator = delimiters[base.kind];
  check(separator && a.length && b.length);
  if (base.kind === 'module') {
    for (const side of [left, right]) {
      for (const [key, item] of side.items) check(base.items.has(key) || item.hoisted);
    }
  }
  const [head, tail] = [left.gaps[0], left.gaps[a.length]];
  check(head === right.gaps[0] && tail === right.gaps[b.length]);
  check(!keys.length || (base.gaps[0] === head && base.gaps[keys.length] === tail));
  const middle = nodes.flatMap(n => n.gaps.slice(1, -1));
  const joiner = middle[0] ?? separator;
  check(middle.every(g => g === joiner) && joiner.trim() === separator.trim());
  const order = [];
  let i = 0, j = 0;
  for (const anchor of [...keys, undefined]) {
    const additions = new Set();
    while (a[i] !== anchor) additions.add(a[i++]);
    while (b[j] !== anchor) additions.add(b[j++]);
    order.push(...additions);
    if (anchor !== undefined) order.push(anchor);
    i++;
    j++;
  }
  check(order.length === values.size && equal(order.filter(k => right.items.has(k)), b));
  return head + order.map(k => values.get(k)).join(joiner) + tail;
}

function walk(node, visit) {
  if (!node || typeof node.type !== 'string' || visit(node) === false) return;
  for (const item of Object.values(node)) {
    if (Array.isArray(item)) item.forEach(n => walk(n, visit));
    else if (item && typeof item === 'object') walk(item, visit);
  }
}

function checkKeys(node) {
  const seen = new Set();
  const props = node.type === 'JSXOpeningElement' ? node.attributes :
    node.type === 'ObjectExpression' ? node.properties : [];
  for (const prop of props) {
    if (prop.computed || prop.kind === 'get' || prop.kind === 'set') continue;
    let name = prop.name ?? prop.key;
    if (!name) continue;
    name = name.type === 'JSXNamespacedName' ? name.namespace.name + ':' + name.name.name :
      String(name.name ?? name.value);
    check(!seen.has(name));
    seen.add(name);
  }
}

function effects(node) {
  let effect = false;
  walk(node, n => {
    if (effect || ['FunctionDeclaration', 'FunctionExpression', 'ArrowFunctionExpression'].includes(n.type)) {
      return false;
    }
    if (['CallExpression', 'OptionalCallExpression', 'NewExpression', 'AssignmentExpression',
         'UpdateExpression', 'AwaitExpression', 'YieldExpression', 'TaggedTemplateExpression'].includes(n.type)) {
      effect = true;
    }
  });
  return effect;
}

function program(source, ext) {
  const plugins = [];
  if (/^\.[mc]?tsx?$/.test(ext)) plugins.push('typescript');
  if (ext.endsWith('x') || ext.endsWith('js')) plugins.push('jsx');
  const tree = babel.parse(source, { sourceType: 'unambiguous', plugins }).program;
  walk(tree, checkKeys);
  return tree;
}

// Only complete const declarations directly in a function body can be
// selected. Parse in context to exclude strings, comments and module scope.
function declarations(ext, prefix, fragment, suffix, literals, intent) {
  const source = prefix + fragment + suffix;
  const start = prefix.length, end = start + fragment.length;
  const rows = [];
  let cursor = start;
  const tree = program(source, ext);
  let shadowed = false;
  if (intent) walk(tree, n => {
    if (n.type === 'Identifier' && n.name === 'Math') shadowed = true;
    if (n.type === 'MemberExpression' && n.object.name === 'Math') {
      // Visit the property but skip the reference to the built-in.
      if (n.computed) shadowed = true;
      return false;
    }
  });
  walk(tree, fn => {
    if (!['FunctionDeclaration','FunctionExpression','ArrowFunctionExpression','ClassMethod','ObjectMethod'].includes(fn.type)
        || fn.body?.type !== 'BlockStatement' || fn.body.start >= start || fn.body.end <= end) return;
    for (const stmt of fn.body.body) {
      if (stmt.end <= start || stmt.start >= end) continue;
      check(stmt.type === 'VariableDeclaration' && stmt.kind === 'const' && stmt.declarations.length === 1);
      const {id, init} = stmt.declarations[0];
      check(id.type === 'Identifier' && /^[A-Za-z_$][\w$]*$/.test(id.name) && init);
      check(stmt.start >= cursor && stmt.end <= end && /^[ \t]*$/.test(source.slice(cursor, stmt.start)));
      const newline = source.indexOf('\n', stmt.end);
      check(newline >= stmt.end && newline < end && /^[ \t\r]*$/.test(source.slice(stmt.end, newline)));
      const text = source.slice(cursor, newline + 1);
      check(!/\/[/*]/.test(text));
      const refs = new Set();
      const properties = new Set(), strings = [];
      const sensitive = /password|passwd|secret|token|api_?key|access_?key|private_?key|authorization|cookie|credential/i;
      check(!sensitive.test(id.name) && !id.typeAnnotation);
      walk(init, node => {
        check(['Identifier','NumericLiteral','StringLiteral','BooleanLiteral','NullLiteral',
          'BinaryExpression','LogicalExpression','ConditionalExpression','UnaryExpression',
          'CallExpression','MemberExpression'].includes(node.type));
        if (node.type === 'Identifier') {
          check(!sensitive.test(node.name));
          if (!properties.has(node)) refs.add(node.name);
        }
        if (node.type === 'StringLiteral') strings.push(node);
        if (node.type === 'UnaryExpression') check(['+','-','!','~'].includes(node.operator));
        if (node.type === 'MemberExpression') {
          check(!node.computed);
          properties.add(node.property);
        }
        if (node.type === 'CallExpression') {
          const f = node.callee;
          check(f.type === 'MemberExpression' && !f.computed &&
            ((f.object.name === 'Math' && ['floor','ceil','min','max','round','abs','trunc'].includes(f.property.name))
             || (!node.arguments.length && ['trim','toUpperCase','toLowerCase'].includes(f.property.name))));
        }
      });
      if (intent) {
        const locals = new Set(fn.params.filter(p => p.type === 'Identifier').map(p => p.name));
        for (const earlier of fn.body.body) {
          if (earlier.start >= stmt.start) break;
          if (earlier.type === 'VariableDeclaration' && earlier.kind === 'const')
            for (const d of earlier.declarations) if (d.id.type === 'Identifier') locals.add(d.id.name);
        }
        for (const ref of refs) check(ref === 'Math' ? !shadowed : locals.has(ref));
      }
      let display = text;
      for (const s of strings.sort((a,b) => b.start - a.start)) {
        if (!literals.has(s.value)) literals.set(s.value, '"literal_' + literals.size + '"');
        display = display.slice(0, s.start - cursor) + literals.get(s.value) + display.slice(s.end - cursor);
      }
      rows.push({name:id.name, text, display, refs:[...refs]});
      cursor = newline + 1;
    }
    return false;
  });
  check(cursor === end && rows.length > 0 && rows.length <= 16);
  return rows;
}

function javascript(source, ext, validate) {
  const tree = program(source, ext);
  if (validate) return;

  const raw = n => source.slice(n.start, n.end);
  function jsx(node, index) {
    const children = [];
    walk(node, n => {
      if (n.type !== 'JSXOpeningElement') return;
      const identity = n.attributes.find(p => p.type === 'JSXAttribute' && p.name.name === 'key');
      const key = children.length + ':' + raw(n.name) + ':' + (identity ? raw(identity) : '');
      const simple = n.attributes.every(p => p.type === 'JSXAttribute');
      children.push(part(source, key, n.start, n.end, simple ? 'props' : null,
        simple ? n.attributes.map(p => ({
          ...part(source, raw(p.name), p.start, p.end), effect: effects(p)
        })) : []));
      return false;
    });
    return part(source, index, node.start, node.end, children.length ? 'jsx' : null, children);
  }

  function statement(stmt, i) {
    const decl = stmt.declaration ?? stmt;
    if (decl.type === 'ImportDeclaration') {
      const members = decl.specifiers.filter(n => n.type === 'ImportSpecifier');
      return part(source, 'from:' + decl.source.value, stmt.start, stmt.end,
        members.length ? 'members' : null, members.map(n => part(source, n.local.name, n.start, n.end)));
    }
    const variable = decl.type === 'VariableDeclaration' && decl.declarations.length === 1 ?
      decl.declarations[0] : null;
    const name = variable?.id?.name ?? decl.id?.name;
    const key = stmt.type === 'ExportDefaultDeclaration' ? 'default' :
      name ? 'name:' + name : stmt.type + ':' + i;
    const fn = variable?.init ?? decl;
    if (['FunctionDeclaration', 'ArrowFunctionExpression', 'FunctionExpression'].includes(fn.type)
        && fn.body.type === 'BlockStatement') {
      const result = part(source, key, stmt.start, stmt.end, 'function', fn.body.body.map(statement));
      result.hoisted = fn.type === 'FunctionDeclaration';
      return result;
    }
    const result = jsx(stmt, key);
    result.effect = effects(stmt);
    return result;
  }
  return part(source, '', 0, source.length, 'module', tree.body.map(statement));
}

function jsonTree(source) {
  JSON.parse(source);
  const tree = babel.parseExpression(source);
  walk(tree, checkKeys);
  function field(key, start, end, value) {
    if (value.type !== 'ObjectExpression') return part(source, key, start, end);
    return part(source, key, start, end, 'json',
      value.properties.map(p => field(p.key.value, p.start, p.end, p.value)));
  }
  return field('', 0, source.length, tree);
}

function yamlTree(source, validate) {
  const doc = yaml.parseDocument(source);
  check(!doc.errors.length);
  if (validate) return;
  check(!doc.warnings.length);
  yaml.visit(doc, (_, n) => check(!yaml.isAlias(n) && !n.anchor && !n.tag));
  function field(key, start, end, value) {
    if (!yaml.isMap(value)) return part(source, key, start, end);
    const children = value.items.map(p => {
      check(yaml.isScalar(p.key) && typeof p.key.value === 'string' && p.value?.range);
      return field(p.key.value, p.key.range[0], p.value.range[1], p.value);
    });
    return part(source, key, start, end, value.flow ? 'json' : 'yaml', children);
  }
  return field('', 0, source.length, doc.contents);
}

function checkCssOverlap([base, left, right]) {
  const changes = side => [...new Set([...side.items.keys(), ...base.items.keys()])]
    .filter(k => side.items.get(k)?.text !== base.items.get(k)?.text);
  const first = changes(left), second = changes(right);
  for (const a of first) for (const b of second) {
    if (a !== b && !a.startsWith('--') && !b.startsWith('--')) {
      check(a !== 'all' && b !== 'all' && !a.startsWith(b + '-') && !b.startsWith(a + '-'));
      const borderPart = /^border-(?:color|style|width)$/;
      const borderSide = /^border-(?:top|right|bottom|left|inline|block)(?:-|$)/;
      check(!(borderPart.test(a) && borderSide.test(b)) && !(borderPart.test(b) && borderSide.test(a)));
      for (const family of [['gap', 'row-gap', 'column-gap'], ['font', 'line-height'],
                            ['place-items', 'align-items', 'justify-items'],
                            ['place-content', 'align-content', 'justify-content'],
                            ['inset', 'top', 'right', 'bottom', 'left']]) {
        check(!family.includes(a) || !family.includes(b) || (a !== family[0] && b !== family[0]));
      }
    }
  }
}

function cssTree(source, validate) {
  const root = postcss.parse(source, { from: undefined });
  if (validate) return;
  const offset = source.length - root.source.input.css.length;
  function block(n) {
    const start = offset + n.source.start.offset, end = offset + n.source.end.offset;
    if (n.type === 'decl') {
      const key = n.prop.startsWith('--') ? n.prop : n.prop.toLowerCase();
      return part(source, key, start, source[end - 1] === ';' ? end - 1 : end);
    }
    const key = n.type === 'rule' ? n.selector : '@' + n.name + ' ' + n.params;
    const children = n.nodes?.filter(c => c.type !== 'comment').map(block);
    return part(source, key, start, end, children && (n.type === 'rule' ? 'properties' : 'rules'), children);
  }
  return part(source, '', 0, source.length, 'rules', root.nodes.filter(n => n.type !== 'comment').map(block));
}

function markdown(source) {
  const sections = [];
  let fence;
  for (const line of source.matchAll(/^[^\r\n]+/gm)) {
    const marker = /^ {0,3}(`{3,}|~{3,})(.*)$/.exec(line[0]);
    if (fence) {
      if (marker && marker[1].startsWith(fence) && !marker[2].trim()) fence = null;
    } else if (marker) fence = marker[1];
    else if (/^ {0,3}#{1,6}\s+/.test(line[0])) sections.push(line);
  }
  check(!fence);
  return part(source, '', 0, source.length, 'sections', sections.map((line, i) =>
    part(source, line[0].trim(), line.index, sections[i + 1]?.index ?? source.length)));
}

function parse(ext, source, validate = false) {
  if (ext === '.json') return jsonTree(source);
  if (ext === '.yaml' || ext === '.yml') return yamlTree(source, validate);
  if (ext === '.css') return cssTree(source, validate);
  if (ext === '.md' || ext === '.markdown') return markdown(source);
  return javascript(source, ext, validate);
}

// Analyze a batch without opening project files or loading project modules.
// Only local identifiers and dependency edges are returned to the Python caller.
function projectFacts(input) {
  const separator = input.indexOf('\n');
  const ext = input.slice(0, separator), source = input.slice(separator + 1);
  if (ext === '.config') return tsConfig(source);
  const facts = {imports: [], exports: [], fields: [], uses: [], classes: [], styles: [], expected: []};
  if (ext === '.css') {
    function visit(node) {
      if (node.type === 'rule') {
        for (const match of node.selector.matchAll(/\.([a-zA-Z_-][\w-]*)/g)) facts.styles.push(match[1]);
      }
      if (node.type === 'atrule' && node.name === 'import') {
        const path = /^["']([^"']+)["']/.exec(node.params);
        if (path) facts.imports.push([path[1], []]);
      }
      node.nodes?.forEach(visit);
    }
    visit(postcss.parse(source, {from: undefined}));
    return facts;
  }

  const tree = program(source, ext);
  const aliases = viteAliases(tree);
  if (aliases.length) facts.aliases = aliases;
  const name = n => n?.name ?? n?.value;
  const units = new Map(), cssModules = new Set();
  function unit(n) {
    if (!n) return;
    if (units.has(n)) return units.get(n);
    let value;
    if (['Identifier','MemberExpression','OptionalMemberExpression','StringLiteral'].includes(n.type)) {
      const label = String(name(n.property ?? n));
      const suffix = /(?:^|_)(cents?|dollars?|ms|milliseconds?|seconds?|secs?)$/i.exec(
        label.replace(/([a-z])([A-Z])/g, '$1_$2'));
      if (suffix) {
        const s = suffix[1].toLowerCase();
        value = s.startsWith('c') ? 'cent' : s.startsWith('d') ? 'dollar' : s.startsWith('m') ? 'ms' : 'second';
      }
    } else if (n.type === 'BinaryExpression') {
      const l = unit(n.left), r = unit(n.right);
      if (['+', '-', '<', '>', '<=', '>=', '===', '!=='].includes(n.operator) && l && r && l !== r)
        facts.units = true;
      if (['+', '-'].includes(n.operator)) value = l ?? r;
      if (n.operator === '/' && n.right.type === 'NumericLiteral')
        value = ({'cent100':'dollar','ms1000':'second'})[l + n.right.value] ?? l;
      if (n.operator === '*' && (n.right.type === 'NumericLiteral' || n.left.type === 'NumericLiteral')) {
        const multiplier = n.right.type === 'NumericLiteral' ? n.right.value : n.left.value;
        value = ({'dollar100':'cent','second1000':'ms'})[(l ?? r) + multiplier] ?? l ?? r;
      }
    } else if (n.type === 'CallExpression' && n.callee.object?.name === 'Math' &&
               ['floor','ceil','round','trunc'].includes(n.callee.property.name)) {
      value = unit(n.arguments[0]);
    } else if (n.type === 'TSAsExpression') value = unit(n.expression);
    units.set(n, value);
    return value;
  }
  for (const n of tree.body) {
    if (n.source) {
      const imported = [];
      for (const item of n.specifiers || []) {
        if (item.type === 'ImportDefaultSpecifier') {
          imported.push('default');
          if (n.source.value.endsWith('.css')) cssModules.add(item.local.name);
        }
        if (['ImportSpecifier','ExportSpecifier'].includes(item.type)) imported.push(name(item.imported ?? item.local));
      }
      facts.imports.push([n.source.value, imported]);
    }
    if (n.type === 'ExportDefaultDeclaration') facts.exports.push('default');
    if (n.type === 'ExportAllDeclaration') facts.open = true;
    if (n.type === 'ExportNamedDeclaration') {
      for (const item of n.specifiers) facts.exports.push(name(item.exported));
      const decl = n.declaration;
      if (decl?.id) facts.exports.push(decl.id.name);
      for (const item of decl?.declarations ?? []) {
        if (item.id.name) facts.exports.push(item.id.name);
        else facts.open = true;
      }
    }
  }
  const types = {NumericLiteral:'number',StringLiteral:'string',BooleanLiteral:'boolean',
    TSNumberKeyword:'number',TSStringKeyword:'string',TSBooleanKeyword:'boolean'};
  walk(tree, n => {
    if (n.type === 'CallExpression' && (n.callee.type === 'Import' || n.callee.name === 'require')) {
      if (n.arguments[0]?.type === 'StringLiteral') facts.imports.push([n.arguments[0].value, []]);
      else facts.dynamic = true;
    }
    if (n.type === 'JSXAttribute' && n.name.name === 'className' && n.value?.type === 'StringLiteral')
      facts.classes.push(...n.value.value.split(/\s+/).filter(Boolean));
    if (n.type === 'MemberExpression' || n.type === 'OptionalMemberExpression') {
      if (n.object.name === 'module' || n.object.name === 'exports') facts.open = true;
      if (cssModules.has(n.object.name) && (!n.computed || n.property.type === 'StringLiteral'))
        facts.classes.push(name(n.property));
      if (!n.computed || n.property.type === 'StringLiteral') facts.uses.push(name(n.property));
      const expected = {toFixed:'number', toPrecision:'number', trim:'string', toUpperCase:'string', toLowerCase:'string'};
      if (n.object.property && Object.hasOwn(expected, n.property.name))
        facts.expected.push([name(n.object.property), expected[n.property.name]]);
    }
    if (n.type === 'BinaryExpression') unit(n);
    if (n.type === 'ObjectProperty' || n.type === 'TSPropertySignature') {
      if (!n.computed) facts.fields.push([name(n.key), types[n.value?.type ?? n.typeAnnotation?.typeAnnotation?.type]]);
    }
    if (['VariableDeclarator','ObjectProperty','AssignmentExpression'].includes(n.type)) {
      const key = n.id ?? n.key ?? n.left, value = n.init ?? n.value ?? n.right;
      const target = unit(key), source = unit(value);
      if (target && source && target !== source) facts.units = true;
      if (types[key?.typeAnnotation?.typeAnnotation?.type] && types[value?.type] &&
          types[key.typeAnnotation.typeAnnotation.type] !== types[value.type]) facts.typeError = true;
    }
  });
  facts.imports = facts.imports.filter(([id]) => !require('node:module').isBuiltin(id));
  return facts;
}

try {
  const [ext, ...versions] = JSON.parse(fs.readFileSync(0, 'utf8'));
  if (ext === 'project') {
    process.stdout.write(JSON.stringify(versions.map(input => {
      try { return projectFacts(input); } catch { return {invalid: true}; }
    })));
  } else if (ext === 'calculation') {
    const [expression, ...allowed] = versions;
    check(expression.length <= 512 && /^[\w$ .+*/%?:<>=!&|(),-]+$/.test(expression));
    check(!/\/[*\/]/.test(expression));
    const node = babel.parseExpression(expression);
    const functions = new Set();
    walk(node, n => {
      check(['Identifier','NumericLiteral','BooleanLiteral','BinaryExpression',
        'LogicalExpression','ConditionalExpression','UnaryExpression','CallExpression',
        'MemberExpression'].includes(n.type));
      if (n.type === 'NumericLiteral') check(Number.isFinite(n.value));
      if (n.type === 'BinaryExpression') check(['+','-','*','/','%','===','!==','<','>','<=','>='].includes(n.operator));
      if (n.type === 'UnaryExpression') check(['+','-','!'].includes(n.operator));
      if (n.type === 'Identifier') check(functions.has(n) || (n.name !== 'Math' && allowed.includes(n.name)));
      if (n.type === 'MemberExpression') check(functions.has(n));
      if (n.type === 'CallExpression') {
        const f = n.callee;
        check(f.type === 'MemberExpression' && !f.computed && f.object.name === 'Math'
          && allowed.includes('Math') && ['floor','ceil','round','trunc','min','max','abs'].includes(f.property.name));
        functions.add(f); functions.add(f.object); functions.add(f.property);
      }
    });
  } else if (ext.startsWith('declarations:') || ext.startsWith('intent:')) {
    check(versions.length === 5);
    const [prefix, suffix, ...fragments] = versions;
    const literals = new Map();
    process.stdout.write(JSON.stringify(fragments.map(s => declarations(ext.split(':')[1], prefix, s, suffix, literals, ext.startsWith('intent:')))));
  } else if (versions.length === 1) {
    parse(ext, versions[0], true);
  } else {
    check(versions.length === 3);
    const result = merge(...versions.map(s => parse(ext, s)));
    parse(ext, result);
    process.stdout.write(result);
  }
} catch {
  process.exitCode = 1;
}
