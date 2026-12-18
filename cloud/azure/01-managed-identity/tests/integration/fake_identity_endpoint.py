"""A local stand-in for the App Service managed identity endpoint (IDENTITY_ENDPOINT).

Author: Animesh Kumar Dubey

App Service, Functions and Container Apps expose a token endpoint inside the sandbox
and set IDENTITY_ENDPOINT and IDENTITY_HEADER. azure-identity calls it with
``?api-version=2019-08-01&resource=...`` and the header ``X-IDENTITY-HEADER``. This server
answers the same way with fake tokens, so the real SDK code path runs with no Azure.
"""

from __future__ import annotations

import contextlib
import http.server
import json
import threading
import time
import urllib.parse

HEADER_VALUE = "local-identity-header"


@contextlib.contextmanager
def identity_endpoint(status: int = 200):
    calls: list[dict] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).items()}
            calls.append({"query": q, "header": self.headers.get("X-IDENTITY-HEADER")})
            if self.headers.get("X-IDENTITY-HEADER") != HEADER_VALUE:
                code, body = 401, {"error": "missing or wrong X-IDENTITY-HEADER"}
            elif status != 200:
                code, body = status, {"error": "invalid_request", "error_description": "Identity not found"}
            else:
                who = q.get("client_id", "system-assigned")
                code, body = 200, {"access_token": f"fake.{who}.{q['resource']}", "token_type": "Bearer",
                                   "expires_on": str(int(time.time()) + 3600), "resource": q["resource"]}
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/msi/token", calls
    finally:
        server.shutdown()
        server.server_close()
