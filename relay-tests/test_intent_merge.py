"""Two edits to a single calculation require independent evidence."""
import json
import unittest
from unittest.mock import patch
import test_agent_merge as fixture
import protect
import safety


class Intent(unittest.TestCase):
    git = fixture.AgentMerge.git
    call = fixture.AgentMerge.call
    def finish(self):
        # Up to three isolated trials plus the final gate, even on a busy runner.
        for who in fixture.duet.SIDES:
            stamp = self.session.state()['agents'][who]['stamp']
            self.session.action(dict(action='done', who=who, stamp=stamp))
        self.session.join(90)
        return self.session.state()

    def setUp(self):
        fixture.AgentMerge.setUp(self)
        self.left = fixture.BASE.replace('fee = 0','fee = net * 0.1')
        self.right = fixture.BASE.replace('fee = 0','fee = net * 0.15')
        self.a.write_text(self.left)
        self.b.write_text(self.right)

    def enable(self, check='pass'):
        self.call('verify','set','--','python3','-c',check)
        self.assertIn('intent ON', self.call('verify','intent-on'))

    def decision(self, value):
        self.call('verify','decision','charge.ts','fee',value)

    def test_scope_and_consent(self):
        self.call('verify','intent-on',ok=False)
        self.enable()
        for path, value in (('../bad','15%'),('charge.ts','api_key=redacted')):
            self.call('verify','decision',path,'fee',value,ok=False)
        self.decision('10%')
        self.decision('15%')
        cfg = protect.load(self.session.store, safety.CONFIG)
        self.assertEqual(cfg['decisions'], {'charge.ts':{'fee':'15%'}})
        self.call('verify','intent-off')
        self.assertNotIn('decisions',protect.load(self.session.store,safety.CONFIG))
        self.call('verify','intent-on')
        self.call('verify','set','--','python3','-c','pass')
        self.assertIn('intent OFF',self.call('verify','status'))

    def test_only_scoped_explicit_user_evidence(self):
        import intent_merge as im
        rows = [{'kind':'reply','text':'확정 charge.ts fee = 2%'},
                {'kind':'request','text':'확정 other.ts fee = 2%\n확정 charge.ts fee = 15%\nrandom'}]
        self.assertEqual(im.decisions(rows,'charge.ts','fee'),{'15%'})
        self.assertFalse(im.decisions(rows,'charge.ts','net'))
        with self.assertRaises(ValueError):
            im.decisions([{'kind':'request','text':'확정 charge.ts fee = token=abc'}],'charge.ts','fee')

    def answer(self, result):
        return patch('duet_runner._invoke', return_value='\n'.join(map(json.dumps, [
            {'type':'item.completed','item':{'type':'agent_message','text':json.dumps(result)}},
            {'type':'turn.completed','usage':{'input_tokens':10,'output_tokens':6}}])))

    def test_unique_pass_and_undo(self):
        self.enable('assert open("charge.ts").read() == '+repr(self.right))
        with patch('duet_runner._invoke') as ask:
            state = self.finish()
            ask.assert_not_called()
        self.assertEqual(state['phase'],'merged',state['message'])
        self.assertIn('Claude',state['message'])
        self.assertEqual(self.file.read_text(),self.right)
        self.session.action({'action':'undo'})
        self.session.join(10)
        self.assertEqual(self.file.read_text(),fixture.BASE)

    def test_both_pass_needs_decision(self):
        self.enable()
        with patch('duet_runner._invoke') as ask:
            state = self.finish()
            ask.assert_not_called()
        self.assertEqual(state['phase'],'conflict')
        self.assertIn('확정',state['message'])
        self.assertEqual(self.file.read_text(),fixture.BASE)

    def test_tie_with_decision(self):
        self.enable()
        self.decision('fee is 15 percent of net')
        with self.answer({'choice':'claude'}) as ask:
            state = self.finish()
            ask.assert_called_once()
            self.assertIn('15 percent', ask.call_args.args[2])
            self.assertNotIn(str(self.root), ask.call_args.args[2])
        self.assertEqual(state['phase'],'merged',state['message'])
        self.assertEqual(self.file.read_text(),self.right)

    def test_two_failures_and_new_expression(self):
        self.enable('assert "net * 0.25" in open("charge.ts").read()')
        self.decision('add both rates')
        with self.answer({'expression':'net * 0.25'}):
            state = self.finish()
        self.assertEqual(state['phase'],'merged',state['message'])
        self.assertIn('net * 0.25',self.file.read_text())

    def test_generated_expression_must_pass(self):
        self.enable('assert False')
        self.decision('add both rates')
        with self.answer({'expression':'net * 0.25'}) as ask:
            self.assertEqual(self.finish()['phase'],'conflict')
            ask.assert_called_once()
        self.assertEqual(self.file.read_text(),fixture.BASE)

    def test_infrastructure_failure_is_not_a_vote(self):
        self.enable('raise SystemExit(127 if "0.15" in open("charge.ts").read() else 0)')
        with patch('duet_runner._invoke') as ask:
            self.assertNotEqual(self.finish()['phase'],'merged')
            ask.assert_not_called()
        self.assertEqual(self.file.read_text(),fixture.BASE)

    def test_cancellation_and_revision_drift(self):
        self.enable()
        self.decision('choose 15 percent')
        def revoke(*args):
            self.call('verify','intent-off')
            return response
        with self.answer({'choice':'claude'}) as ask:
            response = ask.return_value
            ask.side_effect = revoke
            self.assertNotEqual(self.finish()['phase'],'merged')
            ask.assert_called_once()
        self.assertEqual(self.file.read_text(),fixture.BASE)

    def test_expression_is_bounded(self):
        import intent_merge as im
        data = tuple(x.encode() for x in (fixture.BASE,self.left,self.right))
        group = im.calculation('charge.ts',data)
        for expr in ('fee + 1','net; send()','net.x','add(net)', 'net = 3', 'new Date()',
                     'net /* bad */', 'other * 0.5','net + 1\nreturn net', 'net++', 'net()'):
            with self.subTest(expr=expr), self.assertRaises(ValueError):
                im.generated(group,expr)
        self.assertIn('net / 4',im.generated(group,'net / 4')['hunks'][0]['text'])

    def test_contradictory_evidence(self):
        self.enable()
        self.decision('15%')
        with patch('intent_merge.live_decisions',return_value={'10%'}), patch('duet_runner._invoke') as ask:
            state = self.finish()
            ask.assert_not_called()
        self.assertEqual(state['phase'],'conflict')
        self.assertEqual(self.file.read_text(),fixture.BASE)


    def test_unclassified_exit_one(self):
        self.enable('if "0.15" in open("charge.ts").read(): import nonexistent_check_dependency')
        self.assertNotEqual(self.finish()['phase'],'merged')
        self.assertEqual(self.file.read_text(),fixture.BASE)

    def test_no_changed_oracle(self):
        self.enable('assert "0.15" in open("charge.ts").read()')
        (self.a.parent/'expected.json').write_text('{}')
        self.assertEqual(self.finish()['phase'],'conflict')
        self.assertEqual(self.file.read_text(),fixture.BASE)

    def test_no_shadowed_or_global_references(self):
        import intent_merge as im
        for a,b in [('n:number','n:number, Math:any'),('net *','globalValue *')]:
            examples = [v.replace('net * 0.1\n','Math.floor(net * 0.1)\n').replace(a,b).encode()
                        for v in (fixture.BASE,self.left,self.right)]
            with self.subTest(b=b), self.assertRaises(ValueError):
                im.calculation('charge.ts',examples)

    def test_real_cancel(self):
        self.enable()
        self.decision('15 percent')
        with self.answer({'choice':'claude'}) as ask:
            def stop(*args):
                self.session.action({'action':'cancel'})
                return ask.return_value
            ask.side_effect = stop
            self.assertNotEqual(self.finish()['phase'],'merged')
            ask.assert_called_once()
        self.assertEqual(self.file.read_text(),fixture.BASE)

    def test_side_changed_during_trials(self):
        self.enable('assert "0.15" in open("charge.ts").read()')
        original = safety.validate
        def change(*args, **kwargs):
            done = original(*args, **kwargs)
            self.a.write_text(self.left.replace('0.1','0.2'))
            return done
        with patch('safety.validate',side_effect=change):
            self.assertNotEqual(self.finish()['phase'],'merged')
        self.assertEqual(self.file.read_text(),fixture.BASE)


class LiveIntent(unittest.TestCase):
    git = fixture.ParallelConsent.git
    call = fixture.ParallelConsent.call
    fire = fixture.ParallelConsent.fire
    setup_pair = fixture.ParallelConsent.setup_pair
    setUp = fixture.ParallelConsent.setUp

    def test_live_exact_lines_and_revocation(self):
        import always
        import intent_merge as im
        self.call('verify','intent-on')
        self.setup_pair()
        self.fire('cx','ordinary')
        self.fire('cl','check\n확정 charge.ts fee = 15%\nunrelated conversation')
        cfg = always.read(self.records)
        approval = (self.records,cfg['name'],cfg['seq'])
        self.assertEqual(im.live_decisions(self.root,approval,'charge.ts','fee'),{'15%'})
        with patch('live.Links.draft',return_value=None), self.assertRaises(ValueError):
            im.live_decisions(self.root,approval,'charge.ts','fee')

    def test_other_branch(self):
        self.call('verify','intent-on')
        self.git('switch','-qc','different')
        self.assertIn('intent OFF',self.call('verify','status'))
