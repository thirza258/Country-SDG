"""A small, safe Markdown renderer for lesson bodies.

Lesson content is trusted (it is committed to git), but rendering it through a
predictable subset is still preferable to shipping a full Markdown package:
the output uses the site's own CSS classes, raw HTML is escaped rather than
trusted, and every heading gets a stable id for accessible in-page navigation.

Supported syntax: ATX headings, paragraphs, emphasis, inline code, fenced code,
links, images, unordered and ordered lists, blockquotes, horizontal rules and
GitHub-style pipe tables.
"""

from __future__ import annotations

import html
import re
from urllib.parse import urlparse

_FENCE_RE = re.compile(r"^```\s*([A-Za-z0-9_+-]*)\s*$")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_UL_RE = re.compile(r"^\s*[-*+]\s+(.*)$")
_OL_RE = re.compile(r"^\s*(\d+)[.)]\s+(.*)$")
_HR_RE = re.compile(r"^\s{0,3}([-*_])(?:\s*\1){2,}\s*$")
_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$")
_SAFE_SCHEMES = {"http", "https", "mailto"}


def render_markdown(text):
    """Render Markdown to HTML using the subset described above."""
    if not text:
        return ""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks = []
    index = 0
    while index < len(lines):
        line = lines[index]
        if not line.strip():
            index += 1
            continue

        fence = _FENCE_RE.match(line)
        if fence:
            language = fence.group(1)
            index += 1
            code_lines = []
            while index < len(lines) and not _FENCE_RE.match(lines[index].strip()):
                code_lines.append(lines[index])
                index += 1
            if index < len(lines):
                index += 1
            class_attr = f' class="language-{html.escape(language)}"' if language else ""
            blocks.append(
                f"<pre><code{class_attr}>{html.escape(chr(10).join(code_lines))}</code></pre>"
            )
            continue

        heading = _HEADING_RE.match(line)
        if heading:
            level = len(heading.group(1))
            label = heading.group(2)
            blocks.append(
                f'<h{level} id="{_slug(label)}">{_inline(label)}</h{level}>'
            )
            index += 1
            continue

        if _HR_RE.match(line):
            blocks.append("<hr />")
            index += 1
            continue

        if line.lstrip().startswith(">"):
            quote_lines = []
            while index < len(lines) and lines[index].lstrip().startswith(">"):
                quote_lines.append(lines[index].lstrip()[1:].lstrip())
                index += 1
            blocks.append(
                "<blockquote>" + _render_paragraphs(quote_lines) + "</blockquote>"
            )
            continue

        if _UL_RE.match(line):
            items, index = _collect_list(lines, index, "ul")
            blocks.append(_render_list(items, "ul"))
            continue

        if _OL_RE.match(line):
            items, index = _collect_list(lines, index, "ol")
            blocks.append(_render_list(items, "ol"))
            continue

        if _is_table_start(lines, index):
            table, index = _render_table(lines, index)
            blocks.append(table)
            continue

        paragraph = []
        while index < len(lines):
            current = lines[index]
            if not current.strip():
                break
            if (
                _FENCE_RE.match(current)
                or _HEADING_RE.match(current)
                or _HR_RE.match(current)
                or current.lstrip().startswith(">")
                or _UL_RE.match(current)
                or _OL_RE.match(current)
                or _is_table_start(lines, index)
            ):
                break
            paragraph.append(current.strip())
            index += 1
        if paragraph:
            blocks.append(f"<p>{_inline(' '.join(paragraph))}</p>")

    return "\n".join(blocks)


def _is_table_start(lines, index):
    if index + 1 >= len(lines):
        return False
    first = lines[index]
    second = lines[index + 1]
    return "|" in first and bool(_TABLE_SEP_RE.match(second))


