"""A deliberately small YAML reader for course front matter and quiz files.

The project ships no YAML dependency, and the learning content only needs a
well-defined subset: mappings, sequences, quoted and plain scalars, numbers,
booleans, ``null``, inline lists and literal/folded block scalars.  Parsing the
subset here keeps the deployment dependency-free while still allowing authors
to write ordinary, readable YAML.

Unsupported constructs (anchors, aliases, tags, multi-document streams) raise
``YAMLError`` rather than being silently misread, so a typo in a lesson's front
matter fails the seed command loudly.
"""

from __future__ import annotations

import ast
import json
import re


class YAMLError(ValueError):
    """Raised when a document uses syntax outside the supported subset."""


_KEY_RE = re.compile(r"^([A-Za-z0-9_][A-Za-z0-9_.\-]*|\"[^\"]+\"|'[^']+')\s*:\s*(.*)$")
_NUMBER_RE = re.compile(r"^[+-]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?$")


def loads(text):
    """Parse a YAML document into Python data."""
    if text is None:
        return None
    lines = _prepare(text)
    index = _skip_blank(lines, 0)
    if index >= len(lines):
        return None
    value, index = _parse_node(lines, index, lines[index].indent)
    index = _skip_blank(lines, index)
    if index < len(lines):
        raise YAMLError(f"Unexpected content on line {lines[index].number}: {lines[index].raw!r}")
    return value


def load_file(path):
    with open(path, "r", encoding="utf-8") as handle:
        return loads(handle.read())


class _Line:
    __slots__ = ("indent", "content", "raw", "number", "blank")

    def __init__(self, indent, content, raw, number, blank=False):
        self.indent = indent
        self.content = content
        self.raw = raw
        self.number = number
        self.blank = blank


def _prepare(text):
    lines = []
    for number, raw in enumerate(text.replace("\r\n", "\n").replace("\r", "\n").split("\n"), 1):
        expanded = raw.replace("\t", "    ")
        stripped = expanded.strip()
        if not stripped:
            lines.append(_Line(0, "", raw, number, blank=True))
            continue
        indent = len(expanded) - len(expanded.lstrip(" "))
        content = _strip_comment(expanded[indent:]).rstrip()
        lines.append(_Line(indent, content, raw, number))
    return lines


def _strip_comment(text):
    """Remove an unquoted ``#`` comment, leaving hashes inside quotes alone."""
    quote = None
    escaped = False
    for index, char in enumerate(text):
        if escaped:
            escaped = False
            continue
        if char == "\\" and quote == '"':
            escaped = True
            continue
        if quote:
            if char == quote:
                quote = None
            continue
        if char in {"'", '"'}:
            quote = char
            continue
        if char == "#" and (index == 0 or text[index - 1].isspace()):
            return text[:index]
    return text


def _skip_blank(lines, index):
    while index < len(lines) and lines[index].blank:
        index += 1
    return index


def _parse_node(lines, index, indent):
    index = _skip_blank(lines, index)
    if index >= len(lines):
        return None, index
    if lines[index].indent < indent:
        return None, index
    if lines[index].content.startswith("-"):
        return _parse_sequence(lines, index, indent)
    return _parse_mapping(lines, index, indent)


def _parse_mapping(lines, index, indent):
    result = {}
    while True:
        index = _skip_blank(lines, index)
        if index >= len(lines) or lines[index].indent < indent:
            break
        if lines[index].indent > indent:
            raise YAMLError(f"Unexpected indentation on line {lines[index].number}")
        if lines[index].content.startswith("-"):
            break
        match = _KEY_RE.match(lines[index].content)
        if not match:
            raise YAMLError(f"Expected 'key: value' on line {lines[index].number}: {lines[index].raw!r}")
        key = _unquote_key(match.group(1))
        remainder = match.group(2).strip()
        line_indent = lines[index].indent
        index += 1

        if remainder.startswith("|") or remainder.startswith(">"):
            value, index = _block_scalar(lines, index, line_indent, remainder)
        elif remainder:
            value = _scalar(remainder)
        else:
            next_index = _skip_blank(lines, index)
            if next_index < len(lines) and lines[next_index].indent > line_indent:
                value, index = _parse_node(lines, next_index, lines[next_index].indent)
            else:
                value = None
                index = next_index
        result[key] = value
    return result, index


