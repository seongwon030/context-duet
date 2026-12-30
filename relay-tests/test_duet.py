"""Use real temporary Git repositories, hook processes and loopback requests."""
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import unittest
from unittest.mock import patch

import test_live
import test_relay

sys.path.insert(0, str(test_relay.SCRIPT.parent))
import duet
import duet_server
import protect


class DuetTests(unittest.TestCase):
    git = test_relay.RelayTests.git
    fire = test_live.LiveTests.fire

    def setUp(self):
        test_relay.RelayTests.setUp(self)
        self.root = self.root.resolve()
        self.file = self.root / 'home.txt'
        env = patch.dict(os.environ, self.env)
        env.start()
        self.addCleanup(env.stop)
        self.session = duet.Session(self.root, 'spring')
        self.addCleanup(self.session.close)
        self.cx, self.cl = (self.session.trees[k] for k in ('codex', 'claude'))

    def done(self,who):
        side = self.session.state()["agents"][who]
        self.session.action(dict(action="done",who=who,stamp=side.get("stamp")))

    def finish(self):
        self.done('codex')
        self.done('claude')
        self.session.join(15)

    def test_both_confirm_publish_and_restart_undo(self):
        self.assertNotEqual(self.cx, self.cl)
        (self.cx/'home.txt').write_text('codex')
        (self.cl/'other.txt').write_text('claude')
        self.assertEqual(self.file.read_text(), 'start')
        self.finish()
        self.assertEqual(self.session.state()['phase'], 'merged', self.session.state())
        self.assertEqual(self.file.read_text(), 'codex')
        self.assertEqual((self.root/'other.txt').read_text(), 'claude')
        self.session.close()
        with duet.Session(self.root, 'spring') as again:
            self.assertEqual(again.state()['phase'], 'merged')
            again.action(dict(action='undo'))
            again.join(15)
            self.assertEqual(again.state()['phase'], 'restored')
        self.assertEqual(self.file.read_text(), 'start')
        self.assertFalse((self.root/'other.txt').exists())

    def test_stale_browser_approval_is_rejected(self):
        (self.cx/'home.txt').write_text('one')
        old = self.session.state()['agents']['codex'].get('stamp')
        (self.cx/'home.txt').write_text('two')
        with self.assertRaises(ValueError):
            self.session.action(dict(action='done',who='codex', stamp=old))
        self.assertFalse(self.session.state()['agents']['codex']['done'])

    def test_no_changes_does_not_offer_undo(self):
        self.done('codex')
        with self.assertRaises(ValueError):
            self.done('claude')
        self.assertEqual(self.session.state()['phase'],'open')

    def test_completed_publication_survives_crash_and_missing_worktree(self):
        (self.cx/'home.txt').write_text('after')
        self.finish()
        self.assertEqual(self.file.read_text(),'after')
        self.session.close()
        folder = self.session.folder
        doc = protect.load(folder,'session')
        doc['phase'] = 'merging'
        protect.save(folder,doc,'session')
        self.git('worktree','remove',str(self.cl))
        with duet.Session(self.root,'spring') as again:
            with self.assertRaises((ValueError, OSError, subprocess.SubprocessError)):
                again.check_trees()
            self.assertEqual(again.state()['phase'],'merged')
            again.action({'action':'undo'})
            again.join(10)
            self.assertEqual(self.file.read_text(),'start')

    def test_explicit_title_only(self):
        self.fire('cx','[작업] 좌석 설정\n미공개 문장',cwd=self.cx)
        state = self.session.state()
        self.assertEqual(state['agents']['codex']['task'],'좌석 설정')
        self.assertNotIn('미공개 문장',str(state))

    def test_conflict_choice_bound_to_revision(self):
        for path in (self.cx, self.cl):
            (path/'home.txt').write_text(path.name)
        self.finish()
        s = self.session.state()
        self.assertEqual(s['phase'], 'conflict')
        self.assertEqual(self.file.read_text(), 'start')
        (self.cx/'home.txt').write_text('changed')
        with self.assertRaises(ValueError):
            self.session.action(dict(action='merge', revision=s['revision'], choices={'home.txt':'codex'}))
        self.assertEqual(self.file.read_text(), 'start')

    def test_edit_after_done_invalidates_first_confirmation(self):
        (self.cx/'home.txt').write_text('one')
        self.done('codex')
        (self.cx/'home.txt').write_text('two')
        self.done('claude')
        self.session.join(10)
        self.assertEqual(self.file.read_text(), 'start')
        self.assertFalse(self.session.state()['agents']['codex']['done'])

    def test_hook_reports_only_matched_agent_and_filters_suggestions(self):
        self.fire('cx','This is an app-generated request for a suggested next user message.',cwd=self.cx)
        self.fire('cl','wrong app',cwd=self.cx)
        self.fire('cx','password=FAKE-NORECORD',cwd=self.cx)
        self.fire('cx','홈 화면 수정',cwd=self.cx,turn='4')
        self.fire('cx',kind='PostToolUse',cwd=self.cx,turn='4',tool_name='Read',tool_input={'file_path':str(self.cx/'home.txt')})
        state = self.session.state()
        self.assertNotIn('홈 화면', str(state))
        text = json.dumps(state, ensure_ascii=False)
        self.assertIn('home.txt',text)
        for s in ['app-generated','wrong app','FAKE-NORECORD']:
            self.assertNotIn(s,text)

    def test_concurrent_server_denied_and_invalid_session_names(self):
        for name in ('spring','../bad','x/y'):
            with self.assertRaises(ValueError):
                duet.Session(self.root, name)

    def test_changed_base_never_publishes(self):
        (self.cx/'home.txt').write_text('incoming')
        self.git('switch','-qc','other')
        with self.assertRaises(ValueError):
            self.finish()
        self.assertNotEqual(self.session.state()['phase'], 'merged')
        self.assertEqual(self.file.read_text(),'start')

    def test_reject_sensitive_or_incomplete_tasks(self):
        for goal,tasks in [('password=FAKE-DEMO',{}), ('run',{'codex':'one'}), ('',{ }), ('hello', ['bad'])]:
            with self.assertRaises(ValueError):
                self.session.action(dict(action='run', goal=goal, tasks=tasks))
        self.assertEqual(self.session.state()['phase'],'open')

    def test_dashboard_requires_loopback_host_token_origin_and_streams(self):
        server = duet_server.Server(self.session, 0)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        client = http.client.HTTPConnection(*server.server_address,timeout=6)
        self.addCleanup(client.close)
        auth={'Authorization':'Bearer '+server.token}
        for headers in [{},dict(auth, Host='foreign.test'),dict(auth,Origin='https://foreign.test')]:
            client.request('GET','/state',headers=headers)
            res = client.getresponse()
            self.assertEqual(res.status,403)
            res.read()
        body=json.dumps(dict(action='merge', choices={'large':{'hunks':[{'text':'a'*70000}]}}))
        with patch.object(self.session,'action') as action:
            client.request('POST','/action',body,dict(auth,**{'Content-Type':'application/json'}))
            res=client.getresponse()
            self.assertEqual(res.status,200)
            res.read()
            action.assert_called_once_with(json.loads(body))
        client.request('GET','/events',headers=auth)
        res=client.getresponse()
        self.assertEqual(res.status,200)
        self.assertIn(b'"spring"', res.readline())
        (self.cx/'home.txt').write_text('real event')
        for _ in range(10):
            if b'real event' in res.readline():
                return
        self.fail('missing live file update')

class PartialSession(unittest.TestCase):
    git = DuetTests.git
    setUp = DuetTests.setUp
    done = DuetTests.done
    finish = DuetTests.finish

    def test_partial_then_resolve_and_undo(self):
        (self.cx/'home.txt').write_text('left')
        (self.cl/'home.txt').write_text('right')
        (self.cl/'Guide.md').write_text('## notes')
        self.finish()
        preview = self.session.state()
        self.assertEqual(preview['phase'],'conflict')
        self.assertEqual(preview['published'],['Guide.md'])
        self.assertEqual(self.file.read_text(),'start')
        self.session.action(dict(action='merge',revision=preview['revision'],
                                 choices={'home.txt':{'hunks':[{'text':'both'}]}}))
        self.session.join(15)
        self.assertEqual(self.session.state()['phase'],'merged')
        self.assertEqual(self.file.read_text(),'both')
        self.session.action(dict(action='undo'))
        self.session.join(15)
        self.assertEqual(self.file.read_text(),'start')
        self.assertFalse((self.root/'Guide.md').exists())
