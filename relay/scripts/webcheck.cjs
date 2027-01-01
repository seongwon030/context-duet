// Executed only in the no-network, disposable validation sandbox.
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const {createRequire, isBuiltin} = require('node:module');
const {parse} = require('@babel/parser');
const {viteAliases, tsConfig} = require('./aliases.cjs');
const viteConfigs = ['js','mjs','ts','cjs','mts','cts'].map(ext => 'vite.config.' + ext);
const [names, edits, removed] = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const files = new Set(names);
const changed = new Set(edits);
const deleted = Object.fromEntries(edits.filter(name => !files.has(name)).map(name => [name, true]));
const source = /\.[cm]?[jt]sx?$/i;
const relative = (file) => path.relative(process.cwd(), file);
function localPackage(file, pkg) {
  const dirs = createRequire(path.resolve(file)).resolve.paths(pkg) || [];
  const found = dirs.find(dir => dir.startsWith(process.cwd() + path.sep) &&
                         fs.existsSync(path.join(dir, pkg)));
  return found && path.join(found, pkg);
}

// Resolve ordinary subpaths without executing a package. An import-only
// export may be invisible to require.resolve, so inspect that map locally.
function subpathExists(file, id, pkg, dir) {
  const sub = id.slice(pkg.length);
  if (sub.split('/').includes('..')) return false;
  try {
    const resolved = createRequire(path.resolve(file)).resolve(id);
    return resolved.startsWith(fs.realpathSync(dir) + path.sep);
  } catch {
    try {
      const map = JSON.parse(fs.readFileSync(path.join(dir, 'package.json'), 'utf8')).exports;
      const key = '.' + sub;
      const pattern = Object.keys(map).filter(k => k.includes('*')).sort((a,b) => b.length-a.length)
        .find(k => key.startsWith(k.split('*')[0]) && key.endsWith(k.split('*')[1]));
      let value = Object.hasOwn(map, key) ? map[key] : map[pattern];
      while (value && typeof value === 'object') {
        value = value[Object.keys(value).find(k => ['import', 'node', 'default'].includes(k))];
      }
      if (typeof value !== 'string' || !value.startsWith('./')) return false;
      if (pattern && !Object.hasOwn(map, key)) {
        const [head, tail] = pattern.split('*');
        value = value.replaceAll('*', () => key.slice(head.length, key.length-tail.length));
      }
      const target = path.resolve(dir, value);
      return target.startsWith(dir + path.sep) && fs.statSync(target).isFile();
    } catch { return false; }
  }
}

function compiler(config) {
  const installed = localPackage(config, 'typescript');
  if (!installed) throw new Error('Missing project compiler');
  return createRequire(path.resolve(config))(installed);
}
const projects = new Map();

function nearest(file, options, deleted = {}) {
  let dir = path.dirname(file);
  while (true) {
    for (const name of options) {
      const candidate = path.join(dir, name);
      if (files.has(candidate) || Object.hasOwn(deleted, candidate)) return candidate;
    }
    if (dir === '.') return null;
    dir = path.dirname(dir);
  }
}

// Follow solution-style tsconfig references as well as ordinary projects.
// Use the project's own compiler and its full diagnostics. Never emit files.
function typecheck(config) {
  const full = path.resolve(config);
  if (!files.has(relative(full))) process.exit(7);
  if (projects.has(full)) return;
  let ts;
  try { ts = compiler(config); }
  catch { process.exit(4); }
  const parsed = ts.getParsedCommandLineOfConfigFile(full, {noEmit: true, noCheck: false}, {
    ...ts.sys, onUnRecoverableConfigFileDiagnostic() { process.exit(7); },
  });
  if (!parsed || parsed.errors.length) process.exit(7);
  projects.set(full, parsed.options);
  for (const ref of parsed.projectReferences || []) typecheck(ts.resolveProjectReferencePath(ref));
  const roots = new Set(parsed.fileNames);
  // A changed TS file can sit outside include, or be newly excluded by the edit.
  for (const edit of edits) {
    if (files.has(edit) && /\.[mc]?tsx?$/.test(edit) && !projects.has(path.resolve(edit)) &&
        nearest(edit, ['tsconfig.json']) === relative(full)) roots.add(path.resolve(edit));
  }
  if (!roots.size) return;
  const program = ts.createProgram([...roots], parsed.options);
  for (const item of program.getSourceFiles()) {
    if (files.has(relative(item.fileName))) projects.set(path.resolve(item.fileName), parsed.options);
  }
  if (ts.getPreEmitDiagnostics(program).some(d => d.category === ts.DiagnosticCategory.Error)) {
    process.exit(5);
  }
}

