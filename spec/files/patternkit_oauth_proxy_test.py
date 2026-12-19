#!/usr/bin/env python3

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import socket
import socketserver
import sys
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen


sys.dont_write_bytecode = True
os.environ.setdefault("OAUTH_PROXY_UPSTREAM_PORT", "8765")
os.environ.setdefault("OAUTH_PROXY_PUBLIC_ORIGIN", "https://patternkit.eyrie")
os.environ.setdefault("OAUTH_PROXY_CLIENT_ID", "test-client")

REPO_ROOT = Path(__file__).resolve().parents[2]
PROXY_PATH = REPO_ROOT / "files/app/patternkit/oauth_proxy.py"
SPEC = importlib.util.spec_from_file_location("patternkit_oauth_proxy", PROXY_PATH)
assert SPEC and SPEC.loader
PROXY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PROXY)


class UpstreamCookieTest(unittest.TestCase):
    def test_strips_only_proxy_owned_cookies(self) -> None:
        raw = (
            "kasm_session=keep-me; "
            f"{PROXY.COOKIE_NAME}=proxy-secret; "
            "application_preference=also-keep; "
            f"{PROXY.STATE_COOKIE_NAME}=oauth-secret"
        )
        self.assertEqual(
            PROXY._upstream_cookie(raw),
            "kasm_session=keep-me; application_preference=also-keep",
        )

    def test_proxy_source_strips_all_caller_forwarded_headers(self) -> None:
        source = PROXY_PATH.read_text()
        self.assertIn('lowered.startswith("x-forwarded-")', source)
        self.assertIn('(\"X-Forwarded-User\", identity)', source)
        self.assertIn('(\"X-Forwarded-Host\", urlsplit(PUBLIC_ORIGIN).netloc)', source)
        self.assertIn('(\"X-Forwarded-Proto\", \"https\")', source)
        self.assertIn('\"x-patternkit-bridge-token\"', source)

    def test_exact_bridge_token_maps_to_star_and_never_uses_caller_identity(self) -> None:
        previous = (PROXY.BRIDGE_TOKEN, PROXY.SMOKE_TOKEN)
        PROXY.BRIDGE_TOKEN = "exact-bridge-token"
        PROXY.SMOKE_TOKEN = "synthetic-smoke-token"
        handler = object.__new__(PROXY.ProxyHandler)
        try:
            handler.headers = {"X-PatternKit-Bridge-Token": "wrong"}
            self.assertIsNone(handler._identity())
            handler.headers = {"X-PatternKit-Bridge-Token": "synthetic-smoke-token"}
            self.assertIsNone(handler._identity())
            handler.headers = {"X-PatternKit-Bridge-Token": "exact-bridge-token", "X-Forwarded-User": "attacker"}
            self.assertEqual(handler._identity(), "star")
        finally:
            PROXY.BRIDGE_TOKEN, PROXY.SMOKE_TOKEN = previous

    def test_proxy_caps_request_bodies(self) -> None:
        self.assertEqual(PROXY.MAX_REQUEST_BODY, 16 * 1024 * 1024)
        self.assertGreater(PROXY.MAX_PENDING_STATES, 0)


class CallbackTest(unittest.TestCase):
    def setUp(self):
        from unittest.mock import Mock, patch
        self.handler = object.__new__(PROXY.ProxyHandler)
        self.handler.headers = {}
        self.handler._redirect = Mock()
        self.handler._send = Mock()
        self.addCleanup(PROXY._pending.clear)
        self.addCleanup(PROXY._sessions.clear)
        self.exchange = self.enterContext(patch.object(PROXY, '_json_request', return_value={'access_token': 'fixture'}))
        lookup = self.enterContext(patch.object(PROXY, 'urlopen'))
        self.lookup = lookup.return_value.__enter__.return_value.read
        self.lookup.return_value = b'{"username":"fixture"}'

    def test_private_desktop_requires_owner_even_with_service_tokens(self):
        from unittest.mock import patch
        self.enterContext(patch.multiple(PROXY, UPSTREAM_PORT=6901, OWNER_ID='42',
                                         SMOKE_TOKEN='smoke', BRIDGE_TOKEN='bridge'))
        self.handler.headers = {'X-PatternKit-Smoke-Token': 'smoke', 'X-PatternKit-Bridge-Token': 'bridge'}
        self.assertIsNone(self.handler._identity())
        for payload in (b'{"username":"fixture"}', b'{"username":"fixture","id":41}'):
            self.lookup.return_value = payload
            self.finish(*self.start('/'))
            self.assertEqual(self.handler._send.call_args.args[0], 403)
            self.assertFalse(PROXY._sessions)
        self.lookup.return_value = b'{"username":"fixture","id":42}'
        self.finish(*self.start('/'))
        self.handler.headers = {'Cookie': self.handler._redirect.call_args.kwargs['cookies'][0].split(';')[0]}
        self.assertEqual(self.handler._identity(), 'fixture')

    def start(self, path):
        from urllib.parse import parse_qs, urlsplit
        self.handler.path = path
        self.handler._login()
        args, kwargs = self.handler._redirect.call_args
        cookie = kwargs['cookies'][0]
        for flag in ('Secure', 'HttpOnly', 'SameSite=Lax', 'Path=/'):
            self.assertIn(flag, cookie)
        return parse_qs(urlsplit(args[0]).query)['state'][0], cookie.split(';')[0]

    def finish(self, state, cookies):
        self.handler.path = '/_oauth/callback?code=fixture&state=' + state
        self.handler.headers = {'Cookie': cookies}
        self.handler._redirect.reset_mock()
        self.handler._send.reset_mock()
        self.handler._callback()

    def test_background_requests_do_not_start_logins(self):
        for path, dest in (('/favicon.ico', 'document'), ('/asset', 'image'), ('/api', 'empty')):
            self.handler.path = path
            self.handler.headers = {'Sec-Fetch-Dest': dest}
            self.handler._dispatch()
            self.assertEqual(self.handler._send.call_args.args[0], 401)
        self.handler._redirect.assert_not_called()
        self.assertFalse(PROXY._pending)

    def test_overlapping_logins_keep_independent_browser_bindings(self):
        first, a = self.start('/')
        second, b = self.start('/studio/')
        jar = dict(pair.split('=', 1) for pair in (a, b))
        cookies = '; '.join(f'{k}={v}' for k, v in jar.items())
        self.finish(first, cookies)
        self.handler._redirect.assert_called_once()
        self.assertEqual(self.handler._redirect.call_args.args[0], '/')
        self.assertEqual(PROXY._upstream_cookie(cookies), '')
        clear = self.handler._redirect.call_args.kwargs['cookies'][1]
        self.assertEqual(clear.split('=')[0], a.split('=')[0])
        self.assertIn('Max-Age=0', clear)
        self.finish(second, b)
        self.assertEqual(self.handler._redirect.call_args.args[0], '/studio/')
        self.finish(first, a)
        self.assertEqual(self.handler._send.call_args.args[0], 400)
        self.assertEqual(self.exchange.call_count, 2)

    def test_wrong_browser_does_not_consume_login_and_expiry_still_applies(self):
        state, cookie = self.start('/')
        for bad in ('', cookie + 'wrong'):
            self.finish(state, bad)
            self.assertEqual(self.handler._send.call_args.args[0], 400)
            self.assertIn(state, PROXY._pending)
        PROXY._pending[state]['expires_at'] = 0
        self.finish(state, cookie)
        self.assertEqual(self.handler._send.call_args.args[0], 400)
        self.exchange.assert_not_called()


