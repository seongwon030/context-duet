import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
import test_relay

sys.path.insert(0,str(test_relay.SCRIPT.parent))
import always_setup as setup

class SetupTests(unittest.TestCase):
    def test_login_job_scoped(self):
        with patch.dict(os.environ,PATH='/tmp/example/node_modules/.bin:.:/usr/bin:/bin'):
            cfg=setup.definition()
        self.assertTrue(cfg['RunAtLoad'])
        self.assertNotIn('node_modules',cfg['EnvironmentVariables']['PATH'])
        self.assertNotIn('.',cfg['EnvironmentVariables']['PATH'].split(':'))
        self.assertNotIn('keys',cfg)
        self.assertTrue(cfg['ProgramArguments'][-1].endswith('always_service.py'))
        self.assertIn('-I',cfg['ProgramArguments'])

    def test_bootstrap_allows_previous_job_to_finish(self):
        with patch.object(setup,'job',side_effect=[False,False,True]) as call, patch.object(setup.time,'sleep'):
            setup.bootstrap(Path('/tmp/ContextDuet.plist'))
        self.assertEqual(call.call_count,3)
        call.assert_called_with('bootstrap',setup.DOMAIN,'/tmp/ContextDuet.plist')

    def test_bootstrap_fails_after_bounded_retries(self):
        with patch.object(setup,'job',return_value=False), patch.object(setup.time,'sleep'):
            with self.assertRaises(ValueError):
                setup.bootstrap(Path('/tmp/ContextDuet.plist'))

    def test_updated_dependency_restarts_login_service(self):
        import tempfile
        import plistlib
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d).resolve()
            base=folder/'scripts'
            base.mkdir()
            (folder/'mac').mkdir()
            (folder/'mac/Menu.swift').touch()
            (folder/'ContextDuet').touch()
            (base/'always_service.py').touch()
            path=folder/'Library/LaunchAgents'/(setup.LABEL+'.plist')
            path.parent.mkdir(parents=True)
            with patch.object(setup,'BASE',base), patch.object(setup.always,'home',return_value=folder), \
                 patch.object(Path,'home',return_value=folder), patch.object(setup,'job',return_value=True), \
                 patch.object(setup,'bootstrap',side_effect=lambda p:(folder/'menu.json').touch()) as start:
                path.write_bytes(plistlib.dumps(setup.definition()))
                path.chmod(0o600)
                setup.login()
                start.assert_not_called()
                module=base/'safety.py'
                module.touch()
                newer=path.stat().st_mtime+2
                os.utime(module,(newer,newer))
                setup.login()
                start.assert_called_once_with(path)

    @unittest.skipIf(os.name=='nt','macOS service paths')
    def test_login_job_keeps_separate_codex_bin_and_skips_project_shims(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d).resolve()
            for name in ('node_modules/.bin/codex', 'nvm/bin/codex', 'brew/bin/node'):
                exe = folder/name
                exe.parent.mkdir(parents=True)
                exe.touch(mode=0o700)
            bins = [str(folder/p) for p in ('node_modules/.bin','brew/bin','nvm/bin')]
            with patch.dict(os.environ, PATH=os.pathsep.join(bins)):
                actual = setup.definition()['EnvironmentVariables']['PATH'].split(os.pathsep)
            self.assertNotIn(bins[0],actual)
            self.assertEqual(actual[:2],bins[1:])

    @unittest.skipIf(os.name=='nt','macOS service paths')
    def test_service_excludes_project_bins_and_links_even_in_subdirectory(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d).resolve()
            repo = folder/'repo'
            (repo/'bin').mkdir(parents=True)
            (repo/'.git').touch()
            (repo/'app').mkdir()
            (repo/'bin/codex').touch(mode=0o700)
            (folder/'link').symlink_to(repo/'bin')
            (folder/'bad').mkdir()
            (folder/'bad/codex').symlink_to(repo/'bin/codex')
            (folder/'ok').mkdir()
            (folder/'ok/codex').touch(mode=0o700)
            for name in ('repo/bin','link','bad'):
                search = os.pathsep.join([str(folder/name),str(folder/'ok')])
                with self.subTest(name=name), patch.dict(os.environ, PATH=search), patch.object(Path,'cwd',return_value=repo/'app'):
                    self.assertEqual(setup.definition()['EnvironmentVariables']['PATH'].split(os.pathsep)[0],str(folder/'ok'))

    def test_start_ignores_identical_registration_and_rejects_changed_mode(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp, patch.object(Path, 'home', return_value=Path(tmp)):
            root = Path(tmp)/'project'
            cfg = dict(branch='main-id', mode='parallel', web='off', install=False, share=False)
            with patch.object(setup.always.live,'branch_id',return_value='main-id'), \
                    patch.object(setup.always, 'read', return_value=cfg), patch.object(setup.duet,'clean') as clean, \
                    patch.object(setup.always.live, 'worktree_id', return_value='work-'):
                self.assertEqual(setup.preflight(root, 'off', False, False), 'work-main-id')
                clean.assert_not_called()
                with self.assertRaises(ValueError):
                    setup.preflight(root, 'off', False, True)