def _render_table(lines, index):
    header_cells = _split_row(lines[index])
    index += 2  # skip the separator row
    rows = []
    while index < len(lines) and "|" in lines[index] and lines[index].strip():
        rows.append(_split_row(lines[index]))
        index += 1
    head = "".join(f'<th scope="col">{_inline(cell)}</th>' for cell in header_cells)
    body = "".join(
        "<tr>" + "".join(f"<td>{_inline(cell)}</td>" for cell in row) + "</tr>"
        for row in rows
    )
    table = (
        '<div class="table-wrap"><table class="data-table">'
        f"<thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>"
    )
    return table, index


def _split_row(line):
    text = line.strip()
    if text.startswith("|"):
        text = text[1:]
    if text.endswith("|"):
        text = text[:-1]
    return [cell.strip() for cell in text.split("|")]


def _collect_list(lines, index, kind):
    items = []
    regex = _UL_RE if kind == "ul" else _OL_RE
    while index < len(lines):
        match = regex.match(lines[index])
        if not match:
            break
        value = match.group(1) if kind == "ul" else match.group(2)
        # A simple continuation line indented under the item is joined to it.
        index += 1
        continuation = []
        while (
            index < len(lines)
            and lines[index].strip()
            and not regex.match(lines[index])
            and lines[index].startswith("  ")
            and not _UL_RE.match(lines[index])
            and not _OL_RE.match(lines[index])
        ):
            continuation.append(lines[index].strip())
            index += 1
        if continuation:
            value = value + " " + " ".join(continuation)
        items.append(value)
    return items, index


def _render_list(items, kind):
    rendered = "".join(f"<li>{_inline(item)}</li>" for item in items)
    return f"<{kind}>{rendered}</{kind}>"


def _render_paragraphs(lines):
    paragraphs = []
    buffer = []
    for line in lines:
        if line.strip():
            buffer.append(line.strip())
        elif buffer:
            paragraphs.append(f"<p>{_inline(' '.join(buffer))}</p>")
            buffer = []
    if buffer:
        paragraphs.append(f"<p>{_inline(' '.join(buffer))}</p>")
    return "".join(paragraphs)


def _inline(text):
    escaped = html.escape(text, quote=False)
    placeholders = {}

    def stash(value):
        key = f"\x00{len(placeholders)}\x00"
        placeholders[key] = value
        return key

    # Inline code first, so Markdown syntax inside it is never interpreted.
    escaped = re.sub(
        r"`([^`]+)`",
        lambda match: stash(f"<code>{match.group(1)}</code>"),
        escaped,
    )

    def image(match):
        alt = match.group(1)
        url = _safe_url(match.group(2))
        if url is None:
            return alt
        return stash(
            f'<img src="{html.escape(url)}" alt="{html.escape(alt)}" loading="lazy" />'
        )

    def link(match):
        label = match.group(1)
        url = _safe_url(match.group(2))
        if url is None:
            return label
        return stash(
            f'<a href="{html.escape(url)}">{_emphasis(label)}</a>'
        )

    escaped = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", image, escaped)
    escaped = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", link, escaped)
    # Bare URLs in angle brackets.
    escaped = re.sub(
        r"&lt;(https?://[^&]+?)&gt;",
        lambda match: stash(
            f'<a href="{html.escape(match.group(1))}" rel="noopener">{html.escape(match.group(1))}</a>'
        ),
        escaped,
    )
    escaped = _emphasis(escaped)

    for key, value in placeholders.items():
        escaped = escaped.replace(key, value)
    return escaped


def _emphasis(text):
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"__([^_]+)__", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<em>\1</em>", text)
    text = re.sub(r"(?<!\w)_([^_\n]+)_(?!\w)", r"<em>\1</em>", text)
    return text


def _safe_url(url):
    url = url.strip()
    if not url:
        return None
    parsed = urlparse(url)
    if parsed.scheme and parsed.scheme.lower() not in _SAFE_SCHEMES:
        return None
    if not parsed.scheme and url.startswith("//"):
        return None
    return url


def _slug(text):
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or "section"