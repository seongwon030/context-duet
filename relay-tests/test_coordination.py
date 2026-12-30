import re
import unittest
import test_always
import always
import autosave


class CoordinationTests(unittest.TestCase):
    setUp = test_always.AlwaysTests.setUp
    fire = test_always.AlwaysTests.fire
    setup_pair = test_always.AlwaysTests.setup_pair
    edit = test_always.AlwaysTests.edit
    git = test_always.AlwaysTests.git

    def post(self, agent='cx', **kwargs):
        return self.fire(agent, kind='PostToolUse', tool_name='Bash',
                         tool_input={'command':'pwd'}, **kwargs)

    def test_delegated_decision_then_change_and_receipt(self):
        rt = self.setup_pair()
        self.fire('cl','계약은 berry_v2')
        first = self.post()
        self.assertIn('berry_v2', first)
        self.assertNotIn('berry_v2', self.post())
        self.edit(rt,'cl','NOTES.md','실패 원인은 fruit_id',stop=False)
        update = self.post()
        self.assertIn('fruit_id',update)
        self.assertNotIn('fruit_id',self.post())
        token = re.search(r'\[duet:[a-f0-9]{12}\]',update)[0]
        rt.sync()
        self.assertEqual(rt.state()['coordination']['codex']['acknowledged'],0)
        self.fire('cx','완료 '+token,'Stop')
        rt.sync()
        counts = rt.state()['coordination']['codex']
        self.assertEqual([counts[k] for k in ('delivered','acknowledged','pending')],[2,1,1])
        self.assertNotIn('fruit_id',(self.records/always.MARK).read_text())

    def test_reverse_and_private_reader(self):
        rt = self.setup_pair()
        self.edit(rt,'cx','api.py','def jelly_api(): pass')
        self.assertIn('jelly_api',self.fire('cl','read'))
        self.assertEqual('def jelly_api(): pass',always.peer_view(self.root,'claude','api.py')[0]['text'])
        self.assertEqual([],always.peer_view(self.root,'codex','api.py'))
        self.fire('cl','/relay live off',turn='2')
        self.assertEqual([],always.peer_view(self.root,'claude','api.py'))

    def test_disabled_redacted_and_wrong_branch(self):
        rt = self.setup_pair()
        self.fire('cl','password=secret-abc')
        self.edit(rt,'cl','NOTES.md','hidden_fact',stop=False)
        self.assertNotIn('hidden_fact',self.post())
        self.assertNotIn('secret-abc',self.post())
        self.git('switch','-q','-c','other')
        self.assertFalse(self.post())

    def test_no_share(self):
        always.enable(self.root,'parallel','off',False,False)
        self.fire('cl','private-decision')
        self.assertNotIn('private-decision',self.post())

    def test_late_decision_keeps_turn_open_until_followup_and_merge(self):
        rt = self.setup_pair()
        self.fire('cl', 'adapt the client')
        self.edit(rt, 'cl', 'client.py', 'pending', stop=False)
        self.edit(rt, 'cx', 'notes.md', 'delivery_6200')
        out = self.fire('cl', 'waiting', 'Stop', raw=True)
        self.assertEqual(out.get('decision'), 'block')
        self.assertIn('delivery_6200', out['reason'])
        token = re.search(r'\[duet:[a-f0-9]{12}\]', out['reason'])[0]
        rt.sync()
        member = always.read(self.records)['members']['claude']
        draft = self.records / '.drafts' / (member['key'] + '.json')
        self.assertEqual(autosave.read(draft)['turns'][-1]['status'], '미완료')
        self.assertEqual(member['status'], 'working')
        self.assertNotIn('stamp', member)
        self.assertFalse((self.root/'client.py').exists())
        self.assertNotIn('delivery_6200', self.post('cl'))
        self.edit(rt, 'cl', 'client.py', 'delivery_6200', stop=False)
        self.assertFalse(self.fire('cl', token, 'Stop', raw=True, stop_hook_active=True))
        self.assertEqual(autosave.read(draft)['turns'][-1]['reply'], token)
        rt.sync()
        rt.session.join(15)
        self.assertEqual(rt.session.state()['phase'], 'merged')
        self.assertEqual((self.root/'client.py').read_text(), 'delivery_6200')
        self.assertEqual(always.read(self.records)['members']['claude']['acknowledged'], 1)

    def test_delegated_stop_once_even_if_host_omits_active_flag(self):
        rt = self.setup_pair()
        self.post()
        self.edit(rt, 'cl', 'api.json', '{"key":"orchard"}', stop=False)
        out = self.fire('cx', 'waiting', 'Stop', raw=True)
        self.assertIn('orchard', out.get('reason', ''))
        self.edit(rt, 'cl', 'api.json', '{"key":"updated"}', stop=False)
        self.assertFalse(self.fire('cx', 'done', 'Stop', raw=True))
        self.assertEqual(always.read(self.records)['members']['codex']['status'], 'done')
        self.assertIn('updated', self.post(turn='2'))

    def test_seen_unacknowledged_and_chat_do_not_continue(self):
        rt = self.setup_pair()
        self.fire('cx', 'read')
        self.fire('cl', 'draft')
        self.edit(rt, 'cl', 'notes.md', 'berry', stop=False)
        self.assertIn('berry', self.post())
        self.fire('cl', 'finished', 'Stop', raw=True)
        self.assertFalse(self.fire('cx', 'done', 'Stop', raw=True))

    def test_interrupted_or_unrelated_stop_never_continues(self):
        rt = self.setup_pair()
        self.post()
        self.edit(rt, 'cl', 'notes.md', 'berry', stop=False)
        for extra in ({'turn':'old'}, {'session':'other'}, {'agent_id':'sub'}):
            self.assertFalse(self.fire('cx', 'done', 'Stop', raw=True, **extra))
        self.assertFalse(self.fire('cx', 'done', 'Stop', raw=True, stop_hook_active=True))
        self.assertEqual(always.read(self.records)['members']['codex']['status'], 'interrupted')

    def test_stop_respects_private_peer(self):
        rt = self.setup_pair()
        self.post()
        self.fire('cl', 'password=secret-abc')
        self.edit(rt, 'cl', 'notes.md', 'hidden_fact', stop=False)
        self.assertFalse(self.fire('cx', 'done', 'Stop', raw=True))

    def test_stop_respects_no_share(self):
        rt = self.setup_pair(share=False)
        self.post()
        self.edit(rt, 'cl', 'notes.md', 'hidden_fact', stop=False)
        self.assertFalse(self.fire('cx', 'done', 'Stop', raw=True))

    def test_late_ordinary_code_does_not_continue(self):
        rt = self.setup_pair()
        self.post()
        self.edit(rt, 'cl', 'utils.py', 'value = 5', stop=False)
        self.assertFalse(self.fire('cx', 'done', 'Stop', raw=True))

    def test_late_failure_after_seen_revision_continues(self):
        rt = self.setup_pair()
        self.edit(rt, 'cl', 'result.log', 'first revision', stop=False)
        self.assertIn('first revision', self.post())
        self.edit(rt, 'cl', 'result.log', 'check failed', stop=False)
        out = self.fire('cx', 'done', 'Stop', raw=True)
        self.assertEqual(out.get('decision'), 'block')
        self.assertIn('check failed', out['reason'])

    def test_interrupted_continuation_cannot_merge(self):
        rt = self.setup_pair()
        self.edit(rt, 'cx', 'client.py', 'pending', stop=False)
        self.edit(rt, 'cl', 'notes.md', 'new_key')
        self.assertEqual(self.fire('cx', 'waiting', 'Stop', raw=True)['decision'], 'block')
        self.assertFalse(self.fire('cx', kind='Interrupt', raw=True))
        rt.sync()
        member = always.read(self.records)['members']['codex']
        self.assertEqual(member['status'], 'interrupted')
        self.assertNotIn('stamp', member)

    def test_new_decisions_continue_twice_then_defer_to_next_turn(self):
        rt=self.setup_pair()
        self.post()
        for version in ('first','second','third'):
            self.edit(rt,'cl','notes.md',version,stop=False)
            out=self.fire('cx','ready','Stop',raw=True,stop_hook_active=version!='first')
            if version=='third':
                self.assertFalse(out)
            else:
                self.assertIn(version,out.get('reason',''))
        self.assertIn('third',self.post(turn='2'))
