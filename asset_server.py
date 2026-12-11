#!/usr/bin/env python3
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from services.asset_delivery import content_type_for, resolve_public_asset_path


ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
UPLOADS = DATA / "uploads"
DB_FILE = Path(os.environ.get("APP_DB_FILE", DATA / "db.json"))


class AssetHandler(BaseHTTPRequestHandler):
    def _serve(self, include_body=True):
        path = urlparse(self.path).path
        if path == "/health":
            body = b"ok"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if include_body:
                self.wfile.write(body)
            return

        file_path = resolve_public_asset_path(path, DB_FILE, UPLOADS)
        if not file_path or not file_path.is_file():
            self.send_error(404)
            return

        body = file_path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type_for(file_path))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        if include_body:
            self.wfile.write(body)

    def do_GET(self):
        self._serve(True)

    def do_HEAD(self):
        self._serve(False)

    def log_message(self, *_args):
        return


if __name__ == "__main__":
    port = int(os.environ.get("ASSET_PORT", "8798"))
    ThreadingHTTPServer(("127.0.0.1", port), AssetHandler).serve_forever()
