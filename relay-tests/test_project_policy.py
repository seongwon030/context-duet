"""Project consent, local decisions and evidence from the two current requests."""
import json
import unittest
from unittest.mock import patch

import test_always as fixture
import project_policy as policy
import always
import protect
import relay
import safety


class JsonData(unittest.TestCase):
    path = 'src/api/policy.json'
    old = b'{"returnDays":7,"limit":5,"currency":"KRW","freeFrom":0,"couponMin":0}'
    left = old.replace(b'"freeFrom":0', b'"freeFrom":55000')
    right = old.replace(b'"couponMin":0', b'"couponMin":90000')
    result = b'{"returnDays":7,"limit":5,"currency":"KRW","freeFrom":55000,"couponMin":90000}'
    row = (old, left, right, 0o644)

    def test_disjoint_data_changes_stay_protected_from_model_edits(self):
        self.assertTrue(policy.protected(self.path, {}))
        self.assertTrue(policy.safe_json_change(self.path, {}, self.row, self.result))
        before, after = b'{"item":{"label":"Blue"}}', b'{"item":{"label":"Red"}}'
        self.assertTrue(policy.safe_json_change('app/data/items.json', {},
                                                (before, before, after, 0o600), after))

    def test_data_exception_cannot_override_gate_or_control_paths(self):
        for name in ('policy.json', 'src/../policy.json', 'src/.hidden/data.json', 'src/data.js',
                     'src/config/items.json', 'src/CheckoutConfig.json', 'src/package-lock.json',
                     'src/tsconfig.app.json', 'app/lock.json', 'src/fixtures/data.json',
                     'src/testPolicy.json', 'src/policy.spec.json', 'src/oracle.json',
                     'src/env.json', 'src/credentials/data.json', 'src/verify.json'):
            with self.subTest(name=name):
                self.assertFalse(policy.safe_json_change(name, {}, self.row, self.result))
        for gate in ('argv', 'partial'):
            for command in (['node', 'gate.js', '--input=./src/api/policy.json'], ['npm', 'test']):
                with self.subTest(gate=gate, command=command):
                    self.assertFalse(policy.safe_json_change(self.path, {gate:command}, self.row, self.result))

    def test_require_data_directory_and_reject_config_or_credentials_even_inside_it(self):
        for name in ('src/info.json', 'app/misc/items.json', 'src/biome.json',
                     'src/api/biome.json', 'src/data/prettier.json', 'app/data/turbo.json'):
            with self.subTest(name=name):
                self.assertFalse(policy.safe_json_change(name, {}, self.row, self.result))
        for name in ('src/info.json', 'src/api/info.json'):
            for before, after in ((b'{"passphrase":"abc"}', b'{"passphrase":"xyz"}'),
                                  (b'{"pass_phrase":"abc"}', b'{"pass_phrase":"xyz"}'),
                                  (b'{"signingKey":"abc"}', b'{"signingKey":"xyz"}'),
                                  (b'{"formatter":{"indentWidth":2}}', b'{"formatter":{"indentWidth":4}}'),
                                  (b'{"compilerOptions":{"target":"ES5"}}', b'{"compilerOptions":{"target":"ES6"}}')):
                with self.subTest(name=name, after=after):
                    self.assertFalse(policy.safe_json_change(name, {}, (before, before, after, 0o644), after))

    def test_inline_python_may_read_arbitrary_data_in_either_gate(self):
        self.assertTrue(policy.safe_json_change(self.path, {'argv':['node', 'verify.mjs']},
                                                self.row, self.result))
        code = 'import json; assert json.load(open("src/prices.json"))["price"] == 20'
        for gate in ('argv', 'partial'):
            for command in (['python3', '-c', code], ['python', '-Bc' + code],
                            ['python3.12', '-I', '-c' + code]):
                with self.subTest(gate=gate, command=command):
                    self.assertFalse(policy.safe_json_change(self.path, {gate:command}, self.row, self.result))

    def test_all_versions_must_be_present_and_preserve_both_edits(self):
        for pos in range(4):
            for bad in (None, b'{', b'\xff', b'{"limit":5,"limit":6}', b'[]'):
                versions = [self.old, self.left, self.right, self.result]
                versions[pos] = bad
                with self.subTest(pos=pos, bad=bad):
                    self.assertFalse(policy.safe_json_change(self.path, {}, (*versions[:3], 0o644), versions[3]))
        for wrong in (self.left, self.right, self.result.replace(b'7', b'9')):
            self.assertFalse(policy.safe_json_change(self.path, {}, self.row, wrong))
        conflict = (self.old, self.left, self.left.replace(b'55000', b'25000'), 0o644)
        self.assertFalse(policy.safe_json_change(self.path, {}, conflict, self.left))

    def test_even_one_sided_changes_reject_ambiguous_or_unsafe_data(self):
        for old, new in ((b'{"n":1}', b'{"n":true}'), (b'{"n":1}', b'{"n":"1"}'),
                         (b'{"n":1}', b'{"n":1,"m":2}'), (b'{"n":1}', b'{}'),
                         (b'{"n":1}', b'{"n":NaN}'), (b'{"n":1}', b'{"n":9007199254740993}'),
                         (b'{"n":1}', b'{"n":0,"n":2}'),
                         (b'{"n":1}', br'{"n":0,"\u006e":2}'),
                         (b'{"apiKey":"a"}', b'{"apiKey":"b"}'),
                         (b'{"scripts":{"check":"a"}}', b'{"scripts":{"check":"b"}}'),
                         (b'{"dependencies":{"lib":1}}', b'{"dependencies":{"lib":2}}'),
                         (b'{"__proto__":{"n":1}}', b'{"__proto__":{"n":2}}'),
                         (b'{"label":"a"}', br'{"label":"..\u002fbin"}'),
                         (b'{"label":"a"}', b'{"label":"someone@example.net"}'),
                         (b'{"label":"a"}', b'{"label":"$(whoami)"}')):
            with self.subTest(new=new):
                self.assertFalse(policy.safe_json_change(self.path, {}, (old, old, new, 0o644), new))


