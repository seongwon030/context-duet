"""Keep real worktree conflicts separate from candidate validation failures."""
import unittest
from unittest.mock import patch
import test_compose as base
import duet_merge
import safety


class Staged(unittest.TestCase):
    git = base.Composition.git
    call = base.Composition.call
    setUp = base.Composition.setUp
    register = base.Composition.register
    finish = base.Composition.finish
    scan = base.Composition.scan

    def prepare(self, final=base.CHECK):
        self.register(final)
        (self.a.parent/'guide.md').write_text('new')
        (self.a.parent/'flag.py').write_text('value=1')
        (self.b.parent/'flag.py').write_text('value=2')

    def partial(self, code):
        self.call('verify','set-partial','--','python3','-c',code)

    def resolve(self, state):
        self.session.action(dict(action='merge',revision=state['revision'],choices={'flag.py':'claude'}))
        self.session.join(15)
        return self.session.state()

    def check_review(self, state):
        self.assertEqual([f['path'] for f in state['files'] if f['conflict']], ['flag.py'])
        self.assertTrue(next(f for f in state['files'] if f['path']=='rates.py')['composed'])

    def test_final_only_waits_and_cannot_be_bypassed(self):
        self.prepare()
        preview=self.scan()
        self.assertEqual(preview['independent'], [])
        with self.assertRaises(ValueError):
            duet_merge.merge(self.root,self.base,self.trees,self.session.folder,preview['revision'],{},partial=True)
        state=self.finish()
        self.assertEqual(state['phase'],'conflict')
        self.assertFalse((self.root/'guide.md').exists())
        self.check_review(state)
        self.assertEqual(self.resolve(state)['phase'],'merged')

    def test_split_validation_and_undo(self):
        self.prepare(base.CHECK+"\nassert open('guide.md').read()=='new' and open('flag.py').read()=='value=2'")
        old=self.scan()
        self.partial("assert open('guide.md').read()=='new' and not __import__('os').path.exists('flag.py')")
        with self.assertRaises(ValueError):
            duet_merge.merge(self.root,self.base,self.trees,self.session.folder,old['revision'],{},partial=True)
        state=self.finish()
        self.assertEqual(state['published'],['guide.md'])
        self.assertEqual(state['phase'],'conflict')
        self.assertEqual(self.file.read_text(),base.BASE)
        self.assertEqual(self.resolve(state)['phase'],'merged')
        self.session.action(dict(action='undo'))
        self.session.join(15)
        self.assertFalse((self.root/'guide.md').exists())
        self.assertEqual(self.file.read_text(),base.BASE)

    def test_partial_failure_keeps_remaining_candidates(self):
        self.prepare()
        self.partial('raise SystemExit(2)')
        state=self.finish()
        self.assertEqual(state['phase'],'failed')
        self.assertIn('부분',state['message'])
        self.assertEqual(state['published'],[])
        self.check_review(state)
        self.assertEqual(self.git('status','--porcelain'),b'')
        self.assertEqual(self.resolve(state)['phase'],'merged')

    def test_unknown_failure_preserves_other_candidates(self):
        self.prepare('raise SystemExit(3)')
        state=self.resolve(self.finish())
        self.assertEqual(state['phase'],'failed')
        self.assertIn('최종',state['message'])
        self.check_review(state)
        self.assertEqual(self.git('status','--porcelain'),b'')

    def test_change_after_partial_cannot_disable_final(self):
        self.prepare('raise SystemExit(4)')
        self.partial('pass')
        state=self.finish()
        self.assertEqual(state['published'],['guide.md'])
        self.call('verify','off')
        with self.assertRaises(ValueError): self.resolve(state)
        self.assertEqual(self.file.read_text(),base.BASE)
        self.session.action(dict(action='undo'))
        self.session.join(15)
        self.assertFalse((self.root/'guide.md').exists())

    def test_infrastructure_error_not_a_content_conflict(self):
        self.register()
        with patch.object(safety,'validate',side_effect=ValueError('검사 환경 오류')):
            state=self.finish()
        self.assertEqual(state['phase'],'failed')
        self.assertFalse(state['files'][0]['conflict'])
        self.session.action(dict(action='merge',revision=state['revision'],choices={}))
        self.session.join(15)
        self.assertEqual(self.session.state()['phase'],'merged')

    def test_selective_rejection_of_one_file(self):
        self.prepare()
        state=self.scan()
        annotated=duet_merge.scan(self.root,self.base,self.trees,
                                  rejected={'revision':state['revision'],'paths':['rates.py']})
        self.assertEqual({f['path'] for f in annotated['files'] if f['conflict']},{'rates.py','flag.py'})
        self.check_review(self.scan())

    def test_partial_registration_requires_final_and_can_be_cleared(self):
        self.call('verify','set-partial','--','python3','-c','pass',ok=False)
        self.register()
        self.partial('pass')
        self.assertIn('partial ON',self.call('verify','status'))
        self.assertIn('partial OFF',self.call('verify','off-partial'))
        self.assertIn('verify ON',self.call('verify','status'))

    def test_composed_calculation_waits_for_final_even_when_only_docs_conflict(self):
        self.register()
        self.partial("pass")
        (self.a.parent/'notice.md').write_text('one')
        (self.b.parent/'notice.md').write_text('two')
        self.assertNotIn('rates.py', self.scan()['independent'])

    def test_unavailable_command_does_not_reject_composition(self):
        self.register("raise SystemExit(127)")
        state=self.finish()
        self.assertEqual(state["phase"], "failed")
        self.assertFalse(state["files"][0]["conflict"])

    def test_legacy_partial_without_config_requires_undo(self):
        import protect
        self.prepare()
        self.partial("pass")
        state=self.finish()
        folder=self.session.folder
        receipt=protect.load(folder,duet_merge.PARTIAL)
        del receipt['checks']
        protect.save(folder,receipt,duet_merge.PARTIAL)
        self.call('verify','off')
        with self.assertRaises(ValueError):
            duet_merge.scan(self.root,self.base,self.trees,folder=folder)
        self.session.action(dict(action='undo'))
        self.session.join(15)
        self.assertFalse((self.root/'guide.md').exists())
