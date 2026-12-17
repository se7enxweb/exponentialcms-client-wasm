#!/usr/bin/env python3
"""A mock of an installation's content REST API for the component tests (wasmtime and jco).

    python3 tests/mock_server.py [port]       (default 8765; base URL http://127.0.0.1:<port>/api/content/v1)

It answers the fixtures of tests/fixtures/ and checks what the component sends: the query of each request must be
the expected one, else it answers 400 with problem details. 404 is answered with problem details too.
"""
import http.server
import json
import pathlib
import sys
import urllib.parse

FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"
BASE = "/api/content/v1"
# path -> (fixture, the query the component must send, or None for any)
ROUTES = {
    "/version": ("version.json", {}),
    "/classes": ("classes.json", {}),
    "/classes/article": ("class.json", {}),
    "/content/57": ("content.json", {"lang": ["eng-GB"]}),
    "/content/remote/9b47a1c2": ("content.json", {"lang": ["ger-DE"]}),
    "/locations/59": ("content.json", {"lang": ["eng-GB"]}),
    "/locations/2/children": ("page.json", {"limit": ["2"], "sort": ["PUBLISHED"], "order": ["DESC"], "lang": ["eng-GB"]}),
    "/resolve": ("content.json", {"urlAlias": ["/news/hello"], "path": ["/news/hello"], "lang": ["eng-GB"]}),
    "/search": ("page.json", {"q": ["hello world"], "parentLocationId": ["2"], "lang": ["eng-GB"]}),
}


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def problem(self, status, code, detail):
        body = json.dumps({"type": "about:blank", "title": code.replace("_", " "), "status": status, "code": code,
                           "detail": detail, "requestId": "mock-1"}).encode()
        self.answer(status, body, "application/problem+json")

    def answer(self, status, body, media="application/json", extra=None):
        self.send_response(status)
        self.send_header("Content-Type", media)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Request-Id", "mock-1")
        for name, value in (extra or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        path = url.path[len(BASE):] if url.path.startswith(BASE) else None
        if path is None or path not in ROUTES:
            return self.problem(404, "not_found", f"nothing at {url.path}")
        if self.headers.get("Authorization") not in (None, "Bearer expk_test"):
            return self.problem(401, "unauthorized", "the key is not valid")
        fixture, expected = ROUTES[path]
        query = urllib.parse.parse_qs(url.query)
        if expected is not None and query != expected:
            return self.problem(400, "bad_request", f"query {query}, expected {expected}")
        etag = '"' + fixture + '"'
        if self.headers.get("If-None-Match") == etag:
            return self.answer(304, b"", extra={"ETag": etag})
        body = (FIXTURES / fixture).read_bytes()
        self.answer(200, body, extra={"ETag": etag, "X-Exponential-Schema": "da5fb4df49c5",
                                      "X-Exponential-Cache-Tags": "c57 l59"})

    def read_body(self):
        """The request body, with a Content-Length or chunked (as wasi-http hosts send a body of unknown length)."""
        if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
            body = b""
            while True:
                size = int(self.rfile.readline().split(b";")[0].strip() or b"0", 16)
                if size == 0:
                    while self.rfile.readline() not in (b"\r\n", b"\n", b""):
                        pass
                    return body
                body += self.rfile.read(size)
                self.rfile.readline()
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length) if length else b""

    def do_POST(self):
        url = urllib.parse.urlsplit(self.path)
        sent = self.read_body()
        if url.path != BASE + "/editorial/locations/59/move":
            return self.problem(404, "not_found", f"nothing at {url.path}")
        if self.headers.get("Content-Type") != "application/json":
            return self.problem(400, "bad_request", f"content type {self.headers.get('Content-Type')}")
        try:
            body = json.loads(sent)
        except ValueError:
            return self.problem(400, "bad_request", "the body is not JSON")
        if body != {"newParentNodeId": 2}:
            return self.problem(403, "forbidden", f"body {body}")
        self.answer(200, b'{"status":"DONE","contentId":57,"nodeId":59,"version":null}')

    def log_message(self, format, *args):
        sys.stderr.write("mock: " + format % args + "\n")


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