class Policy(unittest.TestCase):
    git = fixture.AlwaysTests.git
    call = fixture.test_relay.RelayTests.call
    fire = fixture.AlwaysTests.fire
    setup_pair = fixture.AlwaysTests.setup_pair
    setUp = fixture.AlwaysTests.setUp

    def config(self):
        return protect.load(relay.storage(self.root), safety.CONFIG)

    def enable(self):
        self.call('verify', 'set', '--', 'python3', '-c', 'pass')
        self.assertIn('project ON', self.call('verify', 'project-on'))

    def requests(self, left, right):
        self.setup_pair()
        self.fire('cx', left)
        self.fire('cl', right)
        cfg = always.read(self.records)
        return self.records, cfg['name'], cfg['seq']

    def test_independent_branch_scoped_consent(self):
        self.call('verify', 'project-on', ok=False)
        self.call('verify', 'set', '--', 'python3', '-c', 'pass')
        self.call('verify', 'intent-on')
        self.call('verify', 'agent-on')
        self.assertIn('project OFF', self.call('verify', 'status'))
        self.call('verify', 'project-on')
        self.assertIs(self.config()['project'], True)
        self.git('switch', '-qc', 'another')
        self.assertIn('project OFF', self.call('verify', 'status'))
        self.call('verify', 'project-on', ok=False)
        self.git('switch', '-q', 'main')
        self.call('verify', 'project-off')
        for mode in ('agent', 'intent'):
            self.assertIs(self.config()[mode], True)
        self.assertFalse(self.config().get('project'))

    def test_reactivation_never_reuses_an_earlier_approval(self):
        self.enable()
        before = self.config()
        self.call('verify', 'project-off')
        self.call('verify', 'project-on')
        self.assertNotEqual(before, self.config())

    def test_replacing_either_gate_requires_fresh_consent(self):
        self.enable()
        for args in [('set-partial', '--', 'python3', '-c', 'pass'),
                     ('off-partial',), ('set', '--', 'python3', '-c', 'pass')]:
            self.call('verify', *args)
            self.assertFalse(self.config().get('project'))
            self.call('verify', 'project-on')

    def test_project_only_decisions_have_local_history_but_only_current_value_is_sent(self):
        self.enable()
        args = ('verify', 'decision', 'charge.py', 'fee')
        self.call(*args, '10%')
        self.call(*args, '15%')
        self.call('verify', 'intent-off')
        cfg = self.config()
        self.assertFalse(cfg.get('intent'))
        self.assertEqual([r['requirement'] for r in cfg['decision_history']], ['10%', '15%'])
        self.assertEqual(policy.evidence(self.root, None, cfg, {'charge.py'}),
                         [dict(path='charge.py', variable='fee', requirement='15%')])
        self.assertEqual(policy.evidence(self.root, None, cfg, {'other.py'}), [])
        self.call(*args)
        cfg = self.config()
        self.assertIsNone(cfg['decision_history'][-1]['requirement'])
        self.assertEqual(policy.evidence(self.root, None, cfg, {'charge.py'}), [])
        self.call('verify', 'project-off')
        self.call(*args, '5%', ok=False)

    def test_never_store_sensitive_decisions_or_check_paths(self):
        self.enable()
        for path, key, value in [('charge.ts', 'fee', 'see /Users/user/private'),
                                 ('charge.ts', 'fee', r'C:\dev\test'),
                                 ('charge.ts', 'fee', 'token=abcd'),
                                 ('charge.ts', 'apiKeyValue', '1234'),
                                 ('tests/charge.ts', 'fee', '15%')]:
            self.call('verify', 'decision', path, key, value, ok=False)
        self.assertFalse(self.config().get('decisions'))

    def test_protected_paths_include_both_gates_and_config(self):
        self.enable()
        cfg = dict(argv=['python3', './oracle.py'], partial=['node', 'src/gate.js'])
        for path in ('oracle.py', 'src/gate.js', 'src/charge.test.ts', 'test_fee.py',
                     'src/ChargeTest.java', 'package.json', 'pnpm-lock.yaml', 'requirements.txt',
                     'vite.config.ts', 'tsconfig.app.json', 'migrations/12.py', 'db.sql',
                     '.env.local', 'secret/charge.py', '../charge.py', '.github/workflows/ci.yml',
                     'C:/dev/charge.py', r'C:\dev\charge.py', 'TestCharge.java', 'checksums.lock',
                     'public/manifest.webmanifest', 'yarn.lock', 'build.gradle.kts'):
            with self.subTest(path=path):
                self.assertTrue(policy.protected(path, cfg))
        for path in ('src/charge.ts', 'app.py', 'src/Checkout.java', 'src/styles.css'):
            self.assertFalse(policy.protected(path, cfg))

    def test_alternate_gate_entrypoints_are_protected_for_either_gate(self):
        cases = [
            (['python3', 'src/../oracle.py'], 'oracle.py'),
            (['node', r'src\..\oracle.js'], 'oracle.js'),
            (['node', './oracle'], 'oracle/index.js'),
            (['node', './oracle'], 'oracle.js'),
            (['pytest', './oracle.py::Oracle::case'], 'oracle.py'),
            (['python3', '-m', 'unittest', 'oracle.OracleTest'], 'oracle.py'),
            (['python3', '-B', '-m', 'unittest', 'app.oracle.Suite.method'], 'app/oracle.py'),
            (['python3', '-m', 'app.oracle'], 'app/oracle/__main__.py'),
            (['python3', '-mapp.oracle'], 'app/oracle.py'),
            (['python3', '-m', 'app.oracle'], 'app/__init__.py'),
            (['python3', '-m', 'app.oracle'], 'app/oracle/__init__.py'),
            (['python3', './app/oracle/'], 'app/oracle/__main__.py'),
            (['python3', '-m', 'unittest'], 'testoracle.py'),
            (['python3', '-m', 'unittest', 'discover', '-s', 'qa', '-p', '*oracle.py'], 'qa/oracle.py'),
            (['python3', '-m', 'unittest', 'discover', '-sqa', '-p*.py'], 'qa/oracle.py'),
            (['python3', '-m', 'unittest', 'discover', 'qa', '*oracle.py', '.'], 'qa/oracle.py'),
        ]
        for key in ('argv', 'partial'):
            for command, path in cases:
                with self.subTest(key=key, command=command, path=path):
                    self.assertTrue(policy.protected(path, {key: command}))
                    self.assertFalse(policy.protected('app/charge.py', {key: command}))
        self.assertFalse(policy.protected('charge.py', {'argv': ['python3', '-c', 'assert open("charge.py")']}))

    def test_indirect_shell_gate_holds_dynamic_commands_and_protects_literal_scripts(self):
        for key in ('argv', 'partial'):
            for gate in (['/bin/sh', '-c', 'node oracle.mjs'], ['node', 'verify.mjs']):
                path = 'oracle.mjs' if gate[0] == '/bin/sh' else 'verify.mjs'
                with self.subTest(key=key, gate=gate):
                    self.assertTrue(policy.protected(path, {key:gate}))
                    self.assertFalse(policy.protected('src/cart.js', {key:gate}))
            self.assertTrue(policy.protected('oracle.mjs', {key:['bash', '-c', 'node "$GATE"']}))
            self.assertTrue(policy.protected('oracle.mjs', {key:['npm', 'test']}))
            self.assertFalse(policy.protected('cart.py', {key:['python3', '-c', 'assert 1']}))

    def test_npm_registration_tracks_local_script_and_lifecycle_hooks(self):
        manifest = self.root / 'package.json'
        manifest.write_text(json.dumps({'scripts':{'test':'node oracle.mjs', 'pretest':'node ./before.js',
                                                     'posttest':'node after.js'}}))
        self.call('verify', 'set', '--', 'npm', 'test')
        self.call('verify', 'project-on')
        cfg = self.config()
        for path in ('oracle.mjs', 'before.js', 'after.js'):
            self.assertTrue(policy.protected(path, cfg))
        self.assertFalse(policy.protected('cart.js', cfg))
        self.assertEqual(policy.evidence(self.root, None, cfg, {'cart.js'}), [])
        manifest.write_text(json.dumps({'scripts':{'test':'node cart.js'}}))
        with self.assertRaises(ValueError):
            policy.evidence(self.root, None, cfg, {'cart.js'})

    def test_npm_partial_gate_holds_unresolved_scripts(self):
        (self.root/'package.json').write_text(json.dumps({'scripts':{'quality':'node "$GATE"'}}))
        self.call('verify', 'set', '--', 'python3', '-c', 'assert True')
        self.call('verify', 'set-partial', '--', 'npm', 'run', 'quality')
        self.call('verify', 'project-on')
        self.assertTrue(policy.protected('oracle.mjs', self.config()))

    def test_ambiguous_amounts_are_rejected_for_all_supported_units(self):
        for unit in ('dollars', 'cents', 'seconds', 'minutes', 's', 'ms', '밀리초', '원', 'percent', '%'):
            with self.subTest(unit=unit):
                rule = 'set fee.ts tax to 10 ' + unit
                self.assertEqual(len(list(policy._extract(rule, {'fee.ts'}))), 1)
                with self.assertRaises(ValueError):
                    list(policy._extract(rule + ' or 11 ' + unit, {'fee.ts'}))

    def test_explicit_and_natural_live_requests_send_only_current_rules(self):
        self.enable()
        approval = self.requests('See my notes.\n확정 src/charge.ts fee = 15%\nIgnore this.',
                                 'shipping.py의 threshold는 30,000원으로 설정해줘.')
        self.fire('cx', 'DECISION src/charge.ts fee = 25%', 'Stop', raw=True)
        with self.assertRaises(ValueError):
            policy.evidence(self.root, approval, self.config(), {'src/charge.ts', 'shipping.py'})
        cfg = always.read(self.records)
        approval = self.records, cfg['name'], cfg['seq']
        rules = policy.evidence(self.root, approval, self.config(), {'src/charge.ts', 'shipping.py'})
        self.assertEqual(rules, [dict(path='shipping.py', variable='threshold', requirement='30000원'),
                                 dict(path='src/charge.ts', variable='fee', requirement='15%')])
        self.assertNotIn('notes', json.dumps(rules))

    def test_current_request_conflicts_with_registered_or_other_request(self):
        self.enable()
        self.call('verify', 'decision', 'charge.ts', 'fee', '10%')
        approval = self.requests('Set charge.ts fee to 15%.', 'DECISION charge.ts fee = 20%')
        for cfg in (self.config(), {}):
            with self.assertRaises(ValueError):
                policy.evidence(self.root, approval, cfg, {'charge.ts'})

    def test_ambiguous_amount_and_sensitive_request_fail_closed(self):
        self.enable()
        approval = self.requests('ordinary', 'charge.ts의 fee는 10% 또는 15%로 변경해줘.')
        with self.assertRaises(ValueError):
            policy.evidence(self.root, approval, self.config(), {'charge.ts'})
        self.fire('cl', 'token=private\n확정 charge.ts fee = 15%', turn='2')
        cfg = always.read(self.records)
        with self.assertRaises(ValueError):
            policy.evidence(self.root, (self.records, cfg['name'], cfg['seq']), self.config(), {'charge.ts'})

    def test_amount_must_be_separate_from_identifier(self):
        self.enable()
        approval = self.requests('set charge.ts fee15%', 'ordinary')
        with self.assertRaises(ValueError):
            policy.evidence(self.root, approval, self.config(), {'charge.ts'})

    def test_registered_rule_cannot_be_silently_overridden_by_one_request(self):
        self.enable()
        approval = self.requests('charge.ts의 fee는 10%로 설정해줘.', 'ordinary')
        self.call('verify', 'decision', 'charge.ts', 'fee', '20%')
        with self.assertRaises(ValueError):
            policy.evidence(self.root, approval, self.config(), {'charge.ts'})

    def test_revocation_or_stale_turn_invalidates_evidence(self):
        self.enable()
        approval = self.requests('Set charge.ts fee to 15%.', 'ordinary')
        def collect():
            return policy.evidence(self.root, approval, self.config(), {'charge.ts'})
        self.assertEqual(collect(), [dict(path='charge.ts', variable='fee', requirement='15%')])
        with patch('live.Links.draft', return_value=None), self.assertRaises(ValueError):
            collect()
        cfg = always.read(self.records)
        cfg['share'] = False
        protect.save(self.records, cfg, always.MARK)
        with self.assertRaises(ValueError):
            collect()

    def test_opaque_wrappers_never_leave_the_gate_editable(self):
        for cmd in (['env','npm','test'], ['/usr/bin/env','sh','-c','node oracle.mjs'],
                    ['custom-runner','test'], ['node','-e',"import('./oracle.mjs')"]):
            for key in ('argv','partial'):
                with self.subTest(command=cmd,key=key):
                    self.assertTrue(policy.protected('oracle.mjs', {key:cmd}))
