"""Exercise the route after TLS termination with no network or vault data."""

from io import BytesIO
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "files/app/patternkit"))
from vault_route import DESTINATION, VaultRoute


class RouteTest(unittest.TestCase):
    authority = f"{DESTINATION[0]}:443"
    header = "Proxy-Authorization: Bearer " + "a" * 64 + "\r\n"

    def allowed(self, target, headers, key=b"a" * 64, method="CONNECT"):
        handler = object.__new__(VaultRoute)
        handler.rfile = BytesIO(f"{headers}\r\n".encode())
        handler.wfile = BytesIO()
        handler.raw_requestline = f"{method} {target} HTTP/1.1\r\n".encode()
        with patch.object(Path, "read_bytes", return_value=key):
            return handler.parse_request()

    def test_exact_connect_only(self):
        self.assertTrue(self.allowed(self.authority, self.header))
        self.assertFalse(self.allowed(self.authority, self.header, method="GET"))
        for target in (DESTINATION[0], self.authority + "/", "gitlab.joyfullee.me:443"):
            self.assertFalse(self.allowed(target, self.header))

    def test_require_one_valid_capability(self):
        for headers in ("", self.header * 2, self.header.replace("aaa", "bbb"),
                        "Origin: moz-extension://fixture\r\n"):
            self.assertFalse(self.allowed(self.authority, headers))
        self.assertFalse(self.allowed(self.authority, "Proxy-Authorization: Bearer \r\n", key=b""))


if __name__ == "__main__":
    unittest.main()
