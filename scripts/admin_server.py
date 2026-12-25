from __future__ import annotations

import importlib.util
import json
import sys
from datetime import datetime, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

SCRIPT_DIR = Path(__file__).resolve().parent
GENERATE_SITE_PATH = SCRIPT_DIR / "generate-site.py"
MODULE_SPEC = importlib.util.spec_from_file_location("site_generator", GENERATE_SITE_PATH)
if MODULE_SPEC is None or MODULE_SPEC.loader is None:
    raise ImportError(f"Could not load generator module from {GENERATE_SITE_PATH}")
site_generator = importlib.util.module_from_spec(MODULE_SPEC)
sys.modules[MODULE_SPEC.name] = site_generator
MODULE_SPEC.loader.exec_module(site_generator)

CONTENT_DIR = site_generator.CONTENT_DIR
ROOT = site_generator.ROOT
generate_site = site_generator.generate_site
slugify = site_generator.slugify
validate_date = site_generator.validate_date

HOST = "127.0.0.1"
PORT = 8000
ADMIN_PAGE = ROOT / "admin" / "index.html"


class AdminHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def end_headers(self) -> None:
        # Always show the latest edits when previewing locally.
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/admin":
            self.path = "/admin/"
        if parsed.path == "/api/defaults":
            today = datetime.now(timezone.utc).date().isoformat()
            self.respond_json({"date": today})
            return
        super().do_GET()

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path != "/api/posts":
            self.send_error(404, "Not found")
            return

        content_length = self.headers.get("Content-Length")
        if not content_length:
            self.respond_json({"error": "Missing request body"}, status=400)
            return

        try:
            length = int(content_length)
            raw_payload = json.loads(self.rfile.read(length))
            if not isinstance(raw_payload, dict):
                raise ValueError("Payload must be an object")
            payload = raw_payload
            title = str(payload.get("title", "")).strip()
            post_date = str(payload.get("date", "")).strip()
            description = str(payload.get("description", "")).strip()
            body = str(payload.get("body", "")).rstrip()
        except (ValueError, json.JSONDecodeError):
            self.respond_json({"error": "Invalid JSON payload"}, status=400)
            return

        if not title or not post_date or not description or not body:
            self.respond_json({"error": "title, date, description, and body are required"}, status=400)
            return

        try:
            validate_date(post_date, Path("request"))
        except ValueError as exc:
            self.respond_json({"error": str(exc)}, status=400)
            return

        slug = slugify(title)
        filename = f"{post_date}-{slug}.md"
        source_path = CONTENT_DIR / filename

        front_matter = (
            f"---\n"
            f"title: {title}\n"
            f"date: {post_date}\n"
            f"description: {description}\n"
            f"---\n\n"
            f"{body}\n"
        )
        _ = source_path.write_text(front_matter)
        posts = generate_site()

        self.respond_json(
            {
                "message": f"Published '{title}'",
                "source": str(source_path.relative_to(ROOT)),
                "html": f"post/{slug}.html",
                "count": len(posts),
            },
            status=201,
        )

    def respond_json(self, payload: dict[str, object], status: int = 200) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        _ = self.wfile.write(body)


def main() -> None:
    if not ADMIN_PAGE.exists():
        raise FileNotFoundError(f"Admin page not found: {ADMIN_PAGE}")
    server = ThreadingHTTPServer((HOST, PORT), AdminHandler)
    print(f"Admin server running at http://{HOST}:{PORT}/admin/")
    _ = server.serve_forever()


if __name__ == "__main__":
    main()
