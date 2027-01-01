"""Run real module checks, tsc, npm and registered builds against disposable copies."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

import test_relay

sys.path.insert(0, str(test_relay.SCRIPT.parent))
import backups
import protect
import safety


@unittest.skipUnless(sys.platform == 'darwin' and shutil.which('node'), 'macOS and Node required')
class WebCheck(unittest.TestCase):
    git = test_relay.RelayTests.git

    def setUp(self):
        test_relay.RelayTests.setUp(self)
        self.root = self.root.resolve()
        self.store.mkdir(mode=0o700)
        self.put('.gitignore', 'node_modules/\n')
        env = patch.dict(os.environ, self.env, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def put(self, name, text):
        path = self.root/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def install_typescript(self):
        ts = subprocess.check_output(['node','-p','require.resolve("typescript")'],
                                     cwd=test_relay.SCRIPT.parent, text=True).strip()
        shutil.copytree(Path(ts).parents[1], self.root/'node_modules/typescript')

    def check(self, name, new):
        path = self.root/name
        old = path.read_bytes() if path.exists() else None
        safety.validate(self.root, self.store, {name:(old, new, 0o644)}, duet=True)()

    def test_alias_assets_and_deleted_asset(self):
        self.put('jsconfig.json', '{"compilerOptions":{"paths":{"@/*":["./src/*"]}}}')
        self.put('src/button.module.css', '.ok { color: red }')
        self.put('src/logo.svg', '<svg/>')
        self.put('src/data.json', '{}')
        code = b"""import styles from '@/button.module.css'
import logo from './logo.svg?url'
import data from './data.json'
export const View = () => <img src={logo} className={styles.ok}/>"""
        self.check('src/card.jsx', code)
        self.put('src/card.jsx', code.decode())
        with self.assertRaisesRegex(ValueError, '의존성'):
            self.check('src/logo.svg', None)
        with self.assertRaisesRegex(ValueError, '의존성'):
            self.check('src/card.jsx', b"import '@/absent.css'")

    def test_missing_imports_and_exports_block_js(self):
        self.put('api.js', 'export function total(){}')
        self.put('other.js', 'import bad from "./absent"')
        self.check('cart.jsx', b'import {total} from "./api"')
        for code in (b'import {typo} from "./api"', b'const f = () => import("./absent")',
                     b'export {total} from "./other-path"', b'const x = <a>'):
            with self.subTest(code=code), self.assertRaises(ValueError):
                self.check('cart.jsx', code)
        self.put('cart.jsx', 'import {total as sum} from "./api"')
        with self.assertRaisesRegex(ValueError, '의존성'):
            self.check('api.js', b'export function price(){}')

    def test_typecheck_checks_unchanged_callers_using_local_config(self):
        self.put('tsconfig.json', '{"compilerOptions":{"strict":true,"paths":{"@/*":["./src/*"]}}}')
        self.put('src/api.ts', 'export const price = (n:number) => n')
        self.put('src/ui.ts', "import {price} from '@/api'; price(5)")
        with self.assertRaisesRegex(ValueError, 'typescript'):
            self.check('src/api.ts', b'export const price = (n:string) => n')
        self.install_typescript()
        self.check('src/api.ts', b'export const price = (n:number) => n * 2')
        with self.assertRaisesRegex(ValueError, '타입'):
            self.check('src/api.ts', b'export const price = (n:string) => n')
        self.assertFalse((self.root/'src/api.js').exists())

    def test_registered_build_can_read_local_packages_without_writing_original(self):
        self.put('node_modules/example/index.js', 'module.exports=42')
        self.put('package.json', '{"scripts":{"build":"node build.cjs"}}')
        self.put('build.cjs', """if(require("example")!==42) process.exit(1)
