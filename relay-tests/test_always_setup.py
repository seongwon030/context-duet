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
