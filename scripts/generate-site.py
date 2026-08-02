from __future__ import annotations

import html
import re
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

ROOT = Path(__file__).resolve().parent.parent
CONTENT_DIR = ROOT / "content" / "posts"
POST_DIR = ROOT / "post"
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

FRONT_MATTER_RE = re.compile(r"^---\n(.*?)\n---\n(.*)$", re.DOTALL)
INLINE_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
SLUG_RE = re.compile(r"[^a-z0-9]+")


@dataclass
class Post:
    slug: str
    title: str
    date: str
    description: str
    body: str

    @property
    def output_path(self) -> Path:
        return POST_DIR / f"{self.slug}.html"

    @property
    def datetime_value(self) -> str:
        return self.date

    @property
    def display_date(self) -> str:
        year, month, day = self.date.split("-")
        month_name = [
            "Jan", "Feb", "Mar", "Apr", "May", "Jun",
            "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
        ][int(month) - 1]
        return f"{year} {month_name} {day}"

    @property
    def iso_datetime(self) -> str:
        return f"{self.date}T00:00:00+00:00"

    @property
    def absolute_url(self) -> str:
        return f"{SITE_URL}/post/{self.slug}.html"


def parse_front_matter(content: str) -> tuple[dict[str, str], str]:
    match = FRONT_MATTER_RE.match(content.strip())
    if not match:
        raise ValueError("Post is missing front matter delimited by ---")

    raw_meta, body = match.groups()
    meta: dict[str, str] = {}
    for line in raw_meta.splitlines():
        if not line.strip():
            continue
        key, sep, value = line.partition(":")
        if not sep:
            raise ValueError(f"Invalid front matter line: {line}")
        meta[key.strip()] = value.strip()
    return meta, body.strip()


def filename_to_slug(filename: str) -> str:
    name = filename.rsplit(".", 1)[0]
    parts = name.split("-", 3)
    if len(parts) == 4 and all(parts[i].isdigit() for i in range(3)):
        return parts[3]
    return name


def slugify(value: str) -> str:
    slug = SLUG_RE.sub("-", value.lower()).strip("-")
    return slug or "post"


def validate_date(date: str, path: Path) -> None:
    parts = date.split("-")
    if len(parts) != 3 or not all(part.isdigit() for part in parts):
        raise ValueError(f"{path} has invalid date format: {date}")
    _year, month, day = (int(part) for part in parts)
    if not 1 <= month <= 12 or not 1 <= day <= 31:
        raise ValueError(f"{path} has invalid date value: {date}")


def load_posts() -> list[Post]:
    posts: list[Post] = []
    for path in sorted(CONTENT_DIR.glob("*.md")):
        meta, body = parse_front_matter(path.read_text())
        title = meta.get("title")
        date = meta.get("date")
        description = meta.get("description")
        if not title or not date or not description:
            raise ValueError(f"{path} must define title, date, and description")
        validate_date(date, path)
        posts.append(
            Post(
                slug=filename_to_slug(path.name),
                title=title,
                date=date,
                description=description,
                body=body,
            )
        )
    posts.sort(key=lambda post: (post.date, post.slug), reverse=True)
    return posts


def render_inline(text: str) -> str:
    pieces: list[str] = []
    last = 0
    for match in INLINE_LINK_RE.finditer(text):
        start, end = match.span()
        pieces.append(html.escape(text[last:start]))
        label, url = match.groups()
        safe_label = html.escape(label)
        safe_url = html.escape(url, quote=True)
        pieces.append(f'<a href="{safe_url}">{safe_label}</a>')
        last = end
    pieces.append(html.escape(text[last:]))
    return "".join(pieces)


def render_code_block(lines: list[str]) -> str:
    code = "\n".join(html.escape(line) for line in lines)
    return f"      <pre><code>{code}</code></pre>"


def render_list(items: list[str]) -> str:
    rendered = "\n".join(f"        <li>{render_inline(item)}</li>" for item in items)
    return f"      <ul>\n{rendered}\n      </ul>"


def render_heading(level: int, text: str) -> str:
    safe_level = min(max(level, 1), 6)
    return f"      <h{safe_level}>{render_inline(text)}</h{safe_level}>"


