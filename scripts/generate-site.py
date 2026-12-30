from __future__ import annotations

import hashlib
import html
import json
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from email.utils import format_datetime
from pathlib import Path
from urllib.parse import quote, unquote
from xml.sax.saxutils import escape as xml_escape

from render_markdown import Renderer

MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

ROOT = Path(__file__).resolve().parent.parent
CONTENT_DIR = ROOT / "content" / "posts"
POST_DIR = ROOT / "post"
IMAGE_DIR = ROOT / "images"
INDEX_PATH = ROOT / "index.html"
RSS_PATH = ROOT / "rss.xml"

SITE_TITLE = "Ratan Panjwani"
SITE_DESCRIPTION = "Personal site and blog of Ratan Panjwani, a data engineer sharing writing and projects."
SITE_URL = "https://ratan.dev"
AUTHOR_ROLE = "Data Engineer"
PROFILE_IMAGE = "ratan_pic.png"
PROFILE_LINK = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
EMAIL = "ratanpanjwani22@gmail.com"
LINKEDIN = "https://www.linkedin.com/in/ratan-panjwani"

FRONT_MATTER_RE = re.compile(r"^---\n(.*?)\n---[ \t]*(?:\n(.*))?$", re.DOTALL)
PROPERTY_RE = re.compile(r"^([^\s:#\-][^:]*):")
PLAIN_VALUE_RE = re.compile(r"(?:[^\W_](?:[^:#\n\"]|:(?=\S)|(?<=\S)#)*(?<!:))?")
SLUG_RE = re.compile(r"[^a-z0-9]+")
IMAGE_TYPES = {".avif", ".gif", ".jpeg", ".jpg", ".png", ".svg", ".webp"}


@dataclass
class Post:
    source: Path
    slug: str
    title: str
    date: str
    description: str
    body: str
    html: str = ""
    images: list[Path] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    linked: set[str] = field(default_factory=set)

    @property
    def output_path(self) -> Path:
        return POST_DIR / f"{self.slug}.html"

    @property
    def display_date(self) -> str:
        year, month, day = self.date.split("-")
        return f"{year} {MONTHS[int(month) - 1]} {day}"

    @property
    def rss_date(self) -> str:
        midnight = datetime.fromisoformat(self.date).replace(tzinfo=timezone.utc)
        return format_datetime(midnight, usegmt=True)

    @property
    def path(self) -> str:
        return f"/post/{self.slug}.html"

    @property
    def absolute_url(self) -> str:
        return f"{SITE_URL}{self.path}"


def parse_front_matter(content: str) -> tuple[dict[str, str], str]:
    match = FRONT_MATTER_RE.match(content.strip())
    if not match:
        raise ValueError("needs a title and date at the top, between two --- lines")
    raw_meta, body = match.groups(default="")
    return {key: read_value(lines) for key, lines in split_properties(raw_meta)}, body.strip()


def split_properties(raw_meta: str) -> list[tuple[str, list[str]]]:
    """Groups each property with the lines under it, such as a list of tags."""
    entries: list[tuple[str, list[str]]] = []
    for line in raw_meta.splitlines():
        if match := PROPERTY_RE.match(line):
            entries.append((match.group(1).strip(), [line]))
        elif entries:
            entries[-1][1].append(line)
        elif line.strip():
            raise ValueError(f"has a line at the top that can't be read: {line}")
    return entries


def read_value(lines: list[str]) -> str:
    first = lines[0].partition(":")[2].strip()
    rest = [line.strip() for line in lines[1:] if line.strip()]
    if first in (">", ">-", ">+", "|", "|-", "|+"):
        return " ".join(rest)
    value = " ".join([first, *rest]) if first else ""
    if len(value) > 1 and value[0] == value[-1] == "'":
        return value[1:-1].replace("''", "'")
    if len(value) > 1 and value[0] == value[-1] == '"':
        try:
            return str(json.loads(value))
        except ValueError:
            return value[1:-1]
    return value


def write_value(value: str) -> str:
    """Quotes a value when Obsidian would otherwise misread it."""
    return value if PLAIN_VALUE_RE.fullmatch(value) else json.dumps(value, ensure_ascii=False)


def set_properties(content: str, values: dict[str, str]) -> str:
    """Returns the top of a post with some values changed and all others kept."""
    match = FRONT_MATTER_RE.match(content.strip())
    entries = split_properties(match.group(1)) if match else []
    written = {key: [f"{key}: {write_value(value)}".rstrip()] for key, value in values.items()}
    lines = [line for key, old in entries for line in written.pop(key, old)]
    lines += [line for new in written.values() for line in new]
    return "---\n" + "\n".join(lines) + "\n---\n"


