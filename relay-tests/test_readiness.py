"""Two regressions from the 7.0.1 desktop checkout exercise."""
import io
import os
import shutil
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from unittest.mock import patch

import test_always
import always
import always_setup
import test_webcheck
import webcheck


class Readiness(unittest.TestCase):
    setUp = test_always.AlwaysTests.setUp
    fire = test_always.AlwaysTests.fire
    setup_pair = test_always.AlwaysTests.setup_pair
    edit = test_always.AlwaysTests.edit
    git = test_always.AlwaysTests.git

    def project(self):
        for name, text in {'.gitignore':'node_modules/\n', 'tsconfig.json':'{}',
                           'app.ts':'export const price = 0',
                           'package.json':'{"devDependencies":{"typescript":"5.9.3"}}'}.items():
            (self.root/name).write_text(text)
        self.git('add', '.')
        self.git('commit', '-qm', 'ts project')

    def test_setup_checks_dependencies_even_without_preview(self):
        self.project()
        out = io.StringIO()
        self.addCleanup(os.chdir,os.getcwd())
        os.chdir(self.root)
        with patch.object(always_setup,'manage'), \
             patch.object(sys,'argv',['setup.py','setup','--parallel','--web','off']), redirect_stdout(out):
            always_setup.main()
        self.assertIn('typescript',out.getvalue())
        self.assertIn('npm install',out.getvalue())
        self.assertFalse((self.root/'node_modules').exists())

    @unittest.skipUnless(sys.platform=='darwin' and shutil.which('node'),'macOS web sandbox')
    def test_wait_then_publish_without_second_stop(self):
        self.project()
        rt=self.setup_pair(share=False)
        self.edit(rt,'cx','app.ts','export const price = 20')
        self.edit(rt,'cl','info.md','ok')
        rt.sync()
        rt.session.join(15)
        self.assertEqual(rt.state()['phase'],'open')
        self.assertIn('typescript',rt.state()['waiting'])
        self.assertFalse(rt.state()['canRetry'])
        self.assertEqual((self.root/'app.ts').read_text(),'export const price = 0')
        test_webcheck.WebCheck.install_typescript(self)
        rt.sync()
        rt.session.join(20)
        self.assertEqual(rt.state()['phase'],'merged',rt.state()['message'])
        self.assertEqual((self.root/'app.ts').read_text(),'export const price = 20')

    def test_dependency_wait_does_not_skip_new_stamp_check(self):
        self.project()
        rt=self.setup_pair(share=False)
        self.edit(rt,'cx','app.ts','export const price = 20')
        self.edit(rt,'cl','info.md','ok')
        rt.sync()
        self.assertIn('typescript',rt.state()['waiting'])
        (rt.session.trees['codex']/'app.ts').write_text('unconfirmed')
        test_webcheck.WebCheck.install_typescript(self)
        rt.sync()
        self.assertIn('완료 후 변경',rt.state()['waiting'])
        self.assertEqual((self.root/'app.ts').read_text(),'export const price = 0')

    def test_early_stop_releases_lock_and_receives_first_edit(self):
        rt=self.setup_pair()
        self.fire('cl','coupon')
        self.edit(rt,'cl','client.py','pending',stop=False)
        self.fire('cx',kind='PostToolUse',tool_name='Bash',tool_input={'command':'pwd'})
        with ThreadPoolExecutor() as pool:
            stopping=pool.submit(self.fire,'cl','finished','Stop',raw=True)
            time.sleep(.55)
            self.assertFalse(stopping.done())
            self.edit(rt,'cx','NOTES.md','delivery=71500',stop=False)
            response=stopping.result(timeout=3)
        self.assertEqual(response['decision'],'block')
        self.assertIn('delivery=71500',response['reason'])
        self.assertNotIn('stamp',always.read(self.records)['members']['claude'])
        self.edit(rt,'cl','client.py','delivery=71500',stop=False)
        self.assertFalse(self.fire('cl','done','Stop',raw=True,stop_hook_active=True))
        self.fire('cx','done','Stop',raw=True)
        rt.sync()
        rt.session.join(15)
        self.assertEqual((self.root/'client.py').read_text(),'delivery=71500')

    def test_no_wait_for_private_peer(self):
        rt=self.setup_pair()
        self.fire('cl','password=secret-abc')
        self.edit(rt,'cx','client.py','ok',stop=False)
        start=time.monotonic()
        self.assertFalse(self.fire('cx','done','Stop',raw=True))
        self.assertLess(time.monotonic()-start,4)
        self.assertEqual(always.read(self.records)['members']['codex']['status'],'done')

    def test_timeout_holds_late_decision_until_same_chat_reads_it(self):
        import autosave
        rt=self.setup_pair()
        self.fire('cl','coupon')
        self.edit(rt,'cl','client.py','pending',stop=False)
        self.fire('cx',kind='PostToolUse',tool_name='Bash',tool_input={'command':'pwd'})
        event=dict(hook_event_name='Stop',session_id='claude-code',cwd=str(self.root),
                   prompt_id='1',last_assistant_message='finished')
        with patch.object(always,'FIRST_EDIT_GRACE',0):
            autosave.capture('claude-code',event)
        self.edit(rt,'cx','NOTES.md','second decision')
        rt.sync()
        self.assertIn('종료 후 새 결정',rt.state()['waiting'])
        self.assertTrue(rt.state()['canRetry'])
        self.assertFalse((self.root/'client.py').exists())
        self.assertIn('second decision',self.fire('cl','check again',turn='2'))
        self.edit(rt,'cl','client.py','updated',turn='2')
        rt.sync()
        rt.session.join(15)
        self.assertEqual((self.root/'client.py').read_text(),'updated')

    def test_no_dependency_gate_for_docs_and_lockfile_hint(self):
        self.project()
        (self.root/'package-lock.json').write_text('{}')
        self.assertIn('npm ci',webcheck.dependency_notice(self.root))
        self.assertFalse(webcheck.dependency_notice(self.root,['NOTES.md']))

    def test_incomplete_dependency_install_is_not_ready(self):
        (self.root/'package.json').write_text('{"dependencies":{"react":"*","@team/ui":"*"}}')
        module=self.root/'node_modules/react'
        module.mkdir(parents=True)
        (module/'package.json').write_text('{}')
        self.assertIn('node_modules',webcheck.dependency_notice(self.root,['page.jsx']))
        ui=self.root/'node_modules/@team/ui'
        ui.mkdir(parents=True)
        (ui/'package.json').write_text('{}')
        self.assertFalse(webcheck.dependency_notice(self.root,['page.jsx']))
