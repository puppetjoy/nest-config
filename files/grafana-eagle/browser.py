"""GitLab PKCE gate for just the two wall resources. Single replica, volatile sessions."""
import base64
import hashlib
import http.client
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import threading
import time
from urllib.parse import parse_qs, urlencode, urlsplit

CLIENT = '1fe7cb92751d61fefd4243949edad929fe139f39961be782a04b3fe7fc8aaa95'
GITLAB = 'gitlab.joyfullee.me'
CALLBACK = 'https://dash.eyrie/callback'
JOY_ID = 2
SESSION = '__Host-wall'
FLOW = '__Host-login'
sessions = {}
lock = threading.Lock()


def gitlab(path, body=None, headers=None):
    conn = http.client.HTTPSConnection(GITLAB, timeout=8)
    try:
        conn.request('GET' if body is None else 'POST', path, body, headers or {})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError('GitLab rejected login')
        return json.load(response)
    finally:
        conn.close()


def identity(code, verifier):
    form = urlencode(dict(client_id=CLIENT, redirect_uri=CALLBACK, code=code,
                          grant_type='authorization_code', code_verifier=verifier))
    token = gitlab('/oauth/token', form, {'Content-Type': 'application/x-www-form-urlencoded'})
    return gitlab('/api/v4/user', headers={'Authorization': 'Bearer ' + token['access_token']})['id']


def cookie(name, value, age):
    return f'{name}={value}; Max-Age={age}; Path=/; Secure; HttpOnly; SameSite=Lax'


class Wall(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Never log callback codes.

    def reply(self, status, body=b'', mime='text/plain', location=None, cookies=()):
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'private, no-store')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'none'; script-src 'unsafe-inline'; "
                         "style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        if location:
            self.send_header('Location', location)
        for item in cookies:
            self.send_header('Set-Cookie', item)
        self.end_headers()
        self.wfile.write(body)

    def login(self):
        state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
        query = urlencode(dict(client_id=CLIENT, redirect_uri=CALLBACK, scope='read_user',
                               response_type='code', state=state, code_challenge=challenge,
                               code_challenge_method='S256'))
        self.reply(302, location=f'https://{GITLAB}/oauth/authorize?{query}',
                   cookies=[cookie(FLOW, state + '.' + verifier, 600)])

    def callback(self, jar):
        try:
            params = parse_qs(urlsplit(self.path).query)
            state, verifier = jar[FLOW].value.split('.')
            if not state or params.get('state') != [state] or identity(params['code'][0], verifier) != JOY_ID:
                return self.reply(403, b'Access denied.')
        except (ValueError, KeyError, TypeError):
            return self.reply(403, b'Login failed. Return to the dashboard to sign in again.')
        key = secrets.token_urlsafe(32)
        with lock:
            now = time.monotonic()
            for old in list(sessions):
                if sessions[old] <= now:
                    del sessions[old]
            sessions[key] = now + 28800
        self.reply(303, location='/', cookies=[cookie(FLOW, '', 0), cookie(SESSION, key, 28800)])

    def do_GET(self):
        try:
            jar = SimpleCookie(self.headers.get('Cookie', ''))
            if self.path.startswith('/callback?'):
                return self.callback(jar)
            if self.path not in ('/', '/wall.json'):
                return self.reply(404)
            with lock:
                signed_in = SESSION in jar and sessions.get(jar[SESSION].value, 0) > time.monotonic()
            if not signed_in:
                return self.login() if self.path == '/' else self.reply(401)
            if self.path == '/':
                return self.reply(200, Path('/desk/wall.html').read_bytes(), 'text/html; charset=utf-8')
            conn = http.client.HTTPConnection('127.0.0.1', 9091, timeout=12)
            try:
                conn.request('GET', '/wall.json')
                response = conn.getresponse()
                if response.status != 200:
                    return self.reply(502)
                self.reply(200, response.read(), 'application/json')
            finally:
                conn.close()
        except CookieError:
            self.reply(400)
        except (OSError, http.client.HTTPException):
            self.reply(502, b'Service unavailable. Please retry.')


if __name__ == '__main__':
    ThreadingHTTPServer(('', 4180), Wall).serve_forever()
