"""Direct HTTPS client for Eyrie storage controllers. Never replay a write."""
import http.client
import json
import ssl
from pathlib import Path


class ApiError(RuntimeError):
    def __init__(self, method, status):
        super().__init__(f'Kubernetes {method} returned {status}')
        self.status = status


class StorageAPI:
    def __init__(self, host, port, ca, token_path):
        self.host = host
        self.port = port
        self.context = ssl.create_default_context(cafile=ca)
        self.token_path = Path(token_path)

    def __call__(self, path, body=None, *, patch=False):
        if not path.startswith(('/api/v1/', '/apis/storage.k8s.io/v1/')):
            raise ValueError('unexpected API path')
        if patch and body is None:
            raise ValueError('missing patch')
        method = 'PATCH' if patch else 'GET' if body is None else 'POST'
        headers = {'Accept': 'application/json',
                   'Authorization': 'Bearer ' + self.token_path.read_text(encoding='ascii').strip(),
                   'Content-Type': 'application/merge-patch+json' if patch else 'application/json'}
        conn = http.client.HTTPSConnection(self.host, self.port, context=self.context, timeout=10)
        try:
            conn.request(method, path, None if body is None else json.dumps(body).encode(), headers)
            response = conn.getresponse()
            if response.status not in (200, 201):
                raise ApiError(method, response.status)
            raw = response.read(32 * 1024 * 1024 + 1)
            if len(raw) > 32 * 1024 * 1024:
                raise ValueError('oversized API response')
            return json.loads(raw)
        finally:
            conn.close()
