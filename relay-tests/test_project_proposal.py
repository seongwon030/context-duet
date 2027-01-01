"""Model replies are untrusted. Exercise the actual patch and parser boundaries."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'relay/scripts'))


def row(*versions):
    return (*[v.encode() if v is not None else None for v in versions], 0o644)


def edit(*texts):
    return lambda *_: {'edits': [{'id': i, 'text': text} for i, text in enumerate(texts)]}


def forbidden(*args):
    raise AssertionError('private data reached the model boundary')


class Proposal(unittest.TestCase):
    def setUp(self):
        import project_proposal
        self.api = project_proposal
        self.rows = {'cost.js': row('const fee = 1;\n', 'const fee = 2;\n', 'const fee = 3;\n')}

    def test_two_regions_keep_independent_edits_and_exclude_unchanged_code(self):
        base = """export const title = 'base';

export async function total(n: number) {
  const value = await price(n);
  if (value < 10) return 0;
  const tax = 2;
  return value + tax;
}

export const note = 'base';
"""
        a = base.replace("title = 'base'", "title = 'new'").replace('< 10', '< 20').replace('+ tax;', '+ tax + 1;')
        b = base.replace("note = 'base'", "note = 'new'").replace('return 0', 'return 5').replace('value + tax', 'value * 2 + tax')
        expected = a.replace("note = 'base'", "note = 'new'").replace('return 0', 'return 5').replace('value + tax', 'value * 2 + tax')
        calls = []
        def merge(prompt, payload):
            calls.append(json.loads(payload))
            self.assertNotIn('await price', payload)
            return edit('  if (value < 20) return 5;\n', '  return value * 2 + tax + 1;\n')()
        rows = {'cost.ts': row(base, a, b)}
        self.assertEqual(self.api.propose(rows, {}, [], None, merge), {'cost.ts': expected.encode()})
        self.assertEqual(len(calls), 1)
        self.assertEqual([h['id'] for h in calls[0]['hunks'] if h['editable']], [0, 1])

    def test_repair_one_sided_change_and_review_all_files(self):
        rows = {**self.rows, 'api.ts': row('export const feeCents = 0;', 'export const feeCents = 5;', 'export const feeCents = 0;')}
        current = {path: r[1] for path, r in rows.items()}
        rules = [{'path':'api.ts', 'variable':'feeCents', 'requirement':'500 cents'}]
        def repair(_, payload):
            data = json.loads(payload)
            self.assertEqual(data['issues'], ['unit mismatch'])
            self.assertEqual(data['rules'], rules)
            h, = [h for h in data['hunks'] if h['path'] == 'api.ts']
            self.assertEqual(h['current'], 'export const feeCents = 5;')
            return {'edits':[{'id':h['id'], 'text':'export const feeCents = 500;'}]}
        fixed = self.api.propose(rows, current, rules, ['unit mismatch'], repair)
        self.assertEqual(fixed, {'api.ts': b'export const feeCents = 500;'})
        def review(_, payload):
            data = json.loads(payload)
            self.assertEqual(data['mode'], 'review')
            self.assertEqual({h['current'] for h in data['hunks']}, {'const fee = 2;\n', 'export const feeCents = 500;'})
            return {'approve':True}
        current.update(fixed)
        self.assertTrue(self.api.review(rows, current, rules, review))
        for response in ({'approve':1}, {'approve':True, 'edits':[]}, {'approve':False}, {}, None):
            self.assertFalse(self.api.review(rows, current, rules, lambda *_: response))
        self.assertFalse(self.api.review(rows, {}, rules, review))

    def test_compositions_in_multiple_languages(self):
        examples = [
            ('card.tsx', 'const Card = () => <div className="a" title="b" />;\n', '"a"', '"x"', '"b"', '"y"'),
            ('card.css', '.card { color: red; display: block; }\n', 'red', 'navy', 'block', 'flex'),
            ('cost.py', 'def fee(n):\n    return n * 2 + 3\n', '2', '4', '3', '5'),
            ('Cost.java', 'class Cost { int fee(int n) { return n * 2 + 3; } }\n', '2', '4', '3', '5'),
            ('charge.js', 'async function bill(n) { const x = await price(n); return x + 1; }\n', 'price(n)', 'sale(n)', '1', '2'),
        ]
        for path, base, k1, v1, k2, v2 in examples:
            with self.subTest(path=path):
                a, b = base.replace(k1, v1), base.replace(k2, v2)
                merged = a.replace(k2, v2)
                result = self.api.propose({path:row(base, a, b)}, {}, [], None, edit(merged.splitlines(True)[-1]))
                self.assertEqual(result, {path: merged.encode()})

    def test_actions_unknown_names_and_code_injection_are_rejected(self):
        attacks = {
            'x.ts': ['fetch("x")', 'require("fs")', 'fee + secret', 'new Foo()', '2; run()', '2 /* comment */', '2; while(true){}'],
            'x.py': ['eval("x")', '2; print(42)', 'bill + unknown'],
            'X.java': ['Runtime.getRuntime().exec("bad")', '2; attack()'],
            'x.css': ['url(https://example.com)', '2; color: red'],
            'x.tsx': ['<script />', '<div onClick={foo} />']
        }
        for path, values in attacks.items():
            template = {'x.py':'fee = @\n', 'X.java':'class X { int fee = @; }\n', 'x.css':'.a { flex: @; }\n'}.get(path, 'const fee = @;\n')
            rows = {path:row(*(template.replace('@', v) for v in '123'))}
            for value in values:
                with self.subTest(value=value):
                    self.assertEqual(self.api.propose(rows, {}, [], None, edit(template.replace('@', value))), {})

    def test_partial_duplicate_or_foreign_edits_fail_atomically(self):
        rows = {**self.rows, 'other.js':self.rows['cost.js']}
        valid = {'id':0, 'side':'claude'}
        for entries in ([valid], [valid, valid], [valid, {'id':2,'side':'codex'}],
                        [valid, {'id':True,'side':'codex'}], [valid, {'id':1,'path':'other.js','side':'codex'}]):
            self.assertEqual(self.api.propose(rows, {}, [], None, lambda *_:{'edits':entries}), {})
        selected = self.api.propose(self.rows, {}, [], None, lambda *_: {'edits':[valid]})
        self.assertEqual(selected, {'cost.js':b'const fee = 3;\n'})

    def test_private_unsupported_or_oversized_inputs_never_leave(self):
        for text in ('"/root.txt"', '"/etc"', 'secret = "hello"', '"/Users/someone/demo"', '"C:\\Users\\me"', 'x' * 17000, 'a@example.org'):
            data = {'cost.js':row('a', 'b', text)}
            self.assertEqual(self.api.propose(data, {}, [], None, forbidden), {})
            self.assertFalse(self.api.review(data, {'cost.js':b'b'}, [], forbidden))
        for path in ('../cost.js', '/tmp/cost.js', 'config.json', '.env.js'):
            self.assertEqual(self.api.propose({path:self.rows['cost.js']}, {}, [], None, forbidden), {})
        self.assertEqual(self.api.propose(self.rows, {}, [{'path':'cost.js','variable':'fee','requirement':'token=oops'}], None, forbidden), {})

    def test_join_added_declarations_without_inventing_bindings_or_repeating_actions(self):
        base = 'function pay(n) { return n; }\n'
        a = 'function pay(n) { const tax = n * 0.2; return n + tax; }\n'
        b = 'function pay(n) { const discount = 5; return n - discount; }\n'
        rows = {'pay.ts': row(base, a, b)}
        merged = 'function pay(n) { const discount = 5; const tax = n * 0.2; return n + tax - discount; }\n'
        self.assertEqual(self.api.propose(rows, {}, [], None, edit(merged)), {'pay.ts': merged.encode()})
        for extra in ('const x = 5;', 'pay(10);', 'const fn = () => 2;', '"use strict";'):
            self.assertEqual(self.api.propose(rows, {}, [], None, edit(merged.replace('{', '{ ' + extra))), {})

    def test_reject_model_removal_and_inserted_directives(self):
        a = 'total = 2\nfee = 3\n'
        b = 'total = 5\nfee = 7\n'
        rows = {'pay.py': row('total = 0\nfee = 0\n', a, b)}
        for attack in ('total = 6\n', '# coding: utf-7\ntotal = 2\nfee = 7\n'):
            self.assertEqual(self.api.propose(rows, {}, [], None, edit(attack)), {})
        for path in ('tests/pay.js', 'src/pay.test.js', 'verify.py'):
            self.assertEqual(self.api.propose({path:self.rows['cost.js']}, {}, [], None, forbidden), {})

    def test_repair_cannot_erase_unrelated_original_or_add_malformed_actions(self):
        base = 'const original = 12;\nconst tax = 1;\n'
        current = base.replace('tax = 1', 'tax = 2')
        rows = {'pay.js':row(base, current, base)}
        for bad in ('const original = 0;\nconst tax = 3;\n', 'const fee = 0;\n', 'const tax = 3;\nprocess.exit(0);\n'):
            self.assertEqual(self.api.propose(rows, {'pay.js':current.encode()}, [], ['check failed'], edit(bad)), {})

    def test_split_secrets_and_repeated_context_never_leave(self):
        data = {'cost.js':row(*['const password =\n  "' + word + '";\n' for word in ('old', 'left', 'right')])}
        self.assertEqual(self.api.propose(data, {}, [], None, forbidden), {})
        common = '/* unchanged */\n' * 220
        rows = {'cost.js':row(*(v + common for v in ('const x = 1;\n','const x = 2;\n','const x = 3;\n')))}
        def answer(_, payload):
            self.assertNotIn('unchanged', payload)
            return {'edits':[{'id':0, 'side':'codex'}]}
        self.assertEqual(self.api.propose(rows, {}, [], None, answer), {'cost.js':('const x = 2;\n' + common).encode()})

    def test_preserves_adjacent_one_sided_change_on_conflict_selection(self):
        base = 'const original = 0;\nconst fee = 1;\n'
        a = 'const original = 2;\nconst fee = 3;\n'
        b = 'const original = 0;\nconst fee = 4;\n'
        rows = {'cost.js':row(base, a, b)}
        merged = self.api.propose(rows, {}, [], None, lambda *_: {'edits':[{'id':0, 'side':'claude'}]})
        self.assertEqual(merged, {'cost.js':b'const original = 2;\nconst fee = 4;\n'})

    def test_division_is_not_an_absolute_path(self):
        rows = {'price.js':row('const n = subtotalCents;', 'const n = subtotalCents / 10;', 'const n = subtotalCents / 100;')}
        self.assertEqual(self.api.propose(rows, {}, [], None, edit('const n = subtotalCents / 100;')),
                         {'price.js':b'const n = subtotalCents / 100;'})

    def test_asymmetric_overlap_cannot_drop_a_peer_insertion_in_merge_or_repair(self):
        base = 'const fee = 1;\n'
        longer = 'const tax = 2;\nconst fee = 3;\n'
        shorter = 'const fee = 4;\n'
        current = {'cost.js':b'const tax = 2;\nconst fee = 4;\n'}
        for left, right, side in ((longer, shorter, 'claude'), (shorter, longer, 'codex')):
            rows = {'cost.js':row(base, left, right)}
            for candidate, issues in (({}, None), (current, ['fee mismatch'])):
                for reply in (lambda *_: {'edits':[{'id':0,'side':side}]}, edit(shorter)):
                    with self.subTest(side=side, issues=issues, reply=reply):
                        self.assertEqual(self.api.propose(rows, candidate, [], issues, reply), {})

    def test_asymmetric_change_is_read_only_during_a_separate_repair(self):
        base = 'const fee = 1;\n'
        longer = 'const tax = 2;\nconst fee = 3;\n'
        shorter = 'const fee = 4;\n'
        rows = {'api.js':row(base, longer, shorter), **self.rows}
        current = {'api.js':longer.encode(), 'cost.js':self.rows['cost.js'][1]}
        def answer(_, payload):
            editable = [h['path'] for h in json.loads(payload)['hunks'] if h['editable']]
            self.assertEqual(editable, ['cost.js'])
            return edit('const fee = 5;\n')()
        result = self.api.propose(rows, current, [], ['fee mismatch'], answer)
        self.assertEqual(result, {'cost.js':b'const fee = 5;\n'})

class IntegrationRetry(unittest.TestCase):
    def setUp(self):
        import project_proposal
        import test_agent_merge as sample
        self.api = project_proposal
        self.expected = sample.OK.encode()
        self.rows = {'price.ts': row(sample.BASE, sample.A, sample.B)}

    def test_integration_requires_both_edits_and_strict_confirmation(self):
        seen = []
        def accept(_, payload):
            data = json.loads(payload)
            seen.append(data['mode'])
            self.assertIn('n - rebate', payload)
            self.assertIn('net < 80', payload)
            return {'integrate': True}
        self.assertEqual(self.api.integrate(self.rows, [], accept), {'price.ts': self.expected})
        self.assertEqual(seen, ['integrate'])
        for reply in ({'integrate': False}, {'integrate': 1}, {'integrate':True, 'extra':1}):
            self.assertFalse(self.api.integrate(self.rows, [], lambda *_: reply))

    def test_same_binding_and_secret_are_ineligible(self):
        import test_agent_merge as sample
        for bad in (row(sample.BASE, sample.A, sample.A.replace('12', '14')),
                    row(sample.BASE, sample.A, sample.B.replace('n / 10', 'n / 10 /* password=secret */'))):
            self.assertFalse(self.api.integrate({'price.ts':bad}, [], forbidden))

    def test_each_side_adds_bindings_with_unique_joint_order(self):
        import test_agent_merge as sample
        added='baseFee = net < 80 ? 12 : 0\n  const fee = baseFee'
        left=sample.BASE.replace('fee = 0',added)
        expected=sample.B.replace('fee = 0',added)
        rows={'price.ts':row(sample.BASE,left,sample.B)}
        self.assertEqual(self.api.integrate(rows,[],lambda *_:{'integrate':True}),
                         {'price.ts':expected.encode()})

    def test_independent_insertions_without_unique_order_remain_on_hold(self):
        import test_agent_merge as sample
        left=sample.BASE.replace('net = n','amount = n\n  const net = n').replace('fee = 0','fee = 2')
        self.assertFalse(self.api.integrate({'price.ts':row(sample.BASE,left,sample.B)},[],forbidden))
