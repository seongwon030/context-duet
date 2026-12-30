import http.client
import json
from pathlib import Path
import socket
import sys
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'relay/scripts'))
import duet_preview as web
import duet_server


class PreviewTests(unittest.TestCase):
    def test_only_three_distinct_local_ports(self):
        for value in ['123,234,345', '9999,9999,8080', '9999,8080',
                      '8080,8081,65536', 'https://test,8080,8081','8080,8081,8082/']:
            with self.subTest(value=value), self.assertRaises(ValueError):
                web.origins(value)
        self.assertEqual(web.origins('3000,3001,3002'),
                         dict(root='http://127.0.0.1:3000', codex='http://127.0.0.1:3001',
                              claude='http://127.0.0.1:3002'))

    def test_disconnected_endpoint_is_rejected(self):
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            with self.assertRaises(ValueError):
                web.attach(f'{sock.getsockname()[1]},5001,5002')

    def test_attachment_disconnect_invalidates_lease(self):
        with patch.object(web, 'reachable', return_value=True) as probe:
            group = web.attach('5551,5552,5553')
            self.assertTrue(group.active())
            probe.return_value = False
            with patch.object(web.time,'monotonic',return_value=10**12):
                self.assertFalse(group.active())
                probe.return_value = True
                self.assertFalse(group.active())

    def test_reopened_session_checks_checkout_before_install(self):
        from unittest.mock import Mock
        session = SimpleNamespace(root=Path('/test'), trees={'codex':Path('/cx'),'claude':Path('/cl')},
                                  check_trees=Mock(side_effect=ValueError('replaced')))
        with patch.object(web,'prepare',side_effect=AssertionError('must validate first')):
            with self.assertRaisesRegex(ValueError, 'replaced'):
                with web.launch(session,'vite',True):
                    self.fail()

    def test_random_ports_avoid_reserved_and_running_sockets(self):
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            ports = web.free_ports()
            self.assertNotIn(sock.getsockname()[1],ports)
            self.assertEqual(len(set(ports)),3)

    def test_shutdown_only_signals_live_children(self):
        from unittest.mock import Mock
        import signal
        exited, graceful, stuck = Mock(pid=101), Mock(pid=102), Mock(pid=103)
        exited.poll.return_value = 0
        graceful.poll.side_effect = [None, 0]
        stuck.poll.return_value = None
        with patch.object(web.os,'killpg') as kill:
            web.stop([exited,graceful,stuck])
        self.assertEqual([c.args for c in kill.call_args_list],
                         [(102,signal.SIGTERM),(103,signal.SIGTERM),(103,signal.SIGKILL)])

    def test_existing_modules_never_reinstalled(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp, patch.object(web.subprocess, 'run') as run:
            tree = Path(tmp)
            (tree/'node_modules').mkdir()
            (tree/'package-lock.json').write_text('{}')
            with self.assertRaises(ValueError):
                web.prepare(tree, True, 'vite')
            run.assert_not_called()

    def test_argv_bound_to_each_checkout(self):
        for kind in ['vite','next']:
            cmd = web.command(Path('/work'),kind,5050)
            self.assertEqual(cmd[0],'/work/node_modules/.bin/'+kind)
            self.assertIn('127.0.0.1',cmd)
            self.assertIn('5050',cmd)
            self.assertIn('--strictPort' if kind=='vite' else '--webpack',cmd)

    def test_stopped_child_is_not_replaced_with_unrelated_listener(self):
        child = SimpleNamespace(poll=lambda:1)
        preview = web.Previews(web.origins('3000,3001,3002'),[child])
        self.assertFalse(preview.active())

    def test_preview_requires_opt_in_and_keeps_state_private(self):
        session = SimpleNamespace(state=lambda:dict(name='test'))
        enabled = web.Previews(web.origins('4100,4101,4102'))
        for config in (None,enabled):
            with duet_server.Server(session,0,config) as server:
                thread=threading.Thread(target=server.serve_forever,daemon=True)
                thread.start()
                def request(path,auth=False):
                    c=http.client.HTTPConnection(server.host)
                    c.request('GET',path,headers={'Authorization':'Bearer '+server.token} if auth else {})
                    response=c.getresponse()
                    body=response.read()
                    c.close()
                    return response,body
                try:
                    self.assertEqual(request('/state')[0].status,403)
                    state=json.loads(request('/state',True)[1])
                    self.assertEqual(state.get('previews'),enabled.urls if config else None)
                    r,body=request('/preview')
                    self.assertNotIn(server.token.encode(),body)
                    self.assertEqual(r.status,200 if config else 403)
                    csp=r.getheader('Content-Security-Policy')
                    self.assertNotIn('frame-src *',csp)
                    self.assertEqual('http://127.0.0.1:4101' in csp,bool(config))
                    self.assertNotIn('frame-src',request('/')[0].getheader('Content-Security-Policy'))
                    self.assertEqual(request('/preview/../../install.py')[0].status,403)
                finally:
                    server.shutdown()
                    thread.join()

    def test_package_exports_and_installer(self):
        root=Path(__file__).resolve().parents[1]
        package=json.loads((root/'package.json').read_text())
        self.assertEqual(package['version'],json.loads((root/'server.json').read_text())['version'])
        for name in ('vite','next'):
            self.assertTrue((root/package['exports']['./'+name]).is_file())
        for name in ('preview.html','preview.css','preview.js'):
            self.assertTrue((root/'relay/web'/name).is_file())
            self.assertIn('web/'+name,(root/'install.py').read_text())
