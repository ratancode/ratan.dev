"""Turns the Markdown that Obsidian writes into HTML for the site."""

from __future__ import annotations

import html
import re
from collections.abc import Callable
from dataclasses import dataclass, field

FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
HEADING_RE = re.compile(r"^ {0,3}(#{1,6})\s+(.*?)(?:\s+#+)?\s*$")
RULE_RE = re.compile(r"^ {0,3}([-*_])(?:\s*\1){2,}\s*$")
QUOTE_RE = re.compile(r"^ {0,3}> ?")
CALLOUT_RE = re.compile(r"^\[!([\w-]+)\][+-]?\s*(.*)$")
ITEM_RE = re.compile(r"^( *)([-*+]|\d{1,9}[.)])(\s+)(.*)$")
TASK_RE = re.compile(r"^\[([ xX])\]\s+")
TABLE_RULE_RE = re.compile(r"^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$")

# Comments are private notes, so they are dropped. Code is matched first and kept.
COMMENT_RE = re.compile(r"(^ {0,3}```.*?^ {0,3}```|`[^`\n]*`)|%%.*?%%|<!--.*?-->", re.DOTALL | re.MULTILINE)

LINK_TARGET = r"(?:[^()]|\([^()]*\))+"  # Allows one pair of brackets inside an address.
INLINE_RE = re.compile(
    r"\\(?P<escape>[!-/:-@\[-`{-~])"
    r"|(?P<ticks>`+)(?P<code>.+?)(?<!`)(?P=ticks)(?!`)"
    r"|!\[\[(?P<embed>[^\]]+)\]\]"
    r"|\[\[(?P<wiki>[^\]]+)\]\]"
    r"|!\[(?P<alt>[^\]]*)\]" + r"\((?P<image>" + LINK_TARGET + r")\)"
    r"|\[(?P<label>(?:[^\[\]]|!?\[[^\]]*\](?:\([^()]*\))?)+)\]" + r"\((?P<url>" + LINK_TARGET + r")\)"
    r"|<(?P<angle>https?://[^\s<>]+)>"
    r"|(?P<bare>https?://[^\s<>]+)",
    re.DOTALL,
)
EMPHASIS = [
    (re.compile(r"\*\*\*(?=\S)(.+?)(?<=\S)\*\*\*", re.DOTALL), r"<strong><em>\1</em></strong>"),
    (re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", re.DOTALL), r"<strong>\1</strong>"),
    (re.compile(r"(?<!\w)__(?=\S)(.+?)(?<=\S)__(?!\w)", re.DOTALL), r"<strong>\1</strong>"),
    (re.compile(r"(?<![*\w])\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?![*\w])", re.DOTALL), r"<em>\1</em>"),
    (re.compile(r"(?<!\w)_(?=[^\s_])(.+?)(?<=[^\s_])_(?!\w)", re.DOTALL), r"<em>\1</em>"),
    (re.compile(r"~~(?=\S)(.+?)(?<=\S)~~", re.DOTALL), r"<del>\1</del>"),
    (re.compile(r"==(?=\S)(.+?)(?<=\S)==", re.DOTALL), r"<mark>\1</mark>"),
]
UNSUPPORTED = [
    (re.compile(r"\[\^[^\]]+\]"), "footnotes"),
    (re.compile(r"\$\$.+?\$\$", re.DOTALL), "math"),
]


@dataclass
class Renderer:
    # Both return None when the target does not exist.
    find_image: Callable[[str], str | None]
    find_post: Callable[[str], tuple[str, str] | None]  # (address, title)
    warnings: list[str] = field(default_factory=list)
    linked: set[str] = field(default_factory=set)  # Addresses of the posts it links to.

    def render(self, body: str) -> str:
        body = COMMENT_RE.sub(lambda match: match.group(1) or "", body.replace("\0", ""))
        prose = re.sub(r"^ {0,3}```.*?^ {0,3}```|`[^`\n]*`", "", body, flags=re.DOTALL | re.MULTILINE)
        for pattern, name in UNSUPPORTED:
            if pattern.search(prose):
                self.warn(f"The site can't show {name}, so they will appear as plain text.")
        blocks = self.blocks(expand_tabs(body.splitlines()))
        return "\n\n".join("      " + block for block in blocks)

    def warn(self, message: str) -> None:
        if message not in self.warnings:
            self.warnings.append(message)

    # Blocks

    def blocks(self, lines: list[str]) -> list[str]:
        output: list[str] = []
        i = 0
        while i < len(lines):
            line = lines[i]
            if not line.strip():
                i += 1
            elif fence := FENCE_RE.match(line):
                i, block = self.code_block(lines, i, fence.group(1))
                output.append(block)
            elif heading := HEADING_RE.match(line):
                level = len(heading.group(1))
                output.append(f"<h{level}>{self.inline(heading.group(2))}</h{level}>")
                i += 1
            elif RULE_RE.match(line):
                output.append("<hr />")
                i += 1
            elif QUOTE_RE.match(line):
                i, block = self.quote(lines, i)
                output.append(block)
            elif ITEM_RE.match(line):
                i, block = self.list(lines, i)
                output.append(block)
            elif is_table(lines, i):
                i, block = self.table(lines, i)
                output.append(block)
            else:
                start = i
                i += 1
                while i < len(lines) and not starts_block(lines, i):
                    i += 1
                output.append(f"<p>{self.paragraph(lines[start:i])}</p>")
        return output

    def paragraph(self, lines: list[str]) -> str:
        text = ""
        for line in lines[:-1]:
            hard_break = line.endswith("  ") or line.endswith("\\")
            text += line.strip().removesuffix("\\" if hard_break else "") + ("\0br\0" if hard_break else " ")
        return self.inline(text + lines[-1].strip()).replace("\0br\0", "<br />\n")

    def code_block(self, lines: list[str], i: int, fence: str) -> tuple[int, str]:
        code: list[str] = []
        i += 1
        while i < len(lines):
            end = FENCE_RE.match(lines[i])
            i += 1
            if end and end.group(1).startswith(fence) and not end.group(2).strip():
                break
            code.append(lines[i - 1])
        return i, f"<pre><code>{html.escape(chr(10).join(code))}</code></pre>"

    def quote(self, lines: list[str], i: int) -> tuple[int, str]:
        inner: list[str] = []
        while i < len(lines) and (QUOTE_RE.match(lines[i]) or (inner[-1:] != [""] and not starts_block(lines, i))):
            inner.append(QUOTE_RE.sub("", lines[i], count=1).rstrip("\n"))
            i += 1
        title = ""
        if callout := CALLOUT_RE.match(inner[0]):
            name = callout.group(2) or callout.group(1).capitalize()
            title = f"<p><strong>{self.inline(name)}</strong></p>\n"
            inner = inner[1:]
        return i, "<blockquote>\n" + title + "\n".join(self.blocks(inner)) + "\n</blockquote>"

    def list(self, lines: list[str], i: int) -> tuple[int, str]:
        first = ITEM_RE.match(lines[i])
        assert first
        indent = len(first.group(1))
        ordered = first.group(2)[0].isdigit()
        items: list[str] = []
        while i < len(lines):
            item = ITEM_RE.match(lines[i])
            if (
                not item
                or RULE_RE.match(lines[i])
                or len(item.group(1)) > indent + 3
                or item.group(2)[0].isdigit() != ordered
            ):
                break
            width = item.start(4) if item.group(4) else item.end(2) + 1
            inner = [item.group(4)]
            own_indent = len(item.group(1))
            i += 1
            while i < len(lines):
                line = lines[i]
                depth = len(line) - len(line.lstrip(" "))
                if not line.strip():
                    following = next((later for later in lines[i:] if later.strip()), "")
                    if len(following) - len(following.lstrip(" ")) <= own_indent:
                        break
                elif depth <= own_indent and (ITEM_RE.match(line) or starts_block(lines, i) or not inner[-1].strip()):
                    break
                inner.append(line[min(width, depth):])
                i += 1
            items.append(f"<li>{self.item(inner)}</li>")
            # A blank line between two items of the same list does not end it.
            following = next((n for n in range(i, len(lines)) if lines[n].strip()), len(lines))
            if following < len(lines) and ITEM_RE.match(lines[following]):
                i = following
        tag = "ol" if ordered else "ul"
        number = int(first.group(2)[:-1]) if ordered else 1
        start = f' start="{number}"' if number != 1 else ""
        return i, f"<{tag}{start}>\n" + "\n".join(items) + f"\n</{tag}>"

    def item(self, lines: list[str]) -> str:
        box = ""
        if task := TASK_RE.match(lines[0]):
            box = "☐ " if task.group(1) == " " else "☑ "
            lines = [lines[0][task.end():], *lines[1:]]
        inner = self.blocks(lines)
        if inner and inner[0].startswith("<p>"):
            inner[0] = inner[0].removeprefix("<p>").removesuffix("</p>")
        return box + "\n".join(inner)

    def table(self, lines: list[str], i: int) -> tuple[int, str]:
        def row(line: str, tag: str) -> str:
            cells = re.split(r"(?<!\\)\|", line.strip().removeprefix("|"))
            if len(cells) > 1 and not cells[-1].strip():
                cells.pop()
            rendered = "".join(f"<{tag}>{self.inline(cell.strip().replace(chr(92) + '|', '|'))}</{tag}>" for cell in cells)
            return f"<tr>{rendered}</tr>"

        rows = [row(lines[i], "th")]
        i += 2
        while i < len(lines) and "|" in lines[i]:
            rows.append(row(lines[i], "td"))
            i += 1
        return i, '<div class="table"><table>\n' + "\n".join(rows) + "\n</table></div>"

    # Inline text

    def inline(self, text: str) -> str:
        done: list[str] = []  # Finished pieces, protected from the emphasis rules.

        def protect(piece: str) -> str:
            done.append(piece)
            return f"\0{len(done) - 1}\0"

        def replace(match: re.Match[str]) -> str:
            part = match.groupdict()
            if part["escape"]:
                return protect(html.escape(part["escape"]))
            if part["code"]:
                code = part["code"]
                if code.startswith(" ") and code.endswith(" ") and code.strip():
                    code = code[1:-1]
                return protect(f"<code>{html.escape(code)}</code>")
            if part["embed"]:
                target, _, size = part["embed"].partition("|")
                return protect(self.image(target.strip(), size.strip()))
            if part["wiki"]:
                target, _, label = part["wiki"].partition("|")
                return protect(self.post_link(target.strip(), label.strip()))
            if part["image"]:
                return protect(self.image(clean_url(part["image"]), part["alt"]))
            if part["url"]:
                url = clean_url(part["url"])
                if re.search(r"\.md(#.*)?$", url) and "://" not in url:
                    return protect(self.post_link(url, part["label"]))
                return protect(f'<a href="{html.escape(url)}">{self.inline(part["label"])}</a>')
            if part["angle"]:
                return protect(link(part["angle"]))
            url, rest = split_url(part["bare"])
            return protect(link(url)) + rest

        text = html.escape(INLINE_RE.sub(replace, text))
        for pattern, replacement in EMPHASIS:
            text = pattern.sub(replacement, text)
        return re.sub(r"\0(\d+)\0", lambda match: done[int(match.group(1))], text)

    def image(self, target: str, alt: str) -> str:
        name, _, size = alt.rpartition("|")
        if not re.fullmatch(r"\d+(x\d+)?", size):
            name, size = alt, ""
        width = f' width="{size.partition("x")[0]}"' if size else ""
        if re.match(r"https?://", target):
            address = target
        else:
            address = self.find_image(target)
            if address is None:
                self.warn(f"Can't show {target}. Only image files in the blog folder work.")
                return html.escape(name)
        return f'<img src="{html.escape(address)}" alt="{html.escape(name)}"{width} loading="lazy" />'

    def post_link(self, target: str, label: str) -> str:
        name = target.partition("#")[0]
        post = self.find_post(name)
        if post is None:
            self.warn(f"The link to {name or target} goes nowhere, so it will be plain text.")
            return self.inline(label) if label else html.escape(re.sub(r"^\d{4}-\d{2}-\d{2}-|\.md$", "", name or target))
        address, title = post
        self.linked.add(address)
        return f'<a href="{html.escape(address)}">{self.inline(label) if label else html.escape(title)}</a>'


def expand_tabs(lines: list[str]) -> list[str]:
    """Obsidian indents lists with tabs. Code at the left edge keeps its own."""
    output: list[str] = []
    fence = ""
    for line in lines:
        mark = FENCE_RE.match(line)
        if fence:
            output.append(line)
            if mark and mark.group(1).startswith(fence):
                fence = ""
            continue
        if mark:
            fence = mark.group(1)
        text = line.lstrip(" \t")
        output.append(line[: len(line) - len(text)].expandtabs(4) + text)
    return output


def is_table(lines: list[str], i: int) -> bool:
    return "|" in lines[i] and i + 1 < len(lines) and "|" in lines[i + 1] and bool(TABLE_RULE_RE.match(lines[i + 1]))


def starts_block(lines: list[str], i: int) -> bool:
    """Whether a line ends the paragraph before it."""
    line = lines[i]
    item = ITEM_RE.match(line)
    return (
        not line.strip()
        or any(pattern.match(line) for pattern in (FENCE_RE, HEADING_RE, RULE_RE, QUOTE_RE))
        or bool(item and item.group(4) and (not item.group(2)[0].isdigit() or item.group(2)[:-1] == "1"))
        or is_table(lines, i)
    )


def clean_url(url: str) -> str:
    url = re.sub(r"""\s+(?:"[^"]*"|'[^']*')\s*$""", "", url.strip())
    return url.removeprefix("<").removesuffix(">")


def split_url(url: str) -> tuple[str, str]:
    """Leaves punctuation that ends the sentence out of a bare web address."""
    end = len(url)
    while end and (url[end - 1] in ".,;:!?\"'*_~" or (url[end - 1] == ")" and url[:end].count(")") > url[:end].count("("))):
        end -= 1
    return url[:end], url[end:]


def link(url: str) -> str:
    return f'<a href="{html.escape(url)}">{html.escape(url)}</a>'
