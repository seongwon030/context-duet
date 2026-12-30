"""Cross-platform checks without real credentials or a user's app settings."""
from pathlib import Path
import os
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.pop('CODEX_HOME', None)
os.environ.pop('CLAUDE_CONFIG_DIR', None)
tests = [
    'test_portable', 'test_portable_fs', 'test_portable_service', 'test_portable_isolation',
    'test_mcp.Desktop',
    'test_live.LiveTests.test_bidirectional',
    'test_live.LiveTests.test_mid_turn_and_no_echo',
    'test_always.AlwaysTests.test_opt_in_plain_prompts_and_revocation',
    'test_always.AlwaysTests.test_original_edit_denied_and_branch_still_guarded',
    'test_always.AlwaysTests.test_no_command_pair_and_delegated_tool_undo',
    'test_always.AlwaysTests.test_conflict_waits_for_review',
    'test_always.AlwaysTests.test_no_stale_stop_or_later_file',
    'test_peer.PeerTests.test_decision_and_api_excerpts_only_include_peer_changes',
]
if __name__ == '__main__':
    suite = unittest.defaultTestLoader.loadTestsFromNames(tests)
    if not suite.countTestCases():
        sys.exit("No portable tests discovered")
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(not result.wasSuccessful())
