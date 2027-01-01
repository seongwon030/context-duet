'use strict';

// Parse complete files locally. Only known child slots may be recombined.
// All other syntax (including calls and their arguments) must match verbatim.
const fs = require('node:fs');
const babel = require('@babel/parser');
const postcss = require('postcss');

function check(ok) {
  if (!ok) throw new Error('review required');
}

function css(text, sources) {
  const parse = s => postcss.parse(s, {from: undefined}).nodes;
  const rules = parse(text), options = sources.map(parse).filter(list => list.length === rules.length);
  check(options.length);
  rules.forEach((rule, i) => {
    const candidates = options.map(list => list[i]);
    if (candidates.some(n => n.toString() === rule.toString())) return;
    check(rule.type === 'rule');
    const matches = candidates.filter(n => n.type === 'rule' && n.selector === rule.selector);
    const keys = new Set();
    for (const decl of rule.nodes) {
      check(decl.type === 'decl' && !keys.has(decl.prop));
      keys.add(decl.prop);
      check(matches.some(n => n.nodes.some(d => d.toString() === decl.toString())));
    }
    check(matches.length && matches.every(n => n.nodes.every(d => keys.has(d.prop))));
  });
}

function arithmetic(n, refs) {
  if (!n) return false;
  switch (n.type) {
    case 'NumericLiteral': return Number.isFinite(n.value) && Math.abs(n.value) <= 1e12;
    case 'Identifier': refs.add(n.name); return true;
    case 'BinaryExpression':
    case 'LogicalExpression':
      return ['+','-','/','*','%','<','>','<=','>=','===','!==','&&','||','??'].includes(n.operator)
        && arithmetic(n.left, refs) && arithmetic(n.right, refs);
    case 'UnaryExpression':
      return ['+','-','!'].includes(n.operator) && arithmetic(n.argument, refs);
    case 'ConditionalExpression':
      return arithmetic(n.test, refs) && arithmetic(n.consequent, refs) && arithmetic(n.alternate, refs);
    default: return false;
  }
}

const slots = new Map(Object.entries({
  Program:['body'], BlockStatement:['body'], ExportNamedDeclaration:['declaration'],
  ExportDefaultDeclaration:['declaration'], FunctionDeclaration:['body'],
  FunctionExpression:['body'], ArrowFunctionExpression:['body'], ClassMethod:['body'],
  VariableDeclaration:['declarations'], VariableDeclarator:['init'],
  ReturnStatement:['argument'], IfStatement:['test','consequent','alternate'],
  ConditionalExpression:['test','consequent','alternate'], BinaryExpression:['left','right'],
  LogicalExpression:['left','right'], ObjectExpression:['properties'], ObjectProperty:['value'],
  JSXElement:['openingElement','children'], JSXOpeningElement:['attributes'],
  JSXExpressionContainer:['expression'],
}));

function javascript(ext, text, sources) {
  const plugins = [];
  if (/^\.[mc]?tsx?$/.test(ext)) plugins.push('typescript');
  if (ext.endsWith('x') || ext.endsWith('js')) plugins.push('jsx');
  const raw = new WeakMap();
  function parse(s) {
    const tree = babel.parse(s, {sourceType:'unambiguous', plugins});
    function index(node) {
      if (!node || typeof node !== 'object') return;
      if (node.type) raw.set(node, s);
      for (const key of slots.get(node.type) || []) {
        const child = node[key];
        if (Array.isArray(child)) child.forEach(index);
        else index(child);
      }
    }
    index(tree.program);
    return tree;
  }
  const slice = n => raw.get(n).slice(n.start, n.end);
  // The gaps include binding names, parameters, delimiters and control-flow keywords.
  function frame(n, fields) {
    const gaps = [];
    let start = n.start;
    for (const key of fields) {
      const children = [n[key]].flat().filter(Boolean);
      gaps.push(key, children.length);
      for (const c of children) {
        gaps.push(raw.get(n).slice(start, c.start));
        start = c.end;
      }
    }
    gaps.push(raw.get(n).slice(start, n.end));
    return JSON.stringify(gaps);
  }
  // Align independently inserted declarations by name, never by row number.
  // Unnamed statements retain their relative position in every version.
  function statements(n) {
    const items = new Map();
    let position = 0;
    for (const stmt of n.body) {
      const decl = stmt.type === 'ExportNamedDeclaration' ? stmt.declaration : stmt;
      const binding = decl?.type === 'VariableDeclaration' && decl.declarations.length === 1
        ? decl.declarations[0].id : decl?.type === 'FunctionDeclaration' ? decl.id : null;
      const id = binding?.type === 'Identifier' ? binding.name : position++;
      check(!items.has(id));
      items.set(id, stmt);
    }
    return items;
  }
  function validateBody(n, candidates) {
    const items = statements(n);
    const options = candidates.filter(c => c.type === n.type);
    check(options.length);
    // Babel stores directives and shebangs separately from body.
    const prologue = block => JSON.stringify([block.interpreter?.value, block.directives.map(d => d.value.value)]);
    check(options.some(o => prologue(n) === prologue(o)));
    const tables = options.map(statements);
    for (const table of tables) {
      const order = [...items.keys()].filter(key => table.has(key));
      check(order.length === table.size && [...table.keys()].every((key, i) => order[i] === key));
    }
    for (const [key, stmt] of items) {
      validate(stmt, tables.map(table => table.get(key)).filter(Boolean));
    }
  }
  function validate(n, candidates) {
    check(candidates.length);
    if (candidates.some(c => c.type === n.type && slice(c) === slice(n))) return;
    if (['Program', 'BlockStatement'].includes(n.type)) return validateBody(n, candidates);
    const needed = new Set();
    if (arithmetic(n, needed)) {
      const known = new Set();
      let allowed = false;
      for (const c of candidates) {
        const refs = new Set();
        if (arithmetic(c, refs)) {
          allowed = true;
          for (const ref of refs) known.add(ref);
        }
      }
      if (allowed && [...needed].every(ref => known.has(ref))) return;
    }
    const fields = slots.get(n.type);
    check(fields);
    const skeleton = frame(n, fields);
    const matches = candidates.filter(c => c.type === n.type && frame(c, fields) === skeleton);
    check(matches.length);
    for (const key of fields) {
      if (Array.isArray(n[key])) {
        n[key].forEach((child, i) => validate(child, matches.map(c => c[key][i])));
      } else if (n[key]) validate(n[key], matches.map(c => c[key]));
    }
  }
  const current = parse(text), previous = sources.map(parse);
  check(current.comments.every(c => previous.some(p => p.comments.some(
    o => c.type === o.type && c.value === o.value))));
  validate(current.program, previous.map(p => p.program));
}

try {
  const [ext, result, ...sources] = JSON.parse(fs.readFileSync(0, 'utf8'));
  if (ext === '.css') css(result, sources);
  else javascript(ext, result, sources);
} catch {
  process.exitCode = 1;
}