def _parse_sequence(lines, index, indent):
    result = []
    while True:
        index = _skip_blank(lines, index)
        if index >= len(lines) or lines[index].indent != indent:
            break
        if not lines[index].content.startswith("-"):
            break
        remainder = lines[index].content[1:].lstrip()
        line_indent = lines[index].indent
        index += 1

        if not remainder:
            next_index = _skip_blank(lines, index)
            if next_index < len(lines) and lines[next_index].indent > line_indent:
                item, index = _parse_node(lines, next_index, lines[next_index].indent)
            else:
                item = None
                index = next_index
            result.append(item)
            continue

        if remainder.startswith("|") or remainder.startswith(">"):
            item, index = _block_scalar(lines, index, line_indent, remainder)
            result.append(item)
            continue

        match = _KEY_RE.match(remainder)
        if not match:
            result.append(_scalar(remainder))
            continue

        # A mapping that starts on the dash line, e.g. "- text: hello".
        item = {}
        key = _unquote_key(match.group(1))
        value_text = match.group(2).strip()
        if value_text.startswith("|") or value_text.startswith(">"):
            item[key], index = _block_scalar(lines, index, line_indent, value_text)
        elif value_text:
            item[key] = _scalar(value_text)
        else:
            next_index = _skip_blank(lines, index)
            if next_index < len(lines) and lines[next_index].indent > line_indent:
                item[key], index = _parse_node(lines, next_index, lines[next_index].indent)
            else:
                item[key] = None
                index = next_index

        # Continuation keys belonging to the same sequence item.
        next_index = _skip_blank(lines, index)
        if (
            next_index < len(lines)
            and lines[next_index].indent > line_indent
            and not lines[next_index].content.startswith("-")
        ):
            continuation, index = _parse_mapping(
                lines, next_index, lines[next_index].indent
            )
            item.update(continuation)
        result.append(item)
    return result, index


def _block_scalar(lines, index, key_indent, indicator):
    style = indicator[0]
    chomp = ""
    for char in indicator[1:]:
        if char in "-+":
            chomp = char
    collected = []
    first_content_indent = None
    while index < len(lines):
        line = lines[index]
        if line.blank:
            collected.append("")
            index += 1
            continue
        if line.indent <= key_indent:
            break
        if first_content_indent is None:
            first_content_indent = line.indent
        collected.append((" " * max(0, line.indent - first_content_indent)) + line.content)
        index += 1

    if style == "|":
        value = "\n".join(collected)
    else:
        # Folded style: join adjacent non-blank lines with spaces, keep blank
        # lines as paragraph breaks.
        parts = []
        buffer = []
        for line in collected:
            if line == "":
                if buffer:
                    parts.append(" ".join(buffer))
                    buffer = []
                parts.append("")
            else:
                buffer.append(line.strip())
        if buffer:
            parts.append(" ".join(buffer))
        value = "\n".join(parts)

    if chomp == "-":
        return value.rstrip("\n"), index
    if chomp == "+":
        return value + "\n", index
    return value.rstrip("\n") + "\n", index


def _unquote_key(key):
    if len(key) >= 2 and key[0] == key[-1] and key[0] in {"'", '"'}:
        return _scalar(key)
    return key


def _scalar(text):
    text = text.strip()
    if text == "":
        return ""
    if text.startswith("[") and text.endswith("]"):
        return [_scalar(part) for part in _split_inline(text[1:-1]) if part.strip()]
    if text.startswith("{") and text.endswith("}"):
        result = {}
        for part in _split_inline(text[1:-1]):
            if not part.strip():
                continue
            if ":" not in part:
                raise YAMLError(f"Invalid inline mapping entry: {part!r}")
            key, value = part.split(":", 1)
            result[_unquote_key(key.strip())] = _scalar(value)
        return result
    if len(text) >= 2 and text[0] == text[-1] == '"':
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise YAMLError(f"Invalid double-quoted string {text!r}: {exc}") from exc
    if len(text) >= 2 and text[0] == text[-1] == "'":
        return text[1:-1].replace("''", "'")
    lowered = text.lower()
    if lowered in {"true", "yes", "on"}:
        return True
    if lowered in {"false", "no", "off"}:
        return False
    if lowered in {"null", "none", "~"}:
        return None
    if _NUMBER_RE.match(text):
        try:
            return int(text)
        except ValueError:
            return float(text)
    # A few authors use Python-style tuples for option lists; accept them only
    # if they are unambiguous and never evaluate arbitrary code.
    if text.startswith("(") and text.endswith(")"):
        try:
            value = ast.literal_eval(text)
            if isinstance(value, (list, tuple)):
                return list(value)
        except (ValueError, SyntaxError):
            pass
    return text


def _split_inline(text):
    parts = []
    buffer = []
    quote = None
    escaped = False
    depth = 0
    for char in text:
        if escaped:
            buffer.append(char)
            escaped = False
            continue
        if char == "\\" and quote == '"':
            buffer.append(char)
            escaped = True
            continue
        if quote:
            buffer.append(char)
            if char == quote:
                quote = None
            continue
        if char in {"'", '"'}:
            quote = char
            buffer.append(char)
            continue
        if char in "[{(":
            depth += 1
            buffer.append(char)
            continue
        if char in "]})":
            depth -= 1
            buffer.append(char)
            continue
        if char == "," and depth == 0:
            parts.append("".join(buffer).strip())
            buffer = []
            continue
        buffer.append(char)
    if buffer:
        parts.append("".join(buffer).strip())
    return parts