def filename_to_slug(filename: str) -> str:
    name = filename.rsplit(".", 1)[0]
    parts = name.split("-", 3)
    if len(parts) == 4 and all(parts[i].isdigit() for i in range(3)):
        return parts[3]
    return name


def slugify(value: str) -> str:
    slug = SLUG_RE.sub("-", value.lower()).strip("-")
    return slug or "post"


def validate_date(value: str) -> None:
    try:
        valid = date.fromisoformat(value).isoformat() == value
    except ValueError:
        valid = False
    if not valid:
        raise ValueError(f"needs a real date written as YYYY-MM-DD, not: {value}")


def slug_of(filename: str) -> str:
    return slugify(filename_to_slug(filename))


def read_post(path: Path) -> Post:
    meta, body = parse_front_matter(path.read_text(encoding="utf-8"))
    title = meta.get("title", "")
    if not title:
        raise ValueError("needs a title")
    post_date = meta.get("date", "").partition("T")[0]
    if not post_date:
        raise ValueError("needs a date")
    validate_date(post_date)
    return Post(
        source=path,
        slug=slug_of(path.name),
        title=title,
        date=post_date,
        description=meta.get("description") or title,
        body=body,
    )


def load_site() -> tuple[list[Post], dict[str, str]]:
    """Reads every post. Files that are not ready are left out, with the reason."""
    posts: list[Post] = []
    problems: dict[str, str] = {}
    slugs: dict[str, str] = {}
    for path in sorted(CONTENT_DIR.glob("*.md")):
        try:
            post = read_post(path)
        except (ValueError, OSError) as exc:
            problems[path.name] = str(exc)
            continue
        if other := slugs.get(post.slug):
            problems[path.name] = f"has the same web address as {other}"
            continue
        slugs[post.slug] = path.name
        posts.append(post)
    posts.sort(key=lambda post: (post.date, post.slug), reverse=True)

    by_name = {unicodedata.normalize("NFC", post.source.stem).lower(): post for post in posts}

    def find_post(target: str) -> tuple[str, str] | None:
        name = unicodedata.normalize("NFC", Path(unquote(target)).name).removesuffix(".md").lower()
        found = by_name.get(name)
        return (found.path, found.title) if found else None

    for post in posts:
        images: dict[str, Path] = {}

        def find_image(target: str, images: dict[str, Path] = images) -> str | None:
            path = locate_image(target)
            if path is None:
                return None
            images[path.name] = path
            return f"/images/{quote(path.name)}"

        renderer = Renderer(find_image, find_post)
        post.html = renderer.render(post.body)
        post.images = list(images.values())
        post.warnings = renderer.warnings
        post.linked = renderer.linked
    return posts, problems


def load_posts() -> list[Post]:
    return load_site()[0]


def locate_image(target: str) -> Path | None:
    """Finds an image the way Obsidian does: by its path, or by name in any folder."""
    if Path(target).suffix.lower() not in IMAGE_TYPES:
        return None
    for name in (target, unquote(target)):
        path = (CONTENT_DIR / name).resolve()
        if path.is_file() and path.is_relative_to(CONTENT_DIR):
            return path
    name = Path(unquote(target)).name
    matches = (path for path in sorted(CONTENT_DIR.rglob("*")) if path.name == name and path.is_file())
    return next((path for path in matches if not is_hidden(path)), None)


def is_hidden(path: Path) -> bool:
    return any(part.startswith(".") for part in path.relative_to(CONTENT_DIR).parts)


def asset_url(name: str) -> str:
    # The version changes with the file, so browsers never reuse an outdated copy.
    version = hashlib.sha256((ROOT / name).read_bytes()).hexdigest()[:8]
    return f"/{name}?v={version}"


def render_header() -> str:
    return f'''    <header class="header-bio">
      <a class="profile-link" href="{PROFILE_LINK}" target="_blank" rel="noopener" aria-label="Open profile link in a new tab">
        <img class="profile" alt="Profile picture of {SITE_TITLE}" src="/{PROFILE_IMAGE}" width="128" height="128" />
      </a>

      <div class="header-info">
        <h1><a class="site-title" href="/">{SITE_TITLE}</a></h1>
        <p class="tagline">{AUTHOR_ROLE}</p>
        <p class="social-links">
          <a href="mailto:{EMAIL}">Email</a>
          <span aria-hidden="true">·</span>
          <a href="{LINKEDIN}" target="_blank" rel="noopener">LinkedIn</a>
        </p>
      </div>
    </header>'''


