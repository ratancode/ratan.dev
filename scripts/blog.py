"""Everything the admin page and the Obsidian plugin can do with posts.

The plugin runs it as: python3 blog.py <action> '<JSON>', and reads JSON back.
"""

from __future__ import annotations

import fcntl
import importlib.util
import json
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Any

import publish

GENERATE_SITE_PATH = Path(__file__).resolve().parent / "generate-site.py"
MODULE_SPEC = importlib.util.spec_from_file_location("site_generator", GENERATE_SITE_PATH)
if MODULE_SPEC is None or MODULE_SPEC.loader is None:
    raise ImportError(f"Could not load generator module from {GENERATE_SITE_PATH}")
site = importlib.util.module_from_spec(MODULE_SPEC)
sys.modules[MODULE_SPEC.name] = site
MODULE_SPEC.loader.exec_module(site)

ROOT = site.ROOT
CONTENT_DIR = site.CONTENT_DIR
SITE_URL = site.SITE_URL
DESIGN_FILES = ("scripts/generate-site.py", "scripts/render_markdown.py", "style.css", "posts.js")

Data = dict[str, Any]


class RequestError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


@contextmanager
def one_at_a_time() -> Iterator[None]:
    """Keeps the admin page and Obsidian from saving or publishing at once."""
    with open(ROOT / ".git" / "blog.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def find_post(source: str) -> Any:
    posts, problems = site.load_site()
    if source in problems:
        raise RequestError(f"{source} is not ready: it {problems[source]}")
    post = next((post for post in posts if post.source.name == source), None)
    if post is None:
        raise RequestError(f"{source or 'That post'} no longer exists", 404)
    return post


def live_names() -> dict[str, str]:
    """The file name on GitHub for each web address that is live."""
    return {site.slug_of(name): name for name in publish.live_posts(ROOT)}


def state_of(post: Any, live: dict[str, str]) -> str:
    name = live.get(post.slug)
    if name is None:
        return "draft"
    same = name == post.source.name and all(publish.is_same(ROOT, path) for path in (post.source, *post.images))
    return "live" if same else "edited"


def describe(post: Any, live: dict[str, str]) -> Data:
    drafts = sorted(slug for slug in (Path(address).stem for address in post.linked) if slug not in live)
    warnings = [f"It links to {slug}, which is not live, so that link will be plain text for now." for slug in drafts]
    return {
        "source": post.source.name,
        "title": post.title,
        "date": post.date,
        "displayDate": post.display_date,
        "description": post.description,
        "body": post.body,
        "page": post.path.lstrip("/"),
        "warnings": post.warnings + warnings,
        "state": state_of(post, live),
    }


def list_posts(_payload: Data | None = None) -> Data:
    posts, problems = site.load_site()
    live = live_names()
    here = {path.name for path in CONTENT_DIR.glob("*.md")}
    slugs = {post.slug for post in posts}
    return {
        "posts": [describe(post, live) for post in posts],
        "problems": [{"source": name, "problem": problem} for name, problem in problems.items()],
        # Live posts whose file was deleted or renamed on this computer.
        "missing": [
            {"source": name, "page": f"post/{slug}.html"}
            for slug, name in live.items()
            if name not in here and slug not in slugs
        ],
    }


def post_status(payload: Data) -> Data:
    return {"post": describe(find_post(str(payload.get("source", ""))), live_names())}


def new_path(title: str, post_date: str) -> Path:
    slug = site.slugify(title)
    if any(site.slug_of(path.name) == slug for path in CONTENT_DIR.glob("*.md")):
        raise RequestError("A post with this title already exists. Edit that one, or change the title.", 409)
    return CONTENT_DIR / f"{post_date}-{slug}.md"


def create_post(payload: Data) -> Data:
    title = " ".join(str(payload.get("title", "")).split())
    if not title:
        raise RequestError("Give the post a title")
    today = date.today().isoformat()
    path = new_path(title, today)
    top = site.set_properties("", {"title": title, "date": today, "description": ""})
    path.write_text(f"{top}\n", encoding="utf-8")
    site.generate_site()
    return {"source": path.name}


def save_post(payload: Data) -> Data:
    source = str(payload.get("source", ""))
    title = " ".join(str(payload.get("title", "")).split())
    post_date = str(payload.get("date", "")).strip()
    description = " ".join(str(payload.get("description", "")).split())
    body = str(payload.get("body", "")).replace("\r\n", "\n").rstrip()
    if not title or not post_date or not description or not body:
        raise RequestError("title, date, description, and body are required")
    try:
        site.validate_date(post_date)
    except ValueError as exc:
        raise RequestError(f"The post {exc}") from None

    # Editing keeps the file name, so the post keeps its web address.
    path = find_post(source).source if source else new_path(title, post_date)
    old = path.read_text(encoding="utf-8") if source else ""
    top = site.set_properties(old, {"title": title, "date": post_date, "description": description})
    path.write_text(f"{top}\n{body}\n", encoding="utf-8")
    site.generate_site()
    return post_status({"source": path.name})


def build_preview(payload: Data) -> Data:
    site.generate_site()
    return post_status(payload)


def publish_post(payload: Data) -> Data:
    post = find_post(str(payload.get("source", "")))
    if not post.body:
        raise RequestError("The post is empty")
    site.generate_site()
    changed = publish.publish(ROOT, post.source, post.title, post.images, site.slug_of)
    return {
        "post": describe(post, live_names()),
        "changed": changed,
        "designPending": not all(publish.is_same(ROOT, ROOT / name) for name in DESIGN_FILES),
    }


def unpublish_post(payload: Data) -> Data:
    """Also works for a live post whose file is no longer on this computer."""
    source = Path(str(payload.get("source", ""))).name
    slug = site.slug_of(source)
    publish.refresh(ROOT)
    if slug not in live_names():
        raise RequestError("That post is not on the live site", 404)
    path = CONTENT_DIR / source
    try:
        title = site.read_post(path).title
    except (ValueError, OSError):
        title = slug
    changed = publish.unpublish(ROOT, slug, title, site.slug_of)
    return {"changed": changed, "page": f"post/{slug}.html"}


def deploy_status(payload: Data) -> Data:
    slug = site.slug_of(str(payload.get("source", "")))
    return {"deployed": publish.is_deployed(ROOT, SITE_URL, f"post/{slug}.html")}


# The second value says whether the action changes files, so only one may run at a time.
ACTIONS: dict[str, tuple[Callable[[Data], Data], bool]] = {
    "list": (list_posts, False),
    "status": (post_status, False),
    "deployed": (deploy_status, False),
    "new": (create_post, True),
    "save": (save_post, True),
    "preview": (build_preview, True),
    "publish": (publish_post, True),
    "unpublish": (unpublish_post, True),
}


def run(action: str, payload: Data) -> tuple[int, Data]:
    """Runs one action and returns an HTTP-style status with the result or an error."""
    if action not in ACTIONS:
        return 404, {"error": "Unknown action"}
    function, changes_files = ACTIONS[action]
    try:
        if not changes_files:
            return 200, function(payload)
        with one_at_a_time():
            return 200, function(payload)
    except RequestError as exc:
        return exc.status, {"error": str(exc)}
    except publish.PublishError as exc:
        return 502, {"error": str(exc)}


def main() -> None:
    action = sys.argv[1] if len(sys.argv) > 1 else ""
    status, result = run(action, json.loads(sys.argv[2]) if len(sys.argv) > 2 else {})
    print(json.dumps(result))
    sys.exit(status != 200)


if __name__ == "__main__":
    main()
