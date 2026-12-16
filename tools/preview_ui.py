"""Serve the browser UI locally when the Compose services are unavailable.

This is a visual preview. Authentication and business APIs return 503 rather
than synthetic data, so the page cannot be mistaken for a running backend.
"""
from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from urllib.parse import urlsplit


WEB = Path(__file__).resolve().parents[1] / "web"
ASSETS = {
    "/": ("shop.html", "text/html; charset=utf-8"),
    "/shop": ("shop.html", "text/html; charset=utf-8"),
    "/static/shop.js": ("shop.js", "text/javascript; charset=utf-8"),
    "/static/shop.css": ("shop.css", "text/css; charset=utf-8"),
    "/static/market.png": ("market.png", "image/png"),
    "/retailer": ("index.html", "text/html; charset=utf-8"),
    "/static/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/static/app.js": ("app.js", "text/javascript; charset=utf-8"),
}


class PreviewHandler(BaseHTTPRequestHandler):
    def send_body(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path in ASSETS:
            filename, content_type = ASSETS[path]
            self.send_body(200, (WEB / filename).read_bytes(), content_type)
        elif path == "/auth/config":
            self.send_body(200, b'{"google_client_id":""}', "application/json")
        elif path.startswith(("/auth/", "/api/")):
            self.unavailable()
        else:
            self.send_body(404, b"Not found", "text/plain; charset=utf-8")

    def do_HEAD(self) -> None:
        self.do_GET()

    def do_POST(self) -> None:
        self.unavailable()

    def unavailable(self) -> None:
        body = json.dumps({"detail": "UI preview only. Start Docker Compose for sign-in and live data."}).encode()
        self.send_body(503, body, "application/json")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a read-only local UI preview")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), PreviewHandler)
    print(f"UI preview: http://127.0.0.1:{args.port} (backend unavailable)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()


if __name__ == "__main__":
    main()
