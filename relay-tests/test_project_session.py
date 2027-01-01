"""Exercise publication with real worktrees and a controlled external reviewer."""
import json
import os
import unittest
from unittest.mock import patch

import test_agent_merge as fixture
import test_relay
import duet
import protect
import safety

class Project(unittest.TestCase):
    git = test_relay.RelayTests.git
    call = test_relay.RelayTests.call

    def setUp(self):
        test_relay.RelayTests.setUp(self)
        env = patch.dict(os.environ, self.env, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.root = self.root.resolve()
        for name in ('charge.ts', 'shipping.ts'):
            (self.root/name).write_text(fixture.BASE)
        self.git('add', '.')
        self.git('commit', '-qm', 'quote')
        self.session = duet.Session(self.root, 'project')
        self.addCleanup(self.session.close)
        self.live()
        self.left, self.right = (self.session.trees[k] for k in duet.SIDES)
        self.a = fixture.BASE.replace('fee = 0', 'fee = 11')
        self.b = fixture.BASE.replace('fee = 0', 'fee = 17')
        for name in ('charge.ts', 'shipping.ts'):
            (self.left/name).write_text(self.a)
            (self.right/name).write_text(self.b)

    def live(self):
        self.session.approval = (self.session.folder.parent.parent,'project',1)
        for target, value in [('always.read',dict(name='project',seq=1,share=True)),
                              ('coordination.session',(None,None,dict(turn='a',promptSeen=False))),
                              ('coordination.requests',[])]:
            stage=patch(target,return_value=value)
            stage.start()
            self.addCleanup(stage.stop)

    def enable(self, check='pass', partial=None):
        self.call('verify','set','--','python3','-c',check)
        if partial:
            self.call('verify','set-partial','--','python3','-c',partial)
        cfg = protect.load(self.session.store,safety.CONFIG)
        cfg.update(project=True,decisions={'charge.ts':{'fee':'Use 17'},'shipping.ts':{'fee':'Use 11'}})
        protect.save(self.session.store,cfg,safety.CONFIG)

    def answer(self, prompt,payload,*args):
        data = json.loads(payload)
        if data['mode']=='review':
            return {'approve':True}
        return {'edits':[dict(id=h['id'],side='codex' if h['path']=='shipping.ts' else 'claude')
                         for h in data['hunks'] if h['editable']]}

    def finish(self, answer=None):
        with patch('agent_merge.ask',side_effect=answer or self.answer) as model:
            for who in duet.SIDES:
                stamp = self.session.state()['agents'][who]['stamp']
                self.session.action(dict(action='done',who=who,stamp=stamp))
            self.session.join(65)
            self.calls = model.call_count
        return self.session.state()

    def test_two_files_mixed_choices_preserve_other_edits_and_undo(self):
        (self.left/'guide.md').write_text('guide')
        self.enable('assert "fee = 17" in open("charge.ts").read() and "fee = 11" in open("shipping.ts").read()')
        state = self.finish()
        self.assertEqual(state['phase'],'merged',state['message'])
        self.assertEqual(self.calls,2)
        self.assertEqual((self.root/'charge.ts').read_text(),self.b)
        self.assertEqual((self.root/'shipping.ts').read_text(),self.a)
        self.assertEqual((self.root/'guide.md').read_text(),'guide')
        self.assertTrue(state['tested'])
        self.session.action({'action':'undo'})
        self.session.join(10)
        self.assertFalse((self.root/'guide.md').exists())
        self.assertEqual((self.root/'charge.ts').read_text(),fixture.BASE)

    def test_review_veto_keeps_source(self):
        self.enable()
        def veto(prompt,payload,*args):
            if json.loads(payload)['mode']=='review':
                return {'approve':False}
            return self.answer(prompt,payload,*args)
        state = self.finish(veto)
        self.assertEqual(self.calls,2)
        self.assertEqual(state['phase'],'conflict',state['message'])
        self.assertEqual((self.root/'charge.ts').read_text(),fixture.BASE)

    def test_review_mutation_does_not_publish(self):
        self.enable()
        def mutate(prompt,payload,*args):
            if json.loads(payload)['mode']=='review':
                (self.left/'guide.md').write_text('later')
            return self.answer(prompt,payload,*args)
        self.assertNotEqual(self.finish(mutate)['phase'],'merged')
        self.assertEqual(self.calls,2)
        self.assertEqual((self.root/'charge.ts').read_text(),fixture.BASE)

    def test_infrastructure_failure_is_not_a_vote(self):
        self.enable('raise RuntimeError("offline")')
        self.assertNotEqual(self.finish()['phase'],'merged')
        self.assertEqual(self.calls,1)

    def test_partial_requires_final(self):
        (self.left/'readme.md').write_text('documentation')
        self.enable('assert False', 'pass')
        self.assertNotEqual(self.finish(lambda *args: {})['phase'],'merged')
        self.assertFalse((self.root/'readme.md').exists())

    def test_changed_checks_prevent_calls(self):
        self.enable()
        (self.left/'verify.py').write_text('pass')
        self.assertNotEqual(self.finish()['phase'],'merged')
        self.assertEqual(self.calls,0)

    def test_resume_requires_same_revision_and_refuses_stale_reviews(self):
        self.enable()
        self.session._refresh(True)
        self.session.data.update(phase='merging',projectRevision=self.session.scan['revision'],
                                 projectCalls=2,confirmed=self.session.scan['sides'])
        self.session._save()
        self.session.close()
        self.session = duet.Session(self.root,'project',resume=True)
        self.addCleanup(self.session.close)
        self.live()
        self.assertEqual(self.session.state()['phase'],'stopped')
        (self.left/'later.md').write_text('outdated')
        with self.assertRaises(ValueError):
            self.session.action(dict(action='retry',revision=self.session.state()['revision']))
        self.assertEqual(self.session.data['projectCalls'],2)
        (self.left/'later.md').unlink()
        state=self.session.state()
        with patch('agent_merge.ask',side_effect=self.answer) as ask:
            self.session.action(dict(action='retry',revision=self.session.data['projectRevision']))
            self.session.join(45)
            self.assertEqual(ask.call_count,2)
        self.assertEqual(self.session.state()['phase'],'merged')
        self.assertEqual(self.session.data['projectCalls'],4)
        with self.assertRaises(ValueError):
            self.session.action(dict(action='retry',revision=self.session.data['projectRevision']))

    def test_clean_merge_failure_repair_review(self):
        (self.right/'charge.ts').write_text(fixture.BASE)
        (self.left/'shipping.ts').write_text(fixture.BASE)
        self.enable('assert "fee = 17" in open("charge.ts").read()')
        def repair(prompt,payload,*args):
            data=json.loads(payload)
            if data['mode']=='review':
                return {'approve':True}
            self.assertEqual(data['mode'],'repair')
            h=next(h for h in data['hunks'] if h['path']=='charge.ts')
            return {'edits':[dict(id=h['id'],text=h['current'].replace('11','17'))]}
        result=self.finish(repair)
        self.assertEqual(result['phase'],'merged',result['message'])
        self.assertEqual(self.calls,2)
        self.assertEqual((self.root/'charge.ts').read_text(),self.b)
        self.assertIn('자동 수정 1회차',result['projectSteps'])
        self.assertIn('격리 검사 통과 · 2회차',result['projectSteps'])

    def test_no_live_no_model_and_no_empty_retry(self):
        self.enable()
        self.session.approval = None
        s=self.finish()
        self.assertEqual(self.calls,0)
        self.assertEqual(s['phase'],'conflict')
        with self.assertRaises(ValueError):
            self.session.action(dict(action='merge',revision=s['revision'],choices={}))

    def test_clean_unmet_rule_still_requires_review(self):
        (self.right/'charge.ts').write_text(fixture.BASE)
        (self.left/'shipping.ts').write_text(fixture.BASE)
        self.enable()
        state=self.finish(lambda *args: {'approve':False})
        self.assertEqual(state['phase'],'conflict',state['message'])
        self.assertEqual(self.calls,1)
        self.assertEqual((self.root/'charge.ts').read_text(),fixture.BASE)

    def test_cannot_reuse_later_live_turn_on_resume(self):
        self.enable()
        self.session.data["projectEvidence"]='earlier-turn'
        state=self.finish()
        self.assertEqual(self.calls,0)
        self.assertEqual(state['phase'],'conflict',state['message'])

    def test_analysis_limit_no_calls(self):
        self.enable()
        with patch('project_analysis.MAX_SOURCES',1):
            state=self.finish()
        self.assertEqual(self.calls,0)
        self.assertEqual(state['phase'],'conflict',state['message'])

    def test_partial_only_publishes_unrelated_group_and_can_undo(self):
        (self.left/'readme.md').write_text('docs')
        self.enable('assert open("readme.md").read()=="docs"','assert open("readme.md").read()=="docs"')
        result=self.finish(lambda *a:{'edits':[]})
        self.assertEqual(result['phase'],'conflict',result['message'])
        self.assertEqual(result['published'],['readme.md'])
        self.assertEqual((self.root/'charge.ts').read_text(),fixture.BASE)
        self.session.action({'action':'undo'})
        self.session.join(20)
        self.assertFalse((self.root/'readme.md').exists())

    def test_repairs_stop_after_two_failures(self):
        self.enable('assert False')
        def propose(prompt,payload,*args):
            data=json.loads(payload)
            if data['mode']=='merge':
                return self.answer(prompt,payload,*args)
            h=next(h for h in data['hunks'] if h['path']=='shipping.ts')
            value=h['current'].replace('12','13').replace('11','12')
            return {'edits':[dict(id=h['id'],text=value)]}
        result=self.finish(propose)
        self.assertEqual(result['phase'],'conflict',result['message'])
        self.assertEqual(self.calls,3)
        self.assertEqual((self.root/'shipping.ts').read_text(),fixture.BASE)

    def test_parallel_restart_cannot_downgrade_verification(self):
        import always_service
        self.enable()
        self.session._refresh(True)
        self.session.data.update(phase='stopped',projectRevision=self.session.scan['revision'])
        self.call('verify','off')
        self.session._refresh(True)
        with self.assertRaises(ValueError):
            always_service.Parallel.approve(self.session,dict(seq=1))

    def test_model_failure_is_not_a_merge_disagreement(self):
        self.enable()
        state=self.finish(lambda *args: (_ for _ in ()).throw(ValueError("codex 실행 실패")))
        self.assertEqual(state['phase'],'conflict')
        self.assertIn('Codex',state['message'])
        self.assertEqual(self.calls,1)

    def test_retry_preserves_disjoint_declarations_and_skips_unrelated_private_path(self):
        self.call('verify','set','--','python3','-c',
                  'assert "net = n - rebate" in open("charge.ts").read() and "fee = net <" in open("charge.ts").read()')
        self.call('verify','project-on')
        (self.left/'charge.ts').write_text(fixture.A)
        (self.right/'charge.ts').write_text(fixture.B)
        (self.left/'shipping.ts').write_text(fixture.BASE)
        (self.right/'shipping.ts').write_text(fixture.BASE)
        (self.left/'shipping.ts').write_text("import {charge as other} from './charge'\nexport const url = '/api/orders'")
        modes = []
        def resolve(prompt,payload,*args):
            mode=json.loads(payload)['mode']
            modes.append(mode)
            self.assertNotIn('/api/orders', payload)
            return {'integrate':True} if mode=='integrate' else {'approve':True}
        state = self.finish(resolve)
        self.assertEqual(state['phase'],'merged',state['message'])
        self.assertEqual(modes,['integrate','review'])
        self.assertTrue(state['tested'])
        self.assertEqual((self.root/'charge.ts').read_text(),fixture.OK)
        self.assertIn('독립 검토 통과',state['projectSteps'])
        self.assertIn("export const url = '/api/orders'", (self.root/'shipping.ts').read_text())

    def test_connected_single_owner_change_is_reviewed(self):
        self.call('verify','set','--','python3','-c','pass')
        self.call('verify','project-on')
        (self.left/'shipping.ts').write_text("import {charge as other} from './charge'\n"+self.a)
        (self.right/'shipping.ts').write_text(fixture.BASE)
        seen = {}
        def answer(prompt,payload,*args):
            data = json.loads(payload)
            seen[data['mode']] = {h['path'] for h in data['hunks']}
            if data['mode']=='review':
                return {'approve':False}
            return self.answer(prompt,payload,*args)
        state=self.finish(answer)
        self.assertEqual(seen['merge'],{'charge.ts','shipping.ts'})
        self.assertEqual(seen['review'],seen['merge'])
        self.assertEqual(state['phase'],'conflict')
        self.assertEqual((self.root/'charge.ts').read_text(),fixture.BASE)