const fs = require("fs")
fs.writeFileSync("artifact","copy")
if (fs.readFileSync("home.txt","utf8") !== "ok") process.exit(2)""")
        protect.save(self.store, dict(scope=backups.scope(self.root),
                                     argv=[shutil.which('npm'),'run','build']), safety.CONFIG)
        self.check('home.txt', b'ok')
        self.assertFalse((self.root/'artifact').exists())
        with self.assertRaisesRegex(ValueError, '프로젝트 테스트'):
            self.check('home.txt', b'bad')

    def test_offline_lock_without_scripts_rejects_dirty_original(self):
        import webcheck
        old = b'{"name":"fixture","version":"1.0.0"}'
        new = b'{"name":"fixture","version":"2.0.0","scripts":{"postinstall":"exit 1"}}'
        self.put('package.json', old.decode())
        self.put('package-lock.json','{"lockfileVersion":3,"packages":{"":{"version":"1.0.0"}}}')
        self.git('add','.')
        self.git('commit','-qm','lock')
        changes = {'package.json':(old,new,0o644)}
        webcheck.prepare_lock(self.root,changes)
        origin, generated, _ = changes['package-lock.json']
        self.assertEqual(json.loads(generated)['packages']['']['version'], '2.0.0')
        self.assertEqual((self.root/'package-lock.json').read_bytes(),origin)
        self.put('package-lock.json', '{}')
        with self.assertRaisesRegex(ValueError, 'package-lock'):
            webcheck.prepare_lock(self.root,{'package.json':(old,new,0o644)})

    def test_config_excludes_changed_file_does_not_disable_type_check(self):
        self.put('tsconfig.json', '{"include":["src"], "compilerOptions":{"noCheck":true}}')
        self.put('src/main.ts', 'export const total = 3')
        self.install_typescript()
        with self.assertRaisesRegex(ValueError, '타입'):
            self.check('outside.ts', b'export const n: number = "incorrect"')

    def test_global_packages_cannot_mask_missing_local_dependencies(self):
        with self.assertRaisesRegex(ValueError, '의존성'):
            self.check('main.js', b'import "typescript"')

    def test_matching_import_through_star_reexport(self):
        self.put('api.js', 'export const n = 3')
        self.put('index.js', 'export * from "./api"')
        self.put('main.js', 'import { n } from "./index"')
        self.check('api.js', b'export const n = 10')
        with self.assertRaisesRegex(ValueError, '의존성'):
            self.check('api.js', b'export const m = 10')

    def test_registered_build_cannot_modify_local_package(self):
        self.put('node_modules/example/index.js', 'module.exports = 42')
        self.put('build.cjs', 'require("fs").writeFileSync(require.resolve("example"),"changed")')
        protect.save(self.store, dict(scope=backups.scope(self.root),
                                     argv=[shutil.which('node'),'build.cjs']), safety.CONFIG)
        with self.assertRaisesRegex(ValueError, '프로젝트 테스트'):
            self.check('home.txt', b'ok')
        self.assertEqual((self.root/'node_modules/example/index.js').read_text(), 'module.exports = 42')

    def test_removed_dependency_cannot_pass_using_stale_installation(self):
        self.put('package.json', '{"dependencies":{"example":"1.0.0"}}')
        self.put('node_modules/example/index.js', 'module.exports = 42')
        self.put('main.js', 'import example from "example"')
        with self.assertRaisesRegex(ValueError, '의존성'):
            self.check('package.json', b'{"dependencies":{}}')

    def test_untracked_dependencies_do_not_count_against_source_budget(self):
        (self.root/'.gitignore').unlink()
        self.put('node_modules/unused/.env', 'private')
        self.put('node_modules/unused/module.js', 'export const value = 1')
        self.check('main.js', b'export const total = 10')

    def test_solution_reference_checks_neighboring_project_callers(self):
        self.install_typescript()
        self.put('tsconfig.json', '{"files":[],"references":[{"path":"./api"},{"path":"./ui"}]}')
        self.put('api/tsconfig.json', '{}')
        self.put('ui/tsconfig.json', '{}')
        self.put('api/index.ts', 'export const total = (n:number) => n')
        self.put('ui/cart.ts', 'import {total} from "../api"; total(10)')
        with self.assertRaisesRegex(ValueError, '타입'):
            self.check('api/index.ts', b'export const total = (n:string) => n')

    def test_package_subpath(self):
        self.put('node_modules/local/index.js','module.exports=1')
        with self.assertRaisesRegex(ValueError,'의존성'):
            self.check('main.js', b'import "local/missing"')

    def test_lock_overlay_is_bound_to_current_bytes(self):
        import webcheck
        src = b'{"name":"shop","version":"1.0.0"}'
        new = src.replace(b'1.0.0',b'1.0.1')
        lock = self.root/'package-lock.json'
        lock.write_bytes(b'{"lockfileVersion":3,"packages":{"":{"version":"1.0.0"}}}')
        expected = [backups.digest(lock.read_bytes()),lock.stat().st_mode & 0o777]
        changes={'package.json':(src,new,0o644)}
        webcheck.prepare_lock(self.root,changes,expected)
        self.assertIn('package-lock.json',changes)
        lock.write_bytes(b'{}')
        with self.assertRaises(ValueError):webcheck.prepare_lock(self.root,changes,expected)

    def test_removed_manifest(self):
        self.put('node_modules/local/index.js','module.exports=1')
        self.put('package.json','{"dependencies":{"local":"1"}}')
        self.put('src/main.js','import "local"')
        with self.assertRaisesRegex(ValueError,'의존성'):
            self.check('package.json', None)

    def test_import_only_export_subpath(self):
        self.put('node_modules/local/package.json','{"exports":{"./*":{"import":"./esm/*.mjs"}}}')
        self.put('node_modules/local/esm/feature.mjs','throw Error("never execute")')
        self.check('main.js', b'import "local/feature"')
        with self.assertRaisesRegex(ValueError,'의존성'):
            self.check('main.js', b'import "local/missing"')

    def test_vite_alias_without_tsconfig_checks_unchanged_callers(self):
        self.put('web/vite.config.mjs', """
          import {fileURLToPath} from 'node:url'
          throw Error('must not run')
          export default {resolve:{alias:{'@':fileURLToPath(new URL('./src',import.meta.url))}}}
        """)
        self.put('web/src/api.js', 'export const fee=1')
        self.check('web/ui.js', b'import {fee} from "@/api"')
        self.put('web/ui.js', 'import {fee} from "@/api"')
        for name, source in [('web/src/api.js', None), ('web/src/api.js', b'export const cost=2'),
                             ('web/ui.js', b'import "@other/api"'), ('web/vite.config.mjs', None),
                             ('web/vite.config.mjs', b'export default {resolve:{alias:{"@":"./missing"}}}')]:
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, '의존성'):
                self.check(name, source)

    def test_vite_static_array_and_base_url(self):
        self.put('jsconfig.json', '{"compilerOptions":{"baseUrl":"src"}}')
        self.put('vite.config.ts', """import path from 'node:path'
            import {defineConfig} from 'vite'
            export default defineConfig({resolve:{alias:[{find:"~",replacement:path.resolve(__dirname,"src")}]}})
        """)
        self.put('src/api.js', 'export const fee=1')
        self.check('view.js', b'import {fee} from "~/api"; import "api.js"')
        with self.assertRaisesRegex(ValueError, '의존성'):
            self.check('view.js', b'import "unknown"')

    def test_vite_ambiguous_aliases_do_not_fall_through_to_ts_paths(self):
        self.put('jsconfig.json', '{"compilerOptions":{"paths":{"@/*":["src/*"]}}}')
        self.put('src/api.js', 'export const fee=1')
        for config in (
            "const resolve=()=>'/missing'; export default {resolve:{alias:{'@':resolve(__dirname,'src')}}}",
            "export default {resolve:{alias:[{find:/^@/,replacement:'./missing'},{find:'@',replacement:'./src'}]}}",
            "export default {resolve:{alias:{'@':'./src','@':'./missing'}}}",
        ):
            self.put('vite.config.mjs', config)
            with self.subTest(config=config), self.assertRaisesRegex(ValueError, '의존성'):
                self.check('app.js', b'import {fee} from "@/api"')

    def test_paths_catch_all_falls_back_to_package_check(self):
        self.put('jsconfig.json', '{"compilerOptions":{"paths":{"*":["src/*"],"missing":["src/other"]}}}')
        self.put('package.json', '{"dependencies":{"lib":"1","missing":"1"}}')
        self.put('node_modules/lib/index.js', 'module.exports=1')
        self.put('node_modules/missing/index.js', 'module.exports=2')
        self.check('app.js', b'import "lib"')
        for name in [b'import "missing"', b'import "other"']:
            with self.assertRaisesRegex(ValueError, '의존성'):
                self.check('app.js', name)
        self.put('src/lib.js', 'export const cost=1')
        with self.assertRaisesRegex(ValueError, '의존성'):
            self.check('app.js', b'import {fee} from "lib"')
