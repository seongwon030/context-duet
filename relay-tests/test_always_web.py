import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'relay/scripts'))
import always_web
import duet_preview


# A real listener, with only the dev-server HTTP headers and CLI flags we use.
SERVER = """#!/usr/bin/env node
const args = process.argv.slice(2);
const next = args.includes('dev');
const port = Number(args[args.indexOf('--port') + 1]);
const host = args[args.indexOf(next ? '--hostname' : '--host') + 1];
const server = require('http').createServer((req, res) => {
  if (next && req.url === '/_next/static/development/_devPagesManifest.json') {
    res.setHeader('Content-Type', 'application/json; charset=utf-8');
    return res.end('{"pages":["/"]}');
  }
  if (!next && req.url === '/@vite/client' && !args.includes('--unrelated'))
    res.setHeader('Content-Type', 'text/javascript; charset=utf-8');
  res.end();
});
server.listen(port, host, () => console.log(server.address().port));
"""


class WebFixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.session = SimpleNamespace(root=self.root, trees={}, check_trees=lambda: None)

    def prepare(self, tree, kind='vite'):
        binary = tree/'node_modules'/'.bin'/kind
        binary.parent.mkdir(parents=True)
        binary.write_text(SERVER)
        binary.chmod(0o755)
        (tree/'package.json').write_text(json.dumps({'devDependencies': {kind: '*'}}))


class AlwaysWebTests(WebFixture):
    def test_no_implicit_install_or_start(self):
        (self.root/'package.json').write_text('{"dependencies":{"vite":"*"}}')
        for mode in ('off', 'detect'):
            with always_web.open_views(self.session, mode, True) as views:
                self.assertIsNone(views)
        self.assertFalse((self.root/'node_modules').exists())
        with self.assertRaisesRegex(ValueError, 'package-lock'):
            with always_web.open_views(self.session, 'auto', True):
                self.fail()

    def test_unknown_projects_and_untrusted_trees(self):
        with always_web.open_views(self.session, 'auto') as views:
            self.assertIsNone(views)
        self.prepare(self.root)
        def replaced():
            raise ValueError('replaced')
        self.session.check_trees = replaced
        with self.assertRaisesRegex(ValueError, 'replaced'):
            with always_web.open_views(self.session, 'vite'):
                self.fail()

    def test_cancel_stops_pending_install_and_server_startup(self):
        self.prepare(self.root)
        (self.root/'package-lock.json').write_text('{}')
        for installing in (False, True):
            with self.subTest(installing=installing):
                script = self.root/'node_modules'/'.bin'/'vite'
                if installing:
                    shutil.rmtree(self.root/'node_modules')
                    script = self.root/'npm'
                script.write_text('#!/bin/sh\necho $$ > started\nexec sleep 5\n')
                script.chmod(0o755)
                started = self.root/'started'
                cancel = threading.Event()
                def request_stop():
                    for _ in range(100):
                        if started.exists():
                            break
                        time.sleep(.01)
                    cancel.set()
                worker = threading.Thread(target=request_stop)
                worker.start()
                begin = time.monotonic()
                with patch.dict(os.environ, PATH=str(self.root)+':/usr/bin:/bin'):
                    with self.assertRaises(ValueError):
                        with always_web.open_views(self.session, 'auto', installing, cancel=cancel):
                            self.fail()
                worker.join()
                self.assertLess(time.monotonic() - begin, 2)
                with self.assertRaises(ProcessLookupError):
                    os.kill(int(started.read_text()), 0)
                started.unlink()


@unittest.skipUnless(shutil.which('node') and shutil.which('lsof'), 'requires node and lsof')
class ListenerTests(WebFixture):
    def start(self, tree, kind='vite', *extra, port=0):
        child = subprocess.Popen([*duet_preview.command(tree, kind, port), *extra],
                                 stdout=subprocess.PIPE, cwd=tree, text=True)
        self.addCleanup(child.stdout.close)
        self.addCleanup(child.wait, timeout=5)
        self.addCleanup(child.terminate)
        return child, 'http://127.0.0.1:' + str(int(child.stdout.readline()))

    def test_detect_checks_cwd_and_http_and_never_stops_existing_processes(self):
        self.prepare(self.root)
        other = self.root/'other'
        self.prepare(other)
        self.start(other)
        self.start(self.root, 'vite', '--unrelated')
        with always_web.open_views(self.session) as views:
            self.assertIsNone(views)
        child, url = self.start(self.root)
        with always_web.open_views(self.session) as views:
            self.assertEqual(views.urls, {'root': url})
            self.assertTrue(views.active())
        self.assertIsNone(child.poll())

    def test_next_replacement_on_same_port_invalidates_view(self):
        self.prepare(self.root, 'next')
        child, url = self.start(self.root, 'next')
        with always_web.open_views(self.session) as views:
            self.assertEqual(views.urls, {'root': url})
            child.terminate()
            child.wait(timeout=5)
            self.start(self.root, 'next', port=int(url.rsplit(':', 1)[1]))
            views.next_probe = 0
            self.assertFalse(views.active())

    def test_shared_mode_starts_and_stops_only_one_view(self):
        self.prepare(self.root, 'next')
        with always_web.open_views(self.session, 'next') as views:
            self.assertEqual(set(views.urls), {'root'})
            self.assertTrue(duet_preview.reachable(views.urls['root']))
        self.assertFalse(views.active())

    def test_existing_server_replaced_while_other_views_are_prepared(self):
        self.prepare(self.root)
        child, url = self.start(self.root)
        for side in ('codex', 'claude'):
            self.session.trees[side] = tree = self.root/side
            self.prepare(tree)
        with always_web.open_views(self.session) as views:
            self.assertEqual(views.urls, {'root': url})
        def replace_after_discovery():
            if child.poll() is None and (self.root/'checked').exists():
                child.terminate()
                child.wait(timeout=5)
                self.start(self.root, 'vite', '--unrelated', port=int(url.rsplit(':', 1)[1]))
            (self.root/'checked').touch()
        self.session.check_trees = replace_after_discovery
        with always_web.open_views(self.session, 'auto') as views:
            self.assertFalse(views.active())

    def test_parallel_reuses_root_and_stops_only_missing_views(self):
        self.prepare(self.root)
        child, url = self.start(self.root)
        for side in ('codex', 'claude'):
            self.session.trees[side] = tree = self.root/side
            self.prepare(tree)
        with always_web.open_views(self.session) as views:
            self.assertEqual(views.urls, {'root': url})
        with always_web.open_views(self.session, 'auto') as views:
            self.assertEqual(views.urls['root'], url)
            self.assertEqual(set(views.urls), {'root', 'codex', 'claude'})
            self.assertEqual(len(set(views.urls.values())), 3)
            self.assertTrue(all(map(duet_preview.reachable, views.urls.values())))
            with always_web.open_views(self.session) as attached:
                self.assertEqual(attached.urls, views.urls)
        self.assertIsNone(child.poll())
        self.assertFalse(duet_preview.reachable(views.urls['codex']))
        self.assertFalse(duet_preview.reachable(views.urls['claude']))
