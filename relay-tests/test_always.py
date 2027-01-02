import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import test_live
import test_relay

sys.path.insert(0,str(test_relay.SCRIPT.parent))
import always
import always_service
import relay
import protect


class AlwaysTests(unittest.TestCase):
    git = test_relay.RelayTests.git
    fire = test_live.LiveTests.fire

    def setUp(self):
        test_relay.RelayTests.setUp(self)
        self.root = self.root.resolve()
        env = patch.dict(os.environ,self.env)
        env.start()
        self.addCleanup(env.stop)
        self.records = relay.history(self.root,relay.storage(self.root,True),True)

    def setup_pair(self, share=True):
        cfg = always.enable(self.root, 'parallel','off',False,share)
        runtime = always_service.Runtime(self.root,self.records,cfg)
        self.addCleanup(runtime.close)
        return runtime

    def test_opt_in_plain_prompts_and_revocation(self):
        self.fire('cx','one')
        self.assertFalse((self.records/always.MARK).exists())
        always.enable(self.root,'shared','off',False,True)
        self.fire('cx','기준은 청포도')
        self.assertIn('청포도',self.fire('cl','기준은?'))
        self.assertNotIn('청포도',(self.records/always.MARK).read_text())
        always.disable(self.root)
        self.assertFalse(self.fire('cl','다시',turn='2'))
        self.assertFalse((self.records/always.MARK).exists())

    def test_no_background_or_wrong_branch(self):
        always.enable(self.root,'shared','off',False,True)
        self.fire('cx','This is an app-generated request for a suggested next user message.')
        self.fire('cl','work',agent_id='sub')
        self.git('switch','-q','-c','other')
        self.fire('cx','ordinary')
        self.assertFalse(always.read(self.records)['events'])

    def edit(self,rt,agent,name,value,turn='1',stop=True):
        side = 'codex' if agent=='cx' else 'claude'
        path=rt.session.trees[side]/name
        args=dict(tool_name='apply_patch',tool_input={'command':f'*** Begin Patch\n*** Update File: {path}\n*** End Patch'}) if agent=='cx' else dict(tool_name='Edit',tool_input={'file_path':str(path)})
        self.assertFalse(self.fire(agent,kind='PreToolUse',raw=True,turn=turn,**args).get('hookSpecificOutput',{}).get('permissionDecision'))
        path.write_text(value)
        self.fire(agent,kind='PostToolUse',raw=True,turn=turn,**args)
        if stop:self.fire(agent,'complete','Stop',turn=turn,raw=True)

    def test_no_command_pair_and_delegated_tool_undo(self):
        rt=self.setup_pair()
        self.assertIn(str(rt.session.trees['claude']),self.fire('cl','change'))
        self.edit(rt,'cx','home.txt','new',stop=False)
        self.edit(rt,'cl','other.txt','two')
        late=self.fire('cx','done','Stop',raw=True)
        self.assertIn('other.txt',late['reason'])
        self.fire('cx','done','Stop',raw=True,stop_hook_active=True)
        rt.sync()
        rt.session.join(15)
        self.assertEqual(rt.session.state()['phase'],'merged',rt.session.state()['message'])
        self.assertEqual(self.file.read_text(),'new')
        self.assertEqual((self.root/'other.txt').read_text(),'two')
        rt.session.action({'action':'undo'})
        rt.session.join(10)
        self.assertEqual(self.file.read_text(),'start')

    def test_original_edit_denied_and_branch_still_guarded(self):
        rt=self.setup_pair()
        denied=self.fire('cx',kind='PreToolUse',raw=True,tool_name='apply_patch',tool_input={'command':'*** Begin Patch\n*** Update File: home.txt\n*** End Patch'})
        self.assertEqual(denied['hookSpecificOutput']['permissionDecision'],'deny')
        self.assertIn(str(rt.session.trees['codex']),denied['hookSpecificOutput']['permissionDecisionReason'])
        self.assertFalse(rt.session.state()['files'])

    def test_no_stale_stop_or_later_file(self):
        rt=self.setup_pair()
        self.edit(rt,'cl','other.txt','later',stop=False)
        self.fire('cl','complete','Stop',turn='earlier')
        self.edit(rt,'cx','home.txt','new')
        rt.sync()
        self.assertEqual(rt.session.data['phase'],'open')
        late = self.fire('cl','complete','Stop',raw=True)
        self.assertEqual(late.get('decision'), 'block')
        self.assertIn('home.txt', late['reason'])
        self.assertFalse(self.fire('cl','complete','Stop',raw=True,stop_hook_active=True))
        self.assertTrue(always.read(self.records)['members']['claude'].get('stamp'))
        (rt.session.trees['codex']/'home.txt').write_text('after')
        rt.sync()
        self.assertEqual(rt.session.data['phase'],'open')
        self.assertEqual(self.file.read_text(),'start')

    def test_conflict_waits_for_review(self):
        rt=self.setup_pair()
        self.edit(rt,'cx','home.txt','first')
        self.edit(rt,'cl','home.txt','second')
        rt.sync()
        self.assertEqual(rt.session.state()['phase'],'conflict')
        self.assertEqual(self.file.read_text(),'start')

    def test_rearm_after_undo_without_setup(self):
        rt=self.setup_pair()
        self.edit(rt,'cx','home.txt','new')
        self.edit(rt,'cl','other.txt','two')
        rt.sync()
        rt.session.join(15)
        refused=self.fire('cl',kind='PreToolUse',tool_name='Edit',turn='2',raw=True,
                          tool_input={'file_path':str(rt.session.trees['claude']/'home.txt')})
        self.assertEqual(refused['hookSpecificOutput']['permissionDecision'],'deny')
        rt.session.action({'action':'undo'})
        rt.session.join(10)
        message=self.fire('cl','next',turn='3')
        cfg=always.read(self.records)
        self.assertNotEqual(cfg['name'],rt.session.name)
        self.assertIn(cfg['trees']['claude'],message)
        self.assertNotIn('codex',cfg['members'])
        always.disable(self.root)
        self.assertFalse(self.fire('cx','next',turn='4'))

    def test_file_changed_after_tool_before_stop(self):
        rt=self.setup_pair()
        self.edit(rt,'cl','other.txt','later',stop=False)
        (rt.session.trees['claude']/'other.txt').write_text('unexpected')
        self.fire('cl','complete','Stop')
        self.assertFalse(always.read(self.records)['members']['claude'].get('stamp'))

    def test_unknown_shell_cannot_update_original(self):
        self.setup_pair()
        for command in ['git restore home.txt','npm run rewrite','echo x > home.txt']:
            response=self.fire('cl',kind='PreToolUse',tool_name='Bash',raw=True,
                               tool_input={'command':command})
            self.assertEqual(response['hookSpecificOutput']['permissionDecision'],'deny')
        self.assertFalse(self.fire('cl',kind='PreToolUse',tool_name='Bash',raw=True,
                                  tool_input={'command':'git status --short'}))

    def test_idle_closes_dashboard_then_chat_restarts_it(self):
        import socket
        import subprocess
        import time
        from urllib.parse import urlsplit

        always.enable(self.root,'shared','off')
        self.fire('cx','start')
        menu=always.home()/'menu.json'

        def wait_for_dashboard(active):
            for _ in range(100):
                if menu.exists():
                    url=json.loads(menu.read_text())['projects'][0]['url']
                    if bool(url)==active:
                        return url
                time.sleep(.05)
            self.fail('Unexpected dashboard state')

        with subprocess.Popen([sys.executable,'-I','-B',always_service.__file__],
                              cwd=self.home,env=self.env) as worker:
            try:
                first=wait_for_dashboard(True)
                port=urlsplit(first).port
                with socket.create_connection(('127.0.0.1',port),timeout=2):
                    pass
                cfg=always.read(self.records)
                cfg['updated']-=always_service.IDLE+1
                protect.save(self.records,cfg,always.MARK)
                wait_for_dashboard(False)
                with self.assertRaises(OSError):
                    socket.create_connection(('127.0.0.1',port),timeout=2).close()
                self.fire('cl','continue')
                self.assertNotEqual(first,wait_for_dashboard(True))
            finally:
                worker.terminate()
                worker.wait(timeout=8)

    def review(self,agent='cl',turn='1'):
        self.fire(agent,'검토만',turn=turn)
        self.fire(agent,'확인했습니다','Stop',turn=turn,raw=True)

    def test_dynamic_routes_design_files_and_hidden_paths_are_counted(self):
        rt=self.setup_pair(share=False)
        names=['app/@shop/[id]/page.css', 'tokens.css', 'PasswordInput.tsx','docs!note.md']
        for name in names:
            (rt.session.trees['codex']/name).parent.mkdir(parents=True,exist_ok=True)
            self.edit(rt,'cx',name,'/* safe */',stop=False)
        self.fire('cx','완료','Stop')
        self.edit(rt,'cl','other.txt','ok')
        cfg=always.read(self.records)
        self.assertNotIn('docs!note', json.dumps(cfg['events']))
        self.assertTrue(cfg['members']['codex'].get('stamp'))
        rt.sync()
        rt.session.join(15)
        self.assertEqual(rt.state()['phase'],'merged',rt.state()['message'])
        self.assertTrue(all((self.root/name).is_file() for name in names))

    def test_reviewer_and_reverted_paths(self):
        rt=self.setup_pair(share=False)
        self.edit(rt,'cx','home.txt','do not publish',stop=False)
        self.edit(rt,'cx','home.txt','start',stop=False)
        self.edit(rt,'cx','new.txt','approved')
        self.review()
        rt.sync()
        rt.session.join(15)
        self.assertEqual(rt.state()['phase'],'merged')
        self.assertEqual(self.file.read_text(),'start')
        self.assertEqual((self.root/'new.txt').read_text(),'approved')

    def test_empty_reviews_wait_for_changes(self):
        rt=self.setup_pair(share=False)
        self.review('cx')
        self.review('cl')
        rt.sync()
        self.assertEqual(rt.state()['phase'],'open')
        self.assertIn('변경', rt.state()['waiting'])
        self.assertFalse(rt.state()['canRetry'])

    def test_expired_completion_requires_manual_confirmation_of_reviewed_revision(self):
        rt=self.setup_pair(share=False)
        self.edit(rt,'cx','home.txt','approved')
        self.edit(rt,'cl','other.txt','agreed')
        cfg=always.read(self.records)
        cfg['members']['codex']['time'] -= always_service.IDLE+5
        protect.save(self.records,cfg,always.MARK)
        rt.sync()
        state=rt.state()
        self.assertIn('만료',state['waiting'])
        self.assertTrue(state['canRetry'])
        self.assertEqual(self.file.read_text(),'start')
        with self.assertRaises(ValueError):
            rt.action(dict(action='retry',revision='old'))
        rt.action(dict(action='retry',revision=state['revision']))
        rt.session.join(15)
        self.assertEqual(self.file.read_text(),'approved')

    def test_retry_cannot_approve_busy_or_missing_peer(self):
        rt=self.setup_pair(share=False)
        self.edit(rt,'cx','home.txt','pending')
        for prompt in (False,True):
            if prompt:
                self.fire('cl','working')
            rt.sync()
            state=rt.state()
            self.assertIn('Claude Code',state['waiting'])
            self.assertFalse(state['canRetry'])
            with self.assertRaises(ValueError):
                rt.action(dict(action='retry',revision=state['revision']))
        self.assertEqual(self.file.read_text(),'start')

    def test_next_sessions_carry_uncommitted_results_without_staging(self):
        rt=self.setup_pair(share=False)
        head=self.git('rev-parse','HEAD')
        self.edit(rt,'cx','home.txt','first')
        self.edit(rt,'cl','added.txt','initial')
        for turn in ('2','3'):
            rt.sync()
            rt.session.join(15)
            self.assertEqual(rt.state()['phase'],'merged',rt.state()['message'])
            hint=self.fire('cl','next',turn=turn)
            cfg=always.read(self.records)
            self.assertNotEqual(rt.session.name,cfg['name'])
            self.assertIn(cfg['trees']['claude'],hint)
            rt=always_service.Runtime(self.root,self.records,cfg)
            self.addCleanup(rt.close)
            for tree in rt.session.trees.values():
                self.assertEqual((tree/'home.txt').read_text(),self.file.read_text())
                self.assertEqual((tree/'added.txt').read_text(),'initial')
            self.assertFalse(rt.state()['files'])
            self.edit(rt,'cx','home.txt',turn,turn=turn)
            self.review(turn=turn)
        rt.sync()
        rt.session.join(15)
        self.assertEqual(self.file.read_text(),'3')
        self.assertEqual(self.git('rev-parse','HEAD'),head)
        self.assertEqual(self.git('diff','--cached'),b'')
        rt.action({'action':'undo'})
        rt.session.join(15)
        self.assertEqual(self.file.read_text(),'2')
        self.assertEqual((self.root/'added.txt').read_text(),'initial')

    def test_uncommitted_merge_modified_by_user_is_not_carried(self):
        rt=self.setup_pair(share=False)
        self.edit(rt,'cx','home.txt','first')
        self.edit(rt,'cl','added.txt','initial')
        rt.sync()
        rt.session.join(15)
        self.file.write_text('user')
        self.fire('cl','next',turn='2')
        self.assertEqual(rt.session.name,always.read(self.records)['name'])
        self.assertEqual(self.file.read_text(),'user')

    def test_failed_validation_can_be_reworked_in_same_tree(self):
        rt=self.setup_pair(share=False)
        self.edit(rt,'cx','metadata.json','{')
        self.review()
        rt.sync()
        rt.session.join(15)
        self.assertEqual(rt.state()['phase'],'failed')
        self.assertFalse((self.root/'metadata.json').exists())
        self.assertIn(str(rt.session.trees['codex']),self.fire('cx','fix',turn='2'))
        self.edit(rt,'cx','metadata.json','{"ok":true}',turn='2')
        rt.sync()
        rt.session.join(15)
        self.assertEqual(rt.state()['phase'],'merged',rt.state()['message'])
        self.assertEqual((self.root/'metadata.json').read_text(),'{"ok":true}')

    def test_delegated_inspection_starts_new_session_and_rejects_old_turn(self):
        rt=self.setup_pair(share=False)
        self.edit(rt,'cx','home.txt','first')
        self.edit(rt,'cl','added.txt','initial')
        rt.sync()
        rt.session.join(15)
        args=dict(tool_name='Bash',tool_input={'command':'pwd'})
        old=self.fire('cl',kind='PreToolUse',turn='1',raw=True,**args)
        self.assertEqual(old['hookSpecificOutput']['permissionDecision'],'deny')
        self.assertEqual(always.read(self.records)['name'],rt.session.name)
        fresh=self.fire('cl',kind='PreToolUse',turn='2',raw=True,**args)
        self.assertFalse(fresh)
        hint=self.fire('cl',kind='PostToolUse',turn='2',**args)
        cfg=always.read(self.records)
        self.assertNotEqual(cfg['name'],rt.session.name)
        self.assertIn(cfg['trees']['claude'],hint)
        self.assertEqual((Path(cfg['trees']['claude'])/'home.txt').read_text(),'first')

    def test_missing_stop_can_be_confirmed_after_timeout_then_conflict_resolved(self):
        rt=self.setup_pair(share=False)
        self.edit(rt,'cx','home.txt','first',stop=False)
        self.edit(rt,'cl','home.txt','second')
        cfg=always.read(self.records)
        cfg['members']['codex']['time'] -= always_service.IDLE+1
        protect.save(self.records,cfg,always.MARK)
        rt.sync()
        state=rt.state()
        self.assertTrue(state['canRetry'])
        rt.action(dict(action='retry',revision=state['revision']))
        self.assertEqual(rt.state()['phase'],'conflict')
        rt.action(dict(action='merge',revision=rt.state()['revision'],choices={'home.txt':'claude'}))
        rt.session.join(15)
        self.assertEqual(self.file.read_text(),'second')

    def test_blocked_scan_recovers_after_original_is_restored(self):
        rt=self.setup_pair(share=False)
        self.edit(rt,'cx','home.txt','first')
        self.review()
        self.file.write_text('user')
        rt.sync()
        self.assertTrue(rt.state()['scanError'])
        self.assertEqual(self.file.read_text(),'user')
        self.file.write_text('start')
        rt.session._refresh(True)
        state=rt.state()
        self.assertTrue(state['canRetry'])
        rt.action(dict(action='retry',revision=state['revision']))
        rt.session.join(15)
        self.assertEqual(self.file.read_text(),'first')

    def test_status_respects_live_revocation_on_repeat(self):
        import always_setup, io
        from contextlib import redirect_stdout
        cfg = always.enable(self.root, 'parallel', 'off')
        self.fire('cx', '$relay live auto off')
        with patch.object(always_setup, 'manage'), patch.object(always_setup.relay, 'repository', return_value=self.root), \
                patch('sys.argv', ['always_setup.py', 'setup', '--parallel', '--web', 'off']), \
                redirect_stdout(io.StringIO()) as output:
            always_setup.main()
        self.assertIn('Live off', output.getvalue())
        self.assertEqual(always.read(self.records)['name'], cfg['name'])
