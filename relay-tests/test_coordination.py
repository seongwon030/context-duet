import re
import unittest
import test_always
import always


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
