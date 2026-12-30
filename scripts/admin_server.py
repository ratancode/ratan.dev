"""Serves the test site and the admin page, on this computer only."""

from __future__ import annotations

import json
import os
import sys
import threading
from datetime import date
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qsl, urlparse

import blog
import publish

HOST = "127.0.0.1"
PORT = 8000
ADMIN_PAGE = blog.ROOT / "admin" / "index.html"

GET_ACTIONS = {"/api/posts": "list", "/api/deployed": "deployed"}
POST_ACTIONS = {"/api/posts": "save", "/api/publish": "publish", "/api/unpublish": "unpublish"}


class AdminHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, directory=str(blog.ROOT), **kwargs)

    def end_headers(self) -> None:
        # Always show the latest edits when previewing locally.
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def do_GET(self) -> None:
        url = urlparse(self.path)
        if url.path == "/admin":
            self.path = "/admin/"
        if url.path == "/api/defaults":
            self.respond_json({"date": date.today().isoformat()})
        elif action := GET_ACTIONS.get(url.path):
            self.respond_with(action, dict(parse_qsl(url.query)))
        else:
            super().do_GET()

    def do_POST(self) -> None:
        action = POST_ACTIONS.get(urlparse(self.path).path)
        if action is None:
            self.send_error(404, "Not found")
            return
        # Only this computer's own admin page can pass both checks, not other websites.
        if self.headers.get("Host") not in (f"{HOST}:{PORT}", f"localhost:{PORT}"):
            self.respond_json({"error": "Open the admin page from this computer"}, status=403)
            return
        if self.headers.get_content_type() != "application/json":
            self.respond_json({"error": "Expected JSON"}, status=415)
            return
        try:
            payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        except ValueError:
            payload = None
        if not isinstance(payload, dict):
            self.respond_json({"error": "Invalid JSON payload"}, status=400)
            return
        self.respond_with(action, payload)

    def respond_with(self, action: str, payload: dict[str, Any]) -> None:
        status, result = blog.run(action, payload)
        self.respond_json(result, status=status)

    def respond_json(self, payload: dict[str, object], status: int = 200) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def refresh_quietly() -> None:
    try:
        publish.refresh(blog.ROOT)
    except publish.PublishError as exc:
        print(f"Could not check GitHub for what is live: {exc}")


def stop_with_parent() -> None:
    """Obsidian holds the other end of stdin open, so it ends when Obsidian closes."""
    sys.stdin.buffer.read()
    os._exit(0)


def main() -> None:
    if "--stop-with-parent" in sys.argv[1:]:
        threading.Thread(target=stop_with_parent, daemon=True).start()
    if not ADMIN_PAGE.exists():
        raise FileNotFoundError(f"Admin page not found: {ADMIN_PAGE}")
    server = ThreadingHTTPServer((HOST, PORT), AdminHandler)
    threading.Thread(target=refresh_quietly, daemon=True).start()
    print(f"Admin server running at http://{HOST}:{PORT}/admin/")
    server.serve_forever()


if __name__ == "__main__":
    main()
