#!/usr/bin/env python3
"""test-token-stays.py: the night's token is for GitHub's own address, and not for a server that GitHub sends us on to."""
import http.client
import http.server
import importlib.util
import pathlib
import sys
import threading
import unittest
import urllib.request
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
SCRIPTS = ("shared/large/update-agents.py", "shared/large/update-pins.py", "shared/tools/update-pins.py")
TOKEN = "made-up"


class Server(http.server.BaseHTTPRequestHandler):
    """Both servers in one: GitHub's sends the caller on to another, which has the file."""
    seen = []

    def do_GET(self):
        host = self.headers["Host"]
        self.seen.append((host, self.headers["Authorization"]))
        self.send_response(302 if host == "api.github.com" else 200)
        self.send_header("Location", "https://files.example/file")
        self.send_header("Content-Length", "4")
        self.end_headers()
        self.wfile.write(b"file")

    def log_message(self, *args):
        pass


class TokenStays(unittest.TestCase):
    def test_where_the_token_goes(self):
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        class Here(urllib.request.HTTPSHandler):
            """Every https address is that server, without TLS."""
            def https_open(self, request):
                return self.do_open(lambda host, **more: http.client.HTTPConnection(*server.server_address, timeout=10), request)

        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), Here)
        for path in SCRIPTS:
            with self.subTest(path), mock.patch("urllib.request.urlopen", opener.open):
                spec = importlib.util.spec_from_file_location("script", ROOT / path)
                script = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(script)
                script.TOKEN = TOKEN
                Server.seen.clear()
                self.assertEqual(script.get("https://api.github.com/repos/a/b"), b"file")
                self.assertEqual(Server.seen, [("api.github.com", f"Bearer {TOKEN}"), ("files.example", None)])
                Server.seen.clear()
                script.get("https://files.example/file")
                self.assertEqual(Server.seen, [("files.example", None)], "another address never gets it")


if __name__ == "__main__":
    unittest.main()
