"""Synthetic download fixture. Run on a test address, never serve local files."""
import argparse
import gzip
import hashlib
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


BODY = gzip.compress(json.dumps({"fixture": "native", "rows": [1, 2, 3]}).encode(), mtime=0)
PAGE = b"""<!doctype html><title>Download test</title>
<button id="export"><span>Download</span></button>
<a id="direct" href="/fixture" download="fixture.json.gz">Direct</a>
<button id="attachment" onclick="location.href='/fixture'">Attachment</button>
<p id="count">0</p>
<script>
document.querySelector('#export').onclick=async()=>{
 document.querySelector('#count').textContent++;
 const blob=await (await fetch('/fixture')).blob();
 setTimeout(()=>{const a=document.createElement('a');a.href=URL.createObjectURL(blob);
 a.download='fixture.json.gz'; a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)},400);
};
</script>"""


class Fixture(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path not in ('/', '/fixture'):
            self.send_error(404)
            return
        body = PAGE if self.path == '/' else BODY
        self.send_response(200)
        self.send_header('Content-Type', 'text/html' if body is PAGE else 'application/gzip')
        if body is BODY:
            self.send_header('Content-Disposition', 'attachment; filename="fixture.json.gz"')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--bind', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=0)
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.bind, args.port), Fixture)
    print(server.server_address, len(BODY), hashlib.sha256(BODY).hexdigest(), flush=True)
    server.serve_forever()
