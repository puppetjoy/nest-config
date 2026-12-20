"""Loopback Prometheus facade: replay only expressions from the mounted dashboards."""
import http.client
import http.server
import json
import math
from pathlib import Path
import urllib.parse as url


def allowed():
    return {target['expr']
            for dashboard in ('nest-overview', 'nest-backup')
            for panel in json.loads(Path(f'/dashboards/{dashboard}.json').read_text())['panels']
            for target in panel.get('targets', []) if 'expr' in target}


def instant(expr):
    upstream = http.client.HTTPConnection('kube-prometheus-stack-prometheus', 9090, timeout=4)
    try:
        upstream.request('POST', '/api/v1/query', url.urlencode({'query': expr}),
                         {'Content-Type': 'application/x-www-form-urlencoded'})
        return json.loads(upstream.getresponse().read())['data']['result']
    finally:
        upstream.close()


def wall():
    try:
        data = json.loads(Path('/wall/wall.json').read_text())
    except (OSError, ValueError):
        data = {}
    dashboard = json.loads(Path('/dashboards/nest-overview.json').read_text())
    rows = next(panel['targets'][0]['expr'] for panel in dashboard['panels'] if panel['id'] == 1)
    for key, expr in [('backups', rows), ('trend', 'avg(instance:node_load1_per_cpu:ratio)[2h:2m]')]:
        try:
            data[key] = instant(expr)
        except (OSError, http.client.HTTPException, ValueError, KeyError):
            data[key] = []
    return json.dumps(data).encode()


class Queries(http.server.BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_POST(self):
        path, _, query = self.path.partition('?')
        if path not in ('/api/v1/query', '/api/v1/query_range'):
            return self.send_error(403)
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 <= size <= 65536 or 'Transfer-Encoding' in self.headers:
                return self.send_error(400)
            raw = self.rfile.read(size).decode() if size else query
            fields = url.parse_qs(raw, max_num_fields=10, strict_parsing=True)
            expr, = fields['query']
            if expr not in allowed():
                return self.send_error(403)
            args = {}
            for key in (['time'] if path.endswith('/query') else ['start', 'end', 'step']):
                value, = fields[key]
                args[key] = float(value)
                if not math.isfinite(args[key]):
                    raise ValueError
            if 'step' in args and (args['step'] < 15 or not 0 <= args['end'] - args['start'] <= 31 * 86400):
                raise ValueError
        except (KeyError, ValueError):
            return self.send_error(400)
        upstream = http.client.HTTPConnection('kube-prometheus-stack-prometheus', 9090, timeout=20)
        try:
            upstream.request('POST', path, url.urlencode(dict(args, query=expr)),
                             {'Content-Type': 'application/x-www-form-urlencoded'})
            response = upstream.getresponse()
            body = response.read()
        except (OSError, http.client.HTTPException):
            return self.send_error(502)
        finally:
            upstream.close()
        self.send_response(response.status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path != '/wall.json':
            return self.do_POST()
        body = wall()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == '__main__':
    http.server.ThreadingHTTPServer(('127.0.0.1', 9091), Queries).serve_forever()
