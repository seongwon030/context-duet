"""Agent-assisted composition must pass the same final gate as manual edits."""
import json
import os
import unittest
from unittest.mock import patch

import test_compose
import test_relay
import test_always
import always
import protect
import duet

BASE = """export function charge(n:number) {
  const net = n
  const fee = 0
  return net + fee
}
"""
A = BASE.replace('fee = 0', 'fee = net < 80 ? 12 : 0')
B = BASE.replace('net = n', 'rebate = Math.floor(n / 10)\n  const net = n - rebate')
OK = B.replace('fee = 0', 'fee = net < 80 ? 12 : 0')
PICKS = ['claude:rebate', 'claude:net', 'codex:fee']


def reply(picks=PICKS):
    return '\n'.join(map(json.dumps, [
        {'type':'item.completed','item':{'type':'agent_message','text':json.dumps({'choices':[picks]})}},
        {'type':'turn.completed','usage':{'input_tokens':12,'cached_input_tokens':2,'output_tokens':8}}]))


class AgentMerge(unittest.TestCase):
    git = test_relay.RelayTests.git
    call = test_relay.RelayTests.call
    finish = test_compose.Composition.finish

    def setUp(self):
        test_relay.RelayTests.setUp(self)
        env = patch.dict(os.environ, self.env, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.root = self.root.resolve()
        self.file = self.root / 'charge.ts'
        self.file.write_text(BASE)
        self.git('add', 'charge.ts')
        self.git('commit', '-qm', 'charge')
        self.session = duet.Session(self.root, 'resolution')
        self.addCleanup(self.session.close)
        self.a, self.b = (self.session.trees[k] / 'charge.ts' for k in duet.SIDES)
        self.a.write_text(A)
        self.b.write_text(B)

    def enable(self, check=None):
        self.call('verify','set','--','python3','-c',check or
                  'assert open("charge.ts").read() == '+repr(OK))
        self.assertIn('agent ON', self.call('verify','agent-on'))

    def test_opt_in_then_validate_and_undo(self):
        self.enable()
        with patch('duet_runner._invoke', return_value=reply()) as ask:
            self.assertTrue(self.session.state()['files'][0]['conflict'])
            ask.assert_not_called()
            state = self.finish()
            self.session.state()
            ask.assert_called_once()
            self.assertIn('read-only', ask.call_args.args[0])
            self.assertNotIn(str(self.root), ask.call_args.args[2])
        self.assertEqual(state['phase'], 'merged', state['message'])
        self.assertTrue(state['tested'])
        self.assertIn('Codex', state['message'])
        self.assertEqual(self.file.read_text(), OK)
        self.session.action({'action':'undo'})
        self.session.join(10)
        self.assertEqual(self.file.read_text(), BASE)

    def test_disabled_without_explicit_consent(self):
        self.call('verify','agent-on',ok=False)
        self.call('verify','set','--','python3','-c','pass')
        with patch('duet_runner._invoke') as ask:
            self.assertEqual(self.finish()['phase'], 'conflict')
            ask.assert_not_called()

    def test_replacing_check_revokes_consent(self):
        self.enable()
        self.call('verify','set','--','python3','-c','pass')
        self.assertIn('agent OFF', self.call('verify','status'))

    def test_disagreeing_declaration_does_not_prompt(self):
        self.enable()
        self.b.write_text(BASE.replace('fee = 0','fee = n + 1'))
        with patch('duet_runner._invoke') as ask:
            self.assertEqual(self.finish()['phase'],'conflict')
            ask.assert_not_called()

    def test_reject_loss_and_invented_code(self):
        self.enable()
        with patch('duet_runner._invoke',return_value=reply(['codex:fee','return 1'])):
            self.assertEqual(self.finish()['phase'],'conflict')
        self.assertEqual(self.file.read_text(), BASE)

    def test_stale_revision_never_writes(self):
        self.enable()
        def change(*args):
            self.a.write_text(A.replace('80','81'))
            return reply()
        with patch('duet_runner._invoke',side_effect=change) as ask:
            self.assertNotEqual(self.finish()['phase'],'merged')
            ask.assert_called_once()
        self.assertEqual(self.file.read_text(), BASE)

    def test_failed_gate_preserves_both(self):
        self.enable('raise SystemExit(9)')
        with patch('duet_runner._invoke',return_value=reply()) as ask:
            state = self.finish()
            ask.assert_called_once()
        self.assertIn(state['phase'], ['failed','conflict'])
        self.assertTrue(state['canMerge'])
        self.assertEqual((self.file.read_text(),self.a.read_text(),self.b.read_text()), (BASE,A,B))

    def test_timeout_is_reviewable(self):
        self.enable()
        with patch('duet_runner._invoke',side_effect=ValueError('timeout')):
            self.assertEqual(self.finish()['phase'],'conflict')
        self.assertEqual(self.file.read_text(), BASE)

    def test_member_property_is_not_local_reference(self):
        import agent_merge
        import threading
        data = {'cart.js':tuple(v.replace('n:number','n, item').replace('12 :','item.fee :').encode()
                                for v in (BASE,A,B))}
        with patch('duet_runner._invoke',return_value=reply()):
            self.assertIn('cart.js',agent_merge.propose(data, threading.Event(), lambda _:None))

    def test_revoke_while_preparing(self):
        import agent_merge
        self.enable()
        group = agent_merge._group
        def revoke(*args):
            result = group(*args)
            self.call('verify','agent-off')
            return result
        with patch('agent_merge._group',side_effect=revoke), patch('duet_runner._invoke',return_value=reply()) as ask:
            self.assertNotEqual(self.finish()['phase'],'merged')
            ask.assert_not_called()

    def test_cancel_agent_does_not_apply(self):
        self.enable()
        seen = []
        def cancel(*args):
            seen.append(self.session.state().get('resolving'))
            self.session.action({'action':'cancel'})
            return reply()
        with patch('duet_runner._invoke',side_effect=cancel):
            state = self.finish()
        self.assertEqual(seen,[True])
        self.assertTrue(state['canMerge'])
        self.assertEqual(self.file.read_text(), BASE)

    def test_cli_advisory_before_success(self):
        self.enable()
        advisory = {'type':'item.completed','item':{'type':'error','message':'Exceeded skills context budget.'}}
        with patch('duet_runner._invoke',return_value=json.dumps(advisory)+'\n'+reply()):
            self.assertEqual(self.finish()['phase'], 'merged')

    def test_reject_effects_or_unscoped_code(self):
        import agent_merge
        import threading
        with patch('duet_runner._invoke') as ask:
            for variants in ((BASE,A.replace('12','send()'),B),
                             (BASE,A.replace('12','"hello@example.org"'),B),
                             tuple(v.split('{\n')[1].split('  return')[0] for v in (BASE,A,B)),
                             (BASE,A,B+'throw 1\n')):
                rows = {'test.ts':tuple(v.encode() for v in variants)}
                self.assertEqual(agent_merge.propose(rows, threading.Event(), self.fail), {})
            ask.assert_not_called()

    def test_literals_local_and_credential_names_blocked(self):
        import agent_merge
        import threading
        def group(key):
            return {'pricing.ts':tuple(v.replace('rebate = ',key+' = "sample-fake-string"\n  const rebate = ').encode()
                                       for v in (BASE,A,B))}
        with patch('duet_runner._invoke',return_value=reply()) as ask:
            for key in ['apiKeyValue', 'tokenValue', 'passwordHint']:
                agent_merge.propose(group(key),threading.Event(),lambda _:None)
            ask.assert_not_called()
            agent_merge.propose(group('promo'),threading.Event(),lambda _:None)
            ask.assert_called_once()
            self.assertNotIn('sample-fake-string',ask.call_args.args[2])


class ParallelConsent(unittest.TestCase):
    git = test_relay.RelayTests.git
    call = test_relay.RelayTests.call
    fire = test_always.AlwaysTests.fire
    edit = test_always.AlwaysTests.edit
    setup_pair = test_always.AlwaysTests.setup_pair

    def setUp(self):
        test_always.AlwaysTests.setUp(self)
        (self.root/'charge.ts').write_text(BASE)
        self.git('add','charge.ts')
        self.git('commit','-qm','charge')
        self.call('verify','set','--','python3','-c','pass')
        self.call('verify','agent-on')

    def check_suppressed(self, private):
        runtime = self.setup_pair(share=private)
        self.edit(runtime,'cx','charge.ts',A)
        self.edit(runtime,'cl','charge.ts',B)
        if private:
            cfg = always.read(self.records)
            cfg['members']['claude']['private'] = True
            protect.save(self.records,cfg,always.MARK)
        with patch('duet_runner._invoke',return_value=reply()) as ask:
            runtime.sync()
            runtime.session.join(15)
            ask.assert_not_called()
            self.assertEqual(runtime.state()['phase'],'conflict')
            self.assertEqual((self.root/'charge.ts').read_text(), BASE)

    def test_no_share(self):
        self.check_suppressed(False)

    def test_private_turn(self):
        self.check_suppressed(True)
