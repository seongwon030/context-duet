"""Project-level contracts, grouping, and lossless structural merges."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'relay/scripts'))
import reconcile

import project_analysis as project


def edit(old, new):
    return old, new, old, 0o644


class Analysis(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        subprocess.run(['git', 'init', '-q'], cwd=self.root, check=True)

    def scan(self, rows, **updates):
        return project.analyze(self.root, rows, {**{k: v[1] for k,v in rows.items()}, **updates})

    def test_unchanged_barrel_bridges_changed_files(self):
        (self.root/'index.ts').write_text('export {fee} from "./fee";')
        rows = {'fee.ts': edit(b'export const fee=1', b'export const fee=2'),
                'app.ts': edit(None, b'import {fee} from "./index"; export const sum=fee+1;'),
                'docs.md': edit(None, b'unchanged graph')}
        result = self.scan(rows)
        self.assertEqual(result['errors'], [])
        self.assertIn(['app.ts', 'fee.ts'], result['groups'])
        self.assertEqual(project.independent(result, {'fee.ts'}), {'docs.md'})

    def test_old_link_still_groups_disputed_side(self):
        rows = {'fee.js': edit(b'export const fee=1', b'export const fee=2'),
                'app.js': (b'', b'import {fee} from "./fee"', b'export const other=1', 0o644)}
        self.assertEqual(project.analyze(self.root, rows, {})['groups'], [['app.js','fee.js']])

    def test_stale_export_and_field(self):
        (self.root/'ui.jsx').write_text('import {quote} from "./api"; export const View=()=> <b>{quote().totalCents}</b>')
        old = b'export function quote(){return {totalCents:123}}'
        for new in (old.replace(b'quote', b'price'), old.replace(b'Cents', b'Dollars')):
            result = self.scan({'api.js': edit(old, new), 'docs.md': edit(None, b'hello')})
            self.assertTrue(result['errors'])
            self.assertEqual(result['blocked'], ['api.js'])
            self.assertNotIn('totalCents', str(result))

    def test_units_without_text_conflict(self):
        for source in (b'export const totalCents=order.totalDollars;',
                       b'export const reply={timeoutMs:delaySeconds};',
                       b'const shippingCents=5; const total=subtotalCents / 100 + shippingCents;',
                       b'export function cost(totalCents){return totalCents+feeDollars;}'):
            rows = {'api.ts': edit(None,source)}
            self.assertIn('단위', str(self.scan(rows)['errors']))
        self.assertFalse(self.scan({'api.ts':edit(None,b'export const totalCents=order.totalDollars * 100;')})['errors'])

    def test_field_type_and_css_binding(self):
        (self.root/'view.tsx').write_text('import {quote} from "./api"; const View=()=> <b className="price">{quote().total.toFixed(2)}</b>')
        rows = {'api.ts': edit(b'export function quote(){return {total:1}}',
                               b'export function quote(){return {total:"1"}}'),
                'view.css': edit(b'.price {color:red}', b'.total {color:blue}')}
        result = self.scan(rows)
        self.assertEqual(result['groups'], [['api.ts', 'view.css']])
        self.assertIn('타입', str(result['errors']))
        self.assertIn('CSS', str(result['errors']))

    def test_missing_dependency_and_lock_mismatch(self):
        (self.root/'package-lock.json').write_text('{"packages":{"":{"dependencies":{"lib":"1.0.0"}}}}')
        rows = {'package.json': edit(b'{}', b'{"dependencies":{"lib":"2.0.0"}}'),
                'app.js': edit(None, b'import missing from "undeclared";')}
        result = self.scan(rows)
        self.assertIn('잠금', str(result['errors']))
        self.assertIn('의존성', str(result['errors']))

    def test_migration_risks(self):
        (self.root/'migrations').mkdir()
        (self.root/'migrations/003_users.sql').write_text('CREATE TABLE users(id int);')
        for name, data in [('003_new',b'SELECT 1'), ('002_late', b'SELECT 1'), ('004_bad',b'DROP TABLE users;')]:
            self.assertTrue(self.scan({'migrations/'+name+'.sql':edit(None,data)})['errors'])

    def test_linked_python_and_java(self):
        rows = {'price.py':edit(b'def fee(): return 2', b'def cost(): return 2'),
                'app.py':edit(None, b'from price import fee\nprint(fee())'),
                'Order.java':edit(None, b'class Order { int total(){return Fee.cost();} }'),
                'Fee.java':edit(b'class Fee { static int cost(){return 1;} }', b'class Fee { static int pay(){return 1;} }')}
        result = self.scan(rows)
        self.assertEqual(result['groups'], [['Fee.java','Order.java'],['app.py','price.py']])
        self.assertEqual(result['blocked'], sorted(rows))

    def test_structural_merge_preserves_disjoint_methods(self):
        for name, data in [('Test.java',b'class Test { int a(){return 1;} int b(){return 2;} }'),
                           ('test.py',b'def a(): return 1\ndef b(): return 2\n')]:
            left, right = data.replace(b'1', b'3'), data.replace(b'2', b'4')
            self.assertEqual(project.candidate(name,data,left,right),left.replace(b'2',b'4'))
            self.assertIsNone(project.candidate(name,data,left,data.replace(b'1',b'5')))

    def test_move_and_edit_requires_unique_source(self):
        old = b'export const fee=1;'
        rows = {'old.js':(old,None,old.replace(b'1',b'2'),0o644), 'new.js':edit(None,old)}
        self.assertEqual(reconcile.moves(rows)['new.js'][1], b'export const fee=2;')
        self.assertEqual(self.scan(rows)['groups'], [['new.js','old.js']])
        rows['also.js'] = edit(None,old)
        self.assertEqual(reconcile.moves(rows), rows)

    def test_repeated_sources_and_analysis_limit(self):
        rows = {f'app{i}.ts':edit(None,b'export const x=1;') for i in range(100)}
        self.assertEqual(self.scan(rows)['parsed'],1)
        with patch.object(project,'MAX_SOURCES',10):
            result = self.scan(rows)
        self.assertIn('한도', str(result['errors']))
        self.assertEqual(project.independent(result, set()),set())

    def test_invalid_and_unverified_sources_hold_without_echo(self):
        for data in [b'export const bad = ;', b'const x = import(path)']:
            result = self.scan({'app.ts':edit(None,data)})
            self.assertTrue(result['errors'])
            self.assertEqual(result['blocked'], ['app.ts'])
            self.assertNotIn('const',str(result))

    def test_jsx_css_modules(self):
        (self.root/'Card.jsx').write_text('import styles from "./card.module.css"; const Card=()=> <p className={styles.price}/>;')
        result = self.scan({'card.module.css':edit(b'.price{}',b'.value{}')})
        self.assertIn('CSS',str(result['errors']))

    def test_api_boundary_groups_unimported_client(self):
        rows = {'api.ts':edit(b'export const quote={subtotalCents:3}', b'export const quote={subtotalDollars:3}'),
                'client.ts':edit(None,b'export const read = payload => payload.subtotalCents;')}
        result = self.scan(rows)
        self.assertEqual(result['groups'], [['api.ts','client.ts']])
        self.assertTrue(result['warnings'])

    def test_exact_move_with_export_rename_and_numeric_edit(self):
        old = b'export const feeCents = 30;'
        dest = b'export const shippingCents = 30;'
        rows = {'feeCents.ts':(old,None,old.replace(b'30',b'40'),0o644),'shippingCents.ts':edit(None,dest)}
        output = project.moves(rows)
        self.assertEqual(output['shippingCents.ts'],(None,b'export const shippingCents = 40;',b'export const shippingCents = 40;',0o644))
        self.assertEqual(output['feeCents.ts'][1:3],(None,None))
        self.assertEqual(self.scan(rows)['groups'], [['feeCents.ts','shippingCents.ts']])
        rows['duplicate/shippingCents.ts'] = edit(None,dest)
        self.assertEqual(project.moves(rows),rows)
        rows.pop('duplicate/shippingCents.ts')
        rows['shippingCents.ts'] = edit(None,b'export const shippingDollars = 30;')
        self.assertEqual(project.moves(rows),rows)

    def test_version_change_with_stale_lock_resolution(self):
        (self.root/'package.json').write_text('{"dependencies":{"lib":"2.0.0"}}')
        bad = b'{"packages":{"":{"dependencies":{"lib":"2.0.0"}},"node_modules/lib":{"version":"1.0.0"}}}'
        result = self.scan({'package-lock.json':edit(None,bad)})
        self.assertTrue(result['errors'])

    def test_java_ambiguous_method_and_signature_edits_defer(self):
        old = b'class Test{ int foo(){return 1;} int foo(int n){return 2;} }'
        self.assertIsNone(project.candidate('Test.java',old,old.replace(b'1',b'3'),old.replace(b'2',b'4')))
        old = b'class Test{ int foo(){return 1;} int bar(){return 2;} }'
        self.assertIsNone(project.candidate('Test.java',old,old.replace(b'foo',b'newName'),old.replace(b'2',b'4')))

    def test_node_builtins_are_not_missing_packages(self):
        (self.root/'verify.mjs').write_text('import assert from "node:assert/strict"; import http from "node:http"; import fs from "fs";')
        self.assertFalse(self.scan({'code.mjs':edit(None,b'export const fee=2;')})['errors'])

    def test_named_numeric_leaf_still_moves_exactly(self):
        old = b'export const feeCents = 30;'
        rows = {'feeCents.ts':(old,None,old.replace(b'30',b'40'),0o644),'renamed.ts':edit(None, old)}
        self.assertEqual(project.moves(rows)['renamed.ts'][1], b'export const feeCents = 40;')

    def test_python_package_unchanged_import_bridge(self):
        (self.root/'pkg').mkdir()
        (self.root/'pkg/__init__.py').write_text('from . import charges')
        rows = {'pkg/charges.py': edit(None,b'fee=2'), 'app.py': edit(None,b'from pkg import charges')}
        result = self.scan(rows)
        self.assertFalse(result['errors'])
        self.assertEqual(result['groups'],[['app.py','pkg/charges.py']])

    def test_dependency_edge_budget(self):
        rows = {'fee.js':edit(None,b'export const fee=1;'),
                'app.js':edit(None,b'import {fee} from "./fee";')}
        with patch.object(project,'MAX_EDGES',0,create=True):
            self.assertIn('한도',str(self.scan(rows)['errors']))

    def test_symbol_move_keeps_public_contract(self):
        old = b'export function quote(){return {totalCents:100}}'
        (self.root/'ui.js').write_text('import {quote} from "./new"; console.log(quote().totalCents);')
        rows = {'old.js':edit(old,None),'new.js':edit(None,old)}
        result = self.scan(rows)
        self.assertFalse(result['errors'])
        self.assertEqual(result['groups'],[['new.js','old.js']])

    def test_new_numeric_use_of_unchanged_string_response(self):
        (self.root/'api.js').write_text("export const quote={total:'3'}")
        old = b'import {quote} from "./api.js"; quote.total.trim()'
        new = b'import {quote} from "./api.js"; quote.total.toFixed(2)'
        result = self.scan({'ui.js': edit(old, new), 'docs.md': edit(None, b'guide')})
        self.assertIn('타입', str(result['errors']))
        self.assertEqual(result['blocked'], ['ui.js'])

    def test_preexisting_response_mismatch_is_not_a_new_error(self):
        old = b"export const quote={total:'3'}"
        ui = b'import {quote} from "./api.js"; quote.total.toFixed(2)'
        result = self.scan({'api.js': edit(old, old.replace(b'3', b'4')),
                            'ui.js': edit(ui, ui + b'; export const loaded = true')})
        self.assertFalse(result['errors'])

    def test_switching_provider_checks_only_current_imports(self):
        (self.root/'string.js').write_text("export const quote={total:'3'}")
        (self.root/'number.js').write_text("export const quote={total:3}")
        valid = b'import {quote} from "./number.js"; quote.total.toFixed(2)'
        invalid = valid.replace(b'number.js', b'string.js')
        self.assertIn('타입', str(self.scan({'ui.js': edit(valid, invalid)})['errors']))
        self.assertFalse(self.scan({'ui.js': edit(invalid, valid)})['errors'])