function settings(name) {
  if (projects.has(path.resolve(name))) return projects.get(path.resolve(name));
  const config = nearest(name, ['tsconfig.json', 'jsconfig.json']);
  if (!config) return {};
  if (projects.has(path.resolve(config))) return projects.get(path.resolve(config));
  let options;
  try {
    const ts = compiler(config);
    options = ts.readConfigFile(config, ts.sys.readFile).config.compilerOptions || {};
  } catch {
    try { options = tsConfig(fs.readFileSync(config, 'utf8')); }
    catch { if (changed.has(name)) process.exit(7); return {}; }
  }
  return {...options, pathsBasePath: path.dirname(config),
          baseUrl: options.baseUrl === undefined ? undefined : path.resolve(path.dirname(config), options.baseUrl)};
}

function moduleInfo(name) {
  const text = fs.readFileSync(name, 'utf8');
  const plugins = ['decorators-legacy', 'importAttributes'];
  if (/\.[cm]?tsx?$/i.test(name)) plugins.push(['typescript', {dts: name.endsWith('.d.ts')}]);
  if (!/\.[cm]?ts$/i.test(name)) plugins.push('jsx');
  const tree = parse(text, {sourceType: 'unambiguous', plugins, allowReturnOutsideFunction: true});
  const imports = [], provided = new Set();
  let open = false;
  for (const n of tree.program.body) {
    if (n.source) {
      const fields = [];
      for (const item of n.specifiers || []) {
        const key = item.imported || item.local;
        if (item.type === 'ImportDefaultSpecifier') fields.push('default');
        else if (['ImportSpecifier', 'ExportSpecifier'].includes(item.type)) fields.push(key.name || key.value);
      }
      imports.push([n.source.value, fields, n.type === 'ExportAllDeclaration']);
    }
    if (n.type === 'ExportDefaultDeclaration') provided.add('default');
    if (n.type === 'TSExportAssignment') open = true;
    if (n.type === 'ExportNamedDeclaration') {
      for (const item of n.specifiers) provided.add(item.exported.name || item.exported.value);
      const decl = n.declaration;
      if (decl?.id) provided.add(decl.id.name);
      for (const item of decl?.declarations || []) {
        if (item.id.name) provided.add(item.id.name);
        else open = true;
      }
    }
  }
  const todo = [tree.program];
  while (todo.length) {
    const n = todo.pop();
    if (n.type === 'CallExpression' && (n.callee.type === 'Import' ||
        (n.callee.type === 'Identifier' && n.callee.name === 'require')) &&
        n.arguments[0]?.type === 'StringLiteral') imports.push([n.arguments[0].value, []]);
    if (n.type === 'MemberExpression' && (n.object.name === 'exports' ||
        (n.object.name === 'module' && n.property.name === 'exports'))) open = true;
    for (const item of Object.values(n)) {
      if (Array.isArray(item)) {
        for (const child of item) if (child?.type) todo.push(child);
      } else if (item?.type) todo.push(item);
    }
  }
  return {imports, provided, open, stars: [], aliases: viteAliases(tree.program)};
}

const extensions = ['.ts','.tsx','.mts','.cts','.js','.jsx','.mjs','.cjs','.json','.d.ts','.css'];
function expand(roots) {
  const paths = [];
  for (const stem of roots) {
    if (stem === '..' || stem.startsWith('../') || path.isAbsolute(stem) || stem.includes('\\')) process.exit(3);
    paths.push(stem);
    const base = stem.replace(/\.[mc]?jsx?$/, '');
    for (const ext of extensions) paths.push(base + ext, base + '/index' + ext);
  }
  return paths;
}