class ProxyBehaviorTest(unittest.TestCase):
    def setUp(self) -> None:
        self.previous = (PROXY.UPSTREAM_HOST, PROXY.UPSTREAM_PORT, PROXY.UPSTREAM_TLS, PROXY.SMOKE_TOKEN)
        PROXY.__dict__.update({
            "UPSTREAM_HOST": "127.0.0.1",
            "UPSTREAM_TLS": False,
            "SMOKE_TOKEN": "test-smoke-token",
        })

    def tearDown(self) -> None:
        host, port, tls, token = self.previous
        PROXY.__dict__.update({"UPSTREAM_HOST": host, "UPSTREAM_PORT": port, "UPSTREAM_TLS": tls, "SMOKE_TOKEN": token})

    @staticmethod
    def proxy_server():
        server = PROXY.ThreadingHTTPServer(("127.0.0.1", 0), PROXY.ProxyHandler)
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        return server, thread

    def test_unavailable_upstream_returns_bad_gateway(self) -> None:
        unavailable = socket.socket()
        unavailable.bind(("127.0.0.1", 0))
        PROXY.__dict__["UPSTREAM_PORT"] = unavailable.getsockname()[1]
        unavailable.close()
        server, thread = self.proxy_server()
        try:
            request = Request(
                f"http://127.0.0.1:{server.server_port}/api/health",
                headers={"X-PatternKit-Smoke-Token": "test-smoke-token"},
            )
            with self.assertRaises(HTTPError) as raised:
                urlopen(request, timeout=5)
            self.assertEqual(raised.exception.code, 502)
            self.assertEqual(raised.exception.read(), b"Upstream application unavailable\n")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(5)

    def test_websocket_upgrade_relays_data_in_both_directions(self) -> None:
        class WebSocketEcho(socketserver.BaseRequestHandler):
            def handle(self) -> None:
                request = b""
                while b"\r\n\r\n" not in request:
                    request += self.request.recv(65536)
                self.request.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n\r\n")
                self.request.sendall(b"echo:" + self.request.recv(4))

        upstream = socketserver.ThreadingTCPServer(("127.0.0.1", 0), WebSocketEcho)
        upstream.daemon_threads = True
        upstream_thread = threading.Thread(target=upstream.serve_forever, daemon=True)
        upstream_thread.start()
        PROXY.__dict__["UPSTREAM_PORT"] = upstream.server_address[1]
        server, thread = self.proxy_server()
        client = socket.create_connection(("127.0.0.1", server.server_port), timeout=5)
        try:
            client.sendall(
                b"GET /socket HTTP/1.1\r\n"
                b"Host: patternkit.eyrie\r\n"
                b"Connection: Upgrade\r\n"
                b"Upgrade: websocket\r\n"
                b"X-PatternKit-Smoke-Token: test-smoke-token\r\n\r\n"
            )
            response = b""
            while b"\r\n\r\n" not in response:
                response += client.recv(65536)
            self.assertTrue(response.startswith(b"HTTP/1.1 101 Switching Protocols\r\n"), response)
            client.sendall(b"ping")
            self.assertEqual(client.recv(9), b"echo:ping")
        finally:
            client.close()
            server.shutdown()
            server.server_close()
            thread.join(5)
            upstream.shutdown()
            upstream.server_close()
            upstream_thread.join(5)


if __name__ == "__main__":
    unittest.main()