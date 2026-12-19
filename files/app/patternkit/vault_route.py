"""TLS CONNECT for Workbench Bitwarden only. Never terminate the inner TLS."""

import hmac
from http.server import ThreadingHTTPServer
from pathlib import Path
import re
import ssl

from egress_proxy import Handler


DESTINATION = ("vault.thesatelliteoflove.net", 443)


class Server(ThreadingHTTPServer):
    def process_request_thread(self, request, client_address):
        # Handshake off the accept loop. Reload projected certificate on renewal.
        request.settimeout(10)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain("/run/route-tls/tls.crt", "/run/route-tls/tls.key")
        try:
            with context.wrap_socket(request, server_side=True) as stream:
                self.finish_request(stream, client_address)
        except OSError:
            pass


class VaultRoute(Handler):
    rbufsize = 0

    def log_message(self, *args):
        pass

    def handle(self):
        self.handle_one_request()

    def parse_request(self):
        if not super().parse_request():
            return False
        if self.command != "CONNECT" or self.path != f"{DESTINATION[0]}:443":
            self._send(403, b"")
            return False
        key = Path("/run/vault-route/key").read_bytes()
        auth = self.headers.get_all("Proxy-Authorization", [])
        if (not re.fullmatch(rb"[a-f0-9]{64}", key) or len(auth) != 1 or
                not hmac.compare_digest(auth[0].encode("latin1"), b"Bearer " + key)):
            self._send(403, b"")
            return False
        return True

    def do_CONNECT(self):
        upstream = self._connect(DESTINATION)
        if upstream is not None:
            self.send_response(200, "Connection Established")
            self.end_headers()
            self._tunnel(upstream)


if __name__ == "__main__":
    Server(("0.0.0.0", 3129), VaultRoute).serve_forever()