function candidates(name, id, options, vite) {
  if (id.startsWith('.')) return expand([path.join(path.dirname(name), id)]);
  if (id.startsWith('/')) return expand([id.slice(1), path.join('public', id.slice(1))]);
  for (const [prefix, target] of modules.get(vite)?.aliases || []) {
    if (prefix === null) process.exit(3);
    if (id === prefix || id.startsWith(prefix + '/')) {
      if (!target) process.exit(3);
      return expand([path.join(path.dirname(vite), target + id.slice(prefix.length))]);
    }
  }
  const patterns = options.paths || {};
  let key = id, middle = '';
  if (!Object.hasOwn(patterns, id)) {
    let longest = -1;
    for (const pattern of Object.keys(patterns)) {
      const [start, end] = pattern.split('*');
      if (end === undefined || start.length <= longest || id.length < start.length + end.length ||
          !id.startsWith(start) || !id.endsWith(end)) continue;
      longest = start.length;
      key = pattern;
      middle = id.slice(start.length, id.length - end.length);
    }
  }
  if (Object.hasOwn(patterns, key)) {
    const base = options.baseUrl || options.pathsBasePath || '.';
    const possible = expand(patterns[key].map(target => relative(path.resolve(base, target.replace('*', () => middle)))));
    if (key !== '*' || possible.some(p => files.has(p) || changed.has(p))) return possible;
  }
  if (options.baseUrl) {
    const possible = expand([relative(path.resolve(options.baseUrl, id))]);
    if (possible.some(p => files.has(p) || changed.has(p))) return possible;
  }
  return [];
}

const configs = new Set();
for (const edit of edits) {
  for (let dir = path.dirname(edit); ; dir = path.dirname(dir)) {
    const config = path.join(dir, 'tsconfig.json');
    if (files.has(config)) configs.add(config);
    if (dir === '.') break;
  }
}
if (edits.some(name => name.endsWith('tsconfig.json') && !files.has(name))) process.exit(7);
for (const config of configs) typecheck(config);
const modules = new Map();
for (const name of names) {
  if (!source.test(name)) continue;
  try { modules.set(name, moduleInfo(name)); }
  catch { if (changed.has(name)) process.exit(2); }
}
// Track wildcard re-exports. A renamed API can break an unchanged caller
// through several otherwise unchanged index modules.
function follows(name, field, seen = new Set()) {
  if (seen.has(name)) return false;
  seen.add(name);
  const info = modules.get(name);
  if (field === null ? changed.has(name) : !info || info.open || info.provided.has(field)) return true;
  return field !== 'default' && !!info?.stars.some(target => follows(target, field, seen));
}

const edges = [];
for (const [name, info] of modules) {
  if (!info.imports.length) continue;
  const options = settings(name);
  const manifest = nearest(name, ['package.json'], removed);
  const vite = nearest(name, viteConfigs);
  const relevant = changed.has(name) || changed.has(manifest) || changed.has(nearest(name, viteConfigs, deleted)) ||
                   changed.has(nearest(name, ['tsconfig.json', 'jsconfig.json'], deleted));
  for (const [raw, fields, star] of info.imports) {
    const id = raw.split('?')[0];
    const paths = candidates(name, id, options, vite);
    if (!paths.length) {
      if (star) info.open = true;
      if (!relevant) continue;
      if (isBuiltin(id) || id.startsWith('virtual:') || id.startsWith('node:')) continue;
      // Package exports may provide only ESM entries. Check installation
      // without importing, evaluating, or selecting a CommonJS condition.
      const pkg = id.split('/').slice(0, id.startsWith('@') ? 2 : 1).join('/');
      const dir = localPackage(name, pkg);
      if (removed[manifest]?.includes(pkg) || !dir ||
          (pkg !== id && !subpathExists(name, id, pkg, dir))) process.exit(6);
      continue;
    }
    const target = paths.find(p => files.has(p));
    if (!target) {
      if (relevant || paths.some(p => changed.has(p))) process.exit(3);
      continue;
    }
    if (star) info.stars.push(target);
    edges.push({target, fields, relevant});
  }
}
for (const {target, fields, relevant} of edges) {
  if (!relevant && !follows(target, null)) continue;
  if (source.test(target) && !modules.has(target)) process.exit(2);
  if (fields.some(f => !follows(target, f))) process.exit(3);
}