def markdown_to_html(body: str) -> str:
    lines = body.splitlines()
    output: list[str] = []
    paragraph_lines: list[str] = []
    list_items: list[str] = []
    code_lines: list[str] = []
    in_code_block = False

    def flush_paragraph() -> None:
        nonlocal paragraph_lines
        if paragraph_lines:
            text = " ".join(line.strip() for line in paragraph_lines)
            output.append(f"      <p>{render_inline(text)}</p>")
            paragraph_lines = []

    def flush_list() -> None:
        nonlocal list_items
        if list_items:
            output.append(render_list(list_items))
            list_items = []

    for raw_line in lines:
        line = raw_line.rstrip()
        stripped = line.strip()

        if stripped.startswith("```"):
            flush_paragraph()
            flush_list()
            if in_code_block:
                output.append(render_code_block(code_lines))
                code_lines = []
                in_code_block = False
            else:
                in_code_block = True
            continue

        if in_code_block:
            code_lines.append(raw_line)
            continue

        if not stripped:
            flush_paragraph()
            flush_list()
            continue

        heading_match = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading_match:
            flush_paragraph()
            flush_list()
            hashes, heading_text = heading_match.groups()
            output.append(render_heading(len(hashes), heading_text))
            continue

        list_match = re.match(r"^[-*]\s+(.*)$", stripped)
        if list_match:
            flush_paragraph()
            list_items.append(list_match.group(1))
            continue

        paragraph_lines.append(stripped)

    flush_paragraph()
    flush_list()

    if in_code_block:
        output.append(render_code_block(code_lines))

    return "\n\n".join(output)


def base_header(home_href: str, image_src: str) -> str:
    return f'''    <header class="header-bio">
      <a class="profile-link" href="{PROFILE_LINK}" target="_blank" rel="noopener" aria-label="Open profile link in a new tab">
        <img class="profile" alt="Profile picture of Ratan Panjwani" src="{image_src}" width="128" height="128" />
      </a>

      <div class="header-info">
        <h1><a class="site-title" href="{home_href}">{SITE_TITLE}</a></h1>
        <p class="tagline">{AUTHOR_ROLE}</p>
        <p class="social-links">
          <a href="mailto:{EMAIL}">Email</a>
          <span aria-hidden="true">·</span>
          <a href="{LINKEDIN}" target="_blank" rel="noopener">LinkedIn</a>
        </p>
      </div>
    </header>'''


def render_post(post: Post) -> str:
    body_html = markdown_to_html(post.body)
    return f'''<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <meta name="description" content="{html.escape(post.description, quote=True)}" />
  <title>{html.escape(post.title)} - {SITE_TITLE}</title>
  <link rel="alternate" type="application/rss+xml" title="{SITE_TITLE}" href="../rss.xml" />
  <link rel="stylesheet" type="text/css" href="../style.css" />
  <link rel="stylesheet" type="text/css" href="../prism.css" />
</head>
<body>
  <div class="container">
{base_header("../index.html", "../ratan_pic.png")}

    <hr />

    <main class="post">
      <a href="../index.html" class="back-link">← Home Page</a>
      <article>
        <header class="post-header">
          <h1>{html.escape(post.title)}</h1>
          <p class="post-meta"><time datetime="{post.datetime_value}">{post.display_date}</time></p>
        </header>

{body_html}
      </article>
    </main>

    <hr />

    <footer class="site-footer">
      <p>Ratan Panjwani © 2026</p>
    </footer>
  </div>
</body>
</html>
'''


def render_index(posts: list[Post]) -> str:
    post_items = "\n".join(
        f'''          <li class="post-list-item">\n            <time datetime="{post.datetime_value}">{post.display_date}</time>\n            <span aria-hidden="true">—</span>\n            <a href="post/{post.slug}.html">{html.escape(post.title)}</a>\n          </li>'''
        for post in posts
    )
    return f'''<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <meta name="description" content="{html.escape(SITE_DESCRIPTION, quote=True)}" />
  <title>{SITE_TITLE}</title>
  <link rel="alternate" type="application/rss+xml" title="{SITE_TITLE}" href="/rss.xml" />
  <link rel="stylesheet" type="text/css" href="style.css" />
</head>
<body>
  <div class="container">
{base_header("index.html", PROFILE_IMAGE)}

    <hr />

    <main>
      <section aria-labelledby="blog-posts-title">
        <h2 id="blog-posts-title">Blog Posts</h2>
        <ul class="post-list">
{post_items}
        </ul>
      </section>
    </main>

    <hr />

    <footer class="site-footer">
      <p>Ratan Panjwani © 2026</p>
    </footer>
  </div>
</body>
</html>
'''


def render_rss(posts: list[Post]) -> str:
    items: list[str] = []
    for post in posts:
        description = xml_escape(post.description)
        title = xml_escape(post.title)
        link = xml_escape(post.absolute_url)
        body_html = markdown_to_html(post.body)
        items.append(
            f'''    <item>\n      <title>{title}</title>\n      <link>{link}</link>\n      <guid>{link}</guid>\n      <pubDate>{post.iso_datetime}</pubDate>\n      <description>{description}</description>\n      <content:encoded><![CDATA[{body_html}]]></content:encoded>\n    </item>'''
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


def generate_site() -> list[Post]:
    POST_DIR.mkdir(parents=True, exist_ok=True)
    posts = load_posts()
    for post in posts:
        _ = post.output_path.write_text(render_post(post))
    _ = INDEX_PATH.write_text(render_index(posts))
    _ = RSS_PATH.write_text(render_rss(posts))
    return posts


def main() -> None:
    posts = generate_site()
    print(f"Generated {len(posts)} post(s), index.html, and rss.xml")


if __name__ == "__main__":
    main()