def render_footer() -> str:
    # The script keeps the year current; the generated year is the no-JavaScript fallback.
    return f'''    <footer class="site-footer">
      <p>{SITE_TITLE} © <span id="year">{date.today().year}</span></p>
      <script>document.getElementById("year").textContent = new Date().getFullYear();</script>
    </footer>'''


def render_page(title: str, description: str, main: str) -> str:
    return f'''<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <meta name="description" content="{html.escape(description, quote=True)}" />
  <title>{html.escape(title)}</title>
  <link rel="alternate" type="application/rss+xml" title="{SITE_TITLE}" href="/rss.xml" />
  <link rel="stylesheet" type="text/css" href="{asset_url("style.css")}" />
</head>
<body>
  <div class="container">
{render_header()}

    <hr />

    <main>
{main}
    </main>

    <hr />

{render_footer()}
  </div>
  <script src="{asset_url("posts.js")}"></script>
</body>
</html>
'''


def render_post_row(post: Post, href: str, *, heading: bool = False) -> str:
    # Shared by the home page and post pages so the headline looks the same on both.
    link = f'<a href="{href}">{html.escape(post.title)}</a>'
    if heading:
        link = f"<h1>{link}</h1>"
    return f'''        <div class="post-row">
          <time datetime="{post.date}">{post.display_date}</time>
          {link}
        </div>'''


def render_post(post: Post) -> str:
    main = f'''      <article class="post-entry">
{render_post_row(post, "/", heading=True)}
        <div class="post-body">
{post.html}

          <a href="/" class="back-link">← Back to posts</a>
        </div>
      </article>'''
    return render_page(f"{post.title} - {SITE_TITLE}", post.description, main)


def render_index(posts: list[Post]) -> str:
    items = "\n".join(
        f'''        <li class="post-entry">
{render_post_row(post, post.path)}
        </li>'''
        for post in posts
    )
    main = f'''      <ul class="post-list">
{items}
      </ul>'''
    return render_page(SITE_TITLE, SITE_DESCRIPTION, main)


def render_rss(posts: list[Post]) -> str:
    items: list[str] = []
    for post in posts:
        description = xml_escape(post.description)
        title = xml_escape(post.title)
        link = xml_escape(post.absolute_url)
        # Feed readers show posts away from the site, so they need full addresses.
        body_html = re.sub(r'( (?:href|src)=")/', rf"\g<1>{SITE_URL}/", post.html)
        items.append(
            f'''    <item>
      <title>{title}</title>
      <link>{link}</link>
      <guid>{link}</guid>
      <pubDate>{post.rss_date}</pubDate>
      <description>{description}</description>
      <content:encoded><![CDATA[{body_html}]]></content:encoded>
    </item>'''
        )
    item_xml = "\n".join(items)
    return f'''<?xml version="1.0" encoding="UTF-8" ?>
<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
  <channel>
    <title>{xml_escape(SITE_TITLE)}</title>
    <link>{xml_escape(SITE_URL)}</link>
    <description>{xml_escape(SITE_DESCRIPTION)}</description>
    <language>en-us</language>
{item_xml}
  </channel>
</rss>
'''


def generate_site() -> tuple[list[Post], dict[str, str]]:
    posts, problems = load_site()
    # Both folders hold only generated files, so anything left over is out of date.
    write_folder(POST_DIR, {f"{post.slug}.html": render_post(post).encode() for post in posts}, "*.html")
    write_folder(IMAGE_DIR, {path.name: path.read_bytes() for post in posts for path in post.images}, "*")
    INDEX_PATH.write_text(render_index(posts), encoding="utf-8")
    RSS_PATH.write_text(render_rss(posts), encoding="utf-8")
    return posts, problems


def write_folder(folder: Path, files: dict[str, bytes], pattern: str) -> None:
    for old in folder.glob(pattern):
        if old.name not in files:
            old.unlink()
    if files:
        folder.mkdir(exist_ok=True)
    for name, data in files.items():
        (folder / name).write_bytes(data)


def prune_images() -> None:
    """Deletes images that no post uses. Only for the temporary copy made when publishing."""
    used = {path for post in load_posts() for path in post.images}
    for path in CONTENT_DIR.rglob("*"):
        if path.suffix.lower() in IMAGE_TYPES and path not in used:
            path.unlink()


def main() -> None:
    if "--prune-images" in sys.argv[1:]:
        prune_images()
    posts, problems = generate_site()
    print(f"Generated {len(posts)} post(s), index.html, and rss.xml")
    for name, problem in problems.items():
        print(f"Left out {name}: it {problem}")


if __name__ == "__main__":
    main()
