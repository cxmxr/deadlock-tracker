"""Turn Steam BBCode or forum HTML into a flat list of lines.

Valve's notes look like::

    [ General ]
    - Hero base health reduced by 8%. ...
    -- Doorman Door Recall no longer grants a charge
    [ Items ]
    - Healbane: Stacks now diminish 20% more aggressively ...

Each line keeps its section, its bullet depth (number of leading dashes), and
for sub-bullets the index of its parent bullet.
"""
from __future__ import annotations

import hashlib
import html
import re
from dataclasses import asdict, dataclass

_BB_BREAK = re.compile(r"\[/?(?:p|list|olist|h[1-6])\]|\[\*\]|\[br\]", re.I)
_BB_DROP = re.compile(r"\[img\].*?\[/img\]|\[previewyoutube=[^\]]*\].*?\[/previewyoutube\]", re.I | re.S)
_BB_URL = re.compile(r"\[url=[^\]]*\](.*?)\[/url\]", re.I | re.S)
_BB_TAG = re.compile(r"\[/?(?:b|i|u|s|strike|spoiler|noparse|quote|code|url|table|tr|td|th|hr)(?:=[^\]]*)?\]", re.I)

_HTML_BREAK = re.compile(r"<br\s*/?>|</p>|<p[^>]*>|</li>|<li[^>]*>|</?div[^>]*>|</h[1-6]>", re.I)
_HTML_DROP = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.I | re.S)
_HTML_TAG = re.compile(r"<[^>]+>")

_HEADER = re.compile(r"^\[\s*([^\[\]]{1,60}?)\s*\]$")
_BULLET = re.compile(r"^(-+|•|\*)\s*(.*)$")


@dataclass(frozen=True)
class Line:
    index: int
    section: str  # "" before the first header
    depth: int  # 0 = plain text, 1 = "- ", 2 = "-- ", ...
    text: str
    parent: int | None = None  # index of the enclosing bullet, for depth >= 2

    @property
    def is_bullet(self) -> bool:
        return self.depth > 0

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Line":
        return cls(**d)


def _raw_lines(body: str, fmt: str) -> list[str]:
    if fmt == "bbcode":
        t = _BB_DROP.sub("", body)
        t = _BB_URL.sub(r"\1", t)
        t = _BB_BREAK.sub("\n", t)
        t = _BB_TAG.sub("", t)
        t = html.unescape(t)
    elif fmt == "html":
        t = _HTML_DROP.sub("", body)
        t = _HTML_BREAK.sub("\n", t)
        t = _HTML_TAG.sub("", t)
        t = html.unescape(t)
    else:
        raise ValueError(f"unknown body format {fmt!r}")
    # Valve escapes the section brackets: "\[ General ]".
    t = t.replace("\\[", "[").replace("\\]", "]").replace(" ", " ")
    return [re.sub(r"\s+", " ", ln).strip() for ln in t.splitlines()]


def to_lines(body: str, fmt: str) -> list[Line]:
    out: list[Line] = []
    section = ""
    parents: dict[int, int] = {}
    for raw in _raw_lines(body, fmt):
        if not raw:
            continue
        m = _HEADER.match(raw)
        if m:
            section = m.group(1).strip()
            parents.clear()
            continue
        b = _BULLET.match(raw)
        if b and b.group(2):
            marker = b.group(1)
            depth = len(marker) if marker.startswith("-") else 1
            text = b.group(2).strip()
        else:
            depth, text = 0, raw
        parent = None
        if depth >= 2:
            parent = next((parents[d] for d in range(depth - 1, 0, -1) if d in parents), None)
        idx = len(out)
        out.append(Line(idx, section, depth, text, parent))
        if depth:
            parents[depth] = idx
            for d in [d for d in parents if d > depth]:
                del parents[d]
    return out


def content_hash(lines: list[Line]) -> str:
    joined = "\n".join(f"{ln.section}|{ln.depth}|{ln.text}" for ln in lines)
    return hashlib.sha256(joined.encode()).hexdigest()[:16]
