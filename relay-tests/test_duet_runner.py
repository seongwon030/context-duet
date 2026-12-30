"""Run the real launcher against two temporary, offline CLI substitutes."""
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'relay/scripts'))
import duet_runner


CLI = r'''
import json, os, sys, time
from pathlib import Path

args = sys.argv[1:]
prompt = sys.stdin.read()
role = Path(sys.argv[0]).name
here = Path.cwd()
root = here.parent
mode = os.getenv('CASE')
assert 'private-goal' not in str(args)
assert not any('dangerous' in x for x in args)
if role == 'codex':
    assert args[0] == 'exec' and '--ephemeral' in args
    if args[args.index('--sandbox') + 1] == 'read-only':
        (root/'planned').write_text(prompt)
        print(os.getenv('PLAN', '{"codex":"write main","claude":"write docs"}'))
        sys.exit()
    assert 'workspace-write' in args
else:
    assert {'-p','--restricted','--strict-mcp-config','--no-session-persistence'} <= set(args)
    assert set(args[args.index('--tools') + 1].split(',')) == {'Read','Edit','Write'}
    assert args[args.index('--permission-mode') + 1] == 'acceptEdits'
assert here.name == role
(here/'started').write_text(prompt)
other = 'codex' if role == 'claude' else 'claude'
for _ in range(200):
    if (root/other/'started').exists():
        break
    time.sleep(.01)
else:
    sys.exit(7)  # running serially
if mode == 'hang' or (mode == 'fail' and role == 'claude'):
    time.sleep(10)
    (here/'late-write').touch()
if role == 'codex':
    print('token=HIDDEN' if mode == 'incomplete' else 'DUET_DONE')
    if mode == 'fail':
        print('token=HIDDEN', file=sys.stderr)
        sys.exit(4)
else:
    print(json.dumps(dict(type='result', subtype='success', result='DUET_DONE',
                          is_error=mode=='error', permission_denials=['HIDDEN'] if mode=='denied' else [])))
'''


class Runner(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        binaries = self.root / 'bin'
        binaries.mkdir()
        self.trees = {}
        for name in ('codex', 'claude'):
            self.trees[name] = self.root / name
            self.trees[name].mkdir()
            exe = binaries / name
            exe.write_text('#!/usr/bin/env python3\n' + CLI)
            exe.chmod(0o700)
        env = patch.dict(os.environ, PATH=str(binaries) + os.pathsep + os.environ['PATH'])
        env.start()
        self.addCleanup(env.stop)
        self.events = []
        self.stop = threading.Event()

    def launch(self, tasks=None):
        duet_runner.run(self.trees, 'private-goal $(touch BAD)', tasks or {},
                        lambda *event: self.events.append(event), self.stop)

    def test_plans_then_runs_in_parallel_in_separate_trees(self):
        self.launch()
        self.assertIn('private-goal', (self.root/'planned').read_text())
        for name, task in [('codex', 'write main'), ('claude', 'write docs')]:
            tree = self.trees[name]
            self.assertIn(task, (tree/'started').read_text())
            self.assertFalse((tree/'BAD').exists())
            self.assertEqual([kind for who, kind, _ in self.events if who == name
                              and kind != 'activity'], ['task', 'working', 'done'])
        self.assertNotIn('private-goal', str(self.events))
        self.assertNotIn('DUET_DONE', str(self.events))

    def test_overrides_skip_planner_and_hide_sensitive_details(self):
        self.launch({'codex':'add index\nimplementation details', 'claude':'write test token=HIDDEN'})
        self.assertFalse((self.root/'planned').exists())
        self.assertIn('implementation details', (self.trees['codex']/'started').read_text())
        self.assertIn(('codex', 'task', 'add index'), self.events)
        self.assertNotIn('implementation details', str(self.events))
        self.assertNotIn('HIDDEN', str(self.events))

    def test_invalid_plans_never_start_workers(self):
        for value in ('bad HIDDEN', '[]', '{"codex":"x"}', '{"codex":"x","claude":" "}',
                      '{"codex":"x","claude":"print token=HIDDEN"}',
                      '{"codex":"a","claude":"a"}', '{"codex":"a","claude":true}'):
            with self.subTest(value=value), patch.dict(os.environ, PLAN=value):
                with self.assertRaises(ValueError) as caught:
                    self.launch()
                self.assertNotIn('HIDDEN', str(caught.exception) + str(self.events))
        self.assertFalse(any(self.root.glob('*/started')))

    def test_partial_override_does_not_silently_replan(self):
        with self.assertRaises(ValueError):
            self.launch({'codex':'only one'})
        self.assertFalse((self.root/'planned').exists())

    def test_nonzero_exit_unconfirmed_work_and_permission_errors_fail_closed(self):
        for mode in ('fail', 'incomplete', 'denied', 'error'):
            with self.subTest(mode=mode), patch.dict(os.environ, CASE=mode):
                self.events.clear()
                with self.assertRaises(ValueError) as caught:
                    self.launch()
                self.assertTrue(any(kind == 'error' for _, kind, _ in self.events))
                self.assertNotIn('HIDDEN', str(caught.exception) + str(self.events))

    def test_cancel_and_timeout_terminate_workers(self):
        with patch.dict(os.environ, CASE='hang'), patch.object(duet_runner, 'WORK_SECONDS', 0.5):
            with self.assertRaisesRegex(ValueError, '시간'):
                self.launch()
        with patch.dict(os.environ, CASE='hang'):
            timer = threading.Timer(.4, self.stop.set)
            timer.start()
            self.addCleanup(timer.cancel)
            with self.assertRaisesRegex(ValueError, '취소'):
                self.launch()
        self.assertFalse(any(self.root.glob('*/late-write')))
