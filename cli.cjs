#!/usr/bin/env node
'use strict';

// npm's Windows shim launches node. Resolve Python only from explicit, absolute
// PATH directories (npx also adds local project executables to the front).
const fs = require('node:fs');
const path = require('node:path');
const {spawnSync} = require('node:child_process');
const windows = process.platform === 'win32';
const env = {...process.env};
const pathKey = Object.keys(env).find(k => windows ? k.toUpperCase() === 'PATH' : k === 'PATH') || 'PATH';
const dirs = (env[pathKey] || '').split(path.delimiter).filter(p =>
  path.isAbsolute(p) && !/[\\/]node_modules[\\/]\.bin[\\/]?$/i.test(p));
env[pathKey] = dirs.join(path.delimiter);
const choices = windows ? ['python.exe', 'py.exe', 'python3.exe'] : ['python3'];
for (const name of choices) {
  for (const dir of dirs) {
    const exe = path.join(dir, name);
    try { fs.accessSync(exe, fs.constants.X_OK); } catch { continue; }
    const flags = [...(name === 'py.exe' ? ['-3'] : []), '-I', '-S', '-B', '-X', 'utf8'];
    const test = spawnSync(exe,[...flags,'-c','import sys; sys.exit(sys.version_info < (3, 9))'],
                           {env,stdio:'ignore',windowsHide:true,timeout:5000});
    if (test.status !== 0) continue;
    const child = spawnSync(exe,[...flags,path.join(__dirname,'install.py'),...process.argv.slice(2)],
                            {env,stdio:'inherit',windowsHide:true});
    if (child.error) console.error('ContextDuet:', child.error.message);
    process.exit(child.status ?? 1);
  }
}
console.error('ContextDuet requires Python 3.9+ on PATH. On Windows, install Python with its py launcher.');
process.exit(1);
