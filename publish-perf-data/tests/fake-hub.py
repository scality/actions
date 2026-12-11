#!/usr/bin/env python3
"""Stand-in for perf-data-hub, enough to exercise the publish-perf-data action.

Usage: fake-hub.py PORT RECORD_DIR

The posted envelope's scenario picks the answer:
  - "rejected": 422, as for an envelope that fails validation;
  - "no_trend": published as run 43, whose trend chart answers 422;
  - anything else: published as run 42, whose trend chart is a PNG.

Each request is recorded in RECORD_DIR for the workflow to check:
<scenario>.json (body), <scenario>.auth (Authorization header) and
trend-<id>.query (query string of the chart request).
"""

import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

RECORD_DIR = Path(sys.argv[2])
PNG = b"\x89PNG\r\n\x1a\nfake chart"


class Hub(BaseHTTPRequestHandler):
    def _reply(self, status, body, content_type="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        if self.path != "/api/v1/runs":
            return self._reply(404, {"detail": "Not Found"})
        auth = self.headers.get("Authorization", "")
        if not auth.startswith("Bearer ") or len(auth) <= len("Bearer "):
            return self._reply(401, {"detail": "authentication required"})
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        scenario = json.loads(body)["run"]["scenario"]
        (RECORD_DIR / f"{scenario}.json").write_bytes(body)
        (RECORD_DIR / f"{scenario}.auth").write_text(auth)
        if scenario == "rejected":
            return self._reply(422, {"detail": "unknown key: run.typo"})
        self._reply(201, {"id": 43 if scenario == "no_trend" else 42})

    def do_GET(self):
        path, _, query = self.path.partition("?")
        if path == "/healthz":
            return self._reply(200, {"status": "ok"})
        run_id = path.removeprefix("/api/v1/runs/").removesuffix("/trend.png")
        (RECORD_DIR / f"trend-{run_id}.query").write_text(query)
        if run_id == "42":
            return self._reply(200, PNG, "image/png")
        self._reply(422, {"detail": "no numeric perf metric"})


RECORD_DIR.mkdir(parents=True, exist_ok=True)
HTTPServer(("127.0.0.1", int(sys.argv[1])), Hub).serve_forever()
