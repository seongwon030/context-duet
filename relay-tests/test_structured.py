"""Conflicting lines can be independent at a narrower, named boundary."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'relay/scripts'))
import structured


def merge(ext, base, left, right):
    result = structured.candidate('src/test.' + ext, base.encode(), left.encode(), right.encode())
    return result.decode() if result is not None else None


class Structured(unittest.TestCase):
    def check(self, ext, base, first, second):
        left = base.replace(*first)
        right = base.replace(*second)
        self.assertEqual(merge(ext, base, left, right), left.replace(*second))

    def test_declarations(self):
        self.check('ts', '// stable\nexport const a: number = 1; export function b(){return 2;}\n',
                   ('= 1', '= 3'), ('return 2', 'return 4'))

    def test_same_function_local_bindings(self):
        self.check('js', 'function f(){const x=1; const y=2; return x+y;}',
                   ('x=1', 'x=3'), ('y=2', 'y=4'))

    def test_import_members(self):
        base = 'import { A } from "lib";\nconst x = 0;'
        result = merge('ts', base, base.replace(' A ', ' A, B '),
                       base.replace(' A ', ' A, C ').replace('0', '9'))
        self.assertEqual(result, 'import { A, B, C } from "lib";\nconst x = 9;')

    def test_props_and_other_edits(self):
        base = 'const a="🛒"; export const View = () => <div><Card id={1} label="카트" /></div>;'
        self.assertEqual(merge('tsx', base, base.replace('🛒', '📝').replace('{1}', '{2}'),
                               base.replace('카트', '주문')), base.replace('🛒', '📝')
                         .replace('{1}', '{2}').replace('카트', '주문'))

    def test_new_props(self):
        self.assertEqual(merge('jsx', '<X />', '<X a />', '<X b />'), '<X a b />')

    def test_css_selectors_and_properties(self):
        self.check('module.css', '.a { color:red; display:block } .b{opacity:0}',
                   ('red', 'blue'), ('block', 'flex'))
        self.check('css', '.a { color:red; } .b{opacity:0}', ('red', 'blue'), ('0', '1'))

    def test_nested_keys_keep_literals(self):
        self.check('json', '{"a":{"price":9007199254740993,"fee":0,"id":false}}\n',
                   ('"fee":0', '"fee":1'), ('false', 'true'))
        self.check('yml', '# config\napp:\n  price: 10 # retail\n  id: "01"\n',
                   ('10', '20'), ('01', '02'))

    def test_new_keys(self):
        self.assertEqual(merge('json', '{}', '{"a":1}', '{"b":2}'), '{"a":1,"b":2}')
        self.assertEqual(merge('yaml', 'name: app\n', 'name: app\na: 1\n', 'name: app\nb: 2\n'),
                         'name: app\na: 1\nb: 2\n')

    def test_sections(self):
        self.check('md', '# Title\r\n## A\r\nold\r\n## B\r\nmore\r\n',
                   ('old', 'new'), ('more', 'less'))

    def test_refuse_ambiguous_or_overlapping_changes(self):
        for case in [
            ('tsx', '<X/>', '<X a/>', '<X a={0}/>'),
            ('tsx', '<X/>', '<X a a/>', '<X b/>'),
            ('jsx', '<X {...p}/>', '<X a {...p}/>', '<X {...p} b/>'),
            ('js', 'const x=1;', 'const x=2;', 'const x=3;'),
            ('js', 'f();', 'a(); f();', 'b(); f();'),
            ('js', 'const a=1; const b=2;', 'const b=2; const a=1;', 'const a=3; const b=2;'),
            ('ts', 'import { A } from "m";', 'import { A, B as X } from "m";',
             'import { A, C as X } from "m";'),
            ('css', '.x{a:1;b:2}', '.x{a:2;a:3;b:2}', '.x{a:1;b:4}'),
            ('css', '.x{margin:0;margin-left:1px}', '.x{margin:2px;margin-left:1px}',
             '.x{margin:0;margin-left:3px}'),
            ('json', '{"a":1}', '{}', '{"a":2}'),
            ('json', '{}', '{"a":1,"a":2}', '{"b":1}'),
            ('json', '{"x":[]}', '{"x":[1]}', '{"x":[2]}'),
            ('yaml', 'x: 1\n', 'x: 2\nx: 3\n', 'x: 1\ny: 2\n'),
            ('md', '# A\nx\n', '# A\nx\n# B\n', '# A\nx\n# C\n'),
            ('md', '# A\n```\nx\n# B\ny\n```', '# A\n```\n1\n# B\ny\n```',
             '# A\n```\nx\n# B\n2\n```'),
            ('txt', 'x', 'y', 'z'),
        ]:
            with self.subTest(case=case):
                self.assertIsNone(merge(*case))

    def test_missing_and_binary(self):
        self.assertIsNone(structured.candidate('a.js', None, b'x', b'y'))
        self.assertIsNone(structured.candidate('a.json', b'{}', b'\xff', b'{}'))

    def test_validate_after_clean_text_merge(self):
        for name, source in [('a.js', 'const =;'), ('a.tsx', '<Card c c/>'),
                             ('a.yaml', 'key: 1\nkey: 2'), ('a.json', '{"a":1,"a":2}'),
                             ('a.css', 'p {color:red'), ('a.js', 'const a={x:1,"x":2};')]:
            with self.subTest(name=name, source=source), self.assertRaises(ValueError):
                structured.validate(name, source.encode())
        structured.validate('a.tsx', b'const Card = () => <X {...a} label="a" />;')
        structured.validate('a.md', b'## A\n## A')

    def test_adjacent_insertions(self):
        self.check('md', '# Title\n## Middle\nbody\n',
                   ('Title\n', 'Title\n## Start\n'), ('body\n', 'body\n## End\n'))
        self.check('ts', 'export const x = 1;\n',
                   ('export', 'import { y } from "./y";\nexport'), ('1;\n', '1;\nexport const z = 2;\n'))

    def test_new_independent_functions(self):
        root = 'export const version = 1;\n'
        left = 'export function read(){ return 1; }\n'
        right = 'export function write(){ return 2; }\n'
        self.assertEqual(merge('js', root, root + left, root + right), root + left + right)

    def test_ambiguous_replacements_and_side_effects(self):
        for case in [
            ('tsx', '<A a b/>', '<A a={run()} b/>', '<A a b={send()}/>'),
            ('tsx', '<A/>', '<A a={run()}/>', '<A b={send()}/>'),
            ('tsx', '<X/>', '<Y/>', '<X b/>'),
            ('ts', 'function f(x){return 1;}', 'function f(y){return 1;}', 'function f(x){return x;}'),
            ('js', 'const x=1; const y=2;', 'const x=bar(); const y=2;', 'const x=1; const y=foo();'),
            ('ts', 'import {A} from "lib"', 'import {A} from "other"', 'import {B} from "lib"'),
            ('css', '.x{gap:1px;row-gap:2px}', '.x{gap:3px;row-gap:2px}', '.x{gap:1px;row-gap:4px}'),
        ]:
            with self.subTest(case=case):
                self.assertIsNone(merge(*case))

    def test_independent_css_additions(self):
        self.assertEqual(merge('css', '.x{}', '.x{color:red}', '.x{display:flex}'),
                         '.x{color:red; display:flex}')

    def test_new_keys_in_indented_yaml(self):
        self.assertEqual(merge('yml', 'app:\n  a: 1\n', 'app:\n  a: 1\n  b: 2\n',
                               'app:\n  a: 1\n  c: 3\n'), 'app:\n  a: 1\n  b: 2\n  c: 3\n')

    def test_checkout_button(self):
        base = '<button type="button" className="pay">결제</button>'
        left = base.replace('>', ' data-testid="pay-now">', 1)
        right = base.replace('>', ' aria-label="바로 결제">', 1)
        self.assertEqual(merge('tsx', base, left, right),
                         '<button type="button" className="pay" data-testid="pay-now" '
                         'aria-label="바로 결제">결제</button>')
        self.assertEqual(merge('css', '.pay { padding: 12px; }',
                               '.pay { padding: 12px; border-radius: 4px; }',
                               '.pay { padding: 12px; background: blue; }'),
                         '.pay { padding: 12px; border-radius: 4px; background: blue; }')

    def test_keep_jsx_binding_and_element_identity(self):
        self.assertIsNone(merge('tsx', 'const F = (x) => <X />;', 'const F = (y) => <X />;',
                                'const F = (x) => <X name={x} />;'))
        self.assertIsNone(merge('tsx', '<><Row /></>', '<><Row /><Row /></>', '<><Row id="1" /></>'))

    def test_preserve_utf8_bom_css(self):
        self.check('css', '\ufeff.x{color:red;padding:0}', ('red', 'blue'), ('0', '2px'))

    def test_keyed_rows_cannot_receive_other_rows_changes(self):
        self.assertIsNone(merge('tsx', '<><Row key="a" /><Row key="b" /></>',
                                '<><Row key="b" /><Row key="a" /></>',
                                '<><Row key="a" count={1} /><Row key="b" /></>'))

    def test_local_rename_cannot_break_new_reference(self):
        self.assertIsNone(merge('js', 'function f(){const x=1; return 2;}',
                                'function f(){const y=1; return 2;}',
                                'function f(){const x=1; return x;}'))

    def test_border_axis_and_shorthand_conflict(self):
        self.assertIsNone(merge('css', '.a{}', '.a{border-top:2px solid blue}', '.a{border-color:red}'))
