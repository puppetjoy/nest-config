import http.server
import time
import urllib.request


class Health(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        try:
            with urllib.request.urlopen('http://172.22.4.5:9516/metrics',timeout=3) as response:
                content = response.read(32768)
            metrics = dict(line.split() for line in content.decode().splitlines())
            if abs(time.time()-int(metrics['falcon_observer_timestamp_seconds'])) > 12:
                raise ValueError
            state = ('critical','warning','advisory','healthy')[3-int(metrics['falcon_severity'])]
            if int(metrics['falcon_heartbeat_age_seconds']) > 17:
                state = 'heartbeat missing'
        except Exception:
            content = b'falcon_observer_up 0\n'
            state = 'observer stale or unreachable; Falcon state unknown'
        self.send_response(200 if state == 'healthy' else 503)
        self.send_header('Content-Type','text/plain')
        self.end_headers()
        self.wfile.write(('Falcon: '+state+'\n').encode()+content)


class Server(http.server.HTTPServer):
    def get_request(self):
        client,address = super().get_request()
        client.settimeout(3)
        return client,address


Server(('172.22.4.10',9516),Health).serve_forever()
