"""Split each note line into who it is about and what it says.

    "Celeste: Shining Wonder - T1 move speed slow reduced from -16% to -14%"
     subject=hero Celeste, ability=Shining Wonder, tier=1,
     clause="T1 move speed slow reduced from -16% to -14%"

Sub-bullets ("-- Danny Jettison Fuel now grants a charge") keep their
parent's subject and record the hero they mention.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from ..gamedata.catalog import Catalog, norm
from .text import Line

_PREFIX = re.compile(r"^([^:]{1,40}):\s+(.+)$")
_TIER = re.compile(r"^T([1-5])(?:'s)?\b")
MODE_PREFIXES = {"street brawl": "street_brawl", "sandbox": "sandbox"}
HERO_SECTIONS = {"heroes", "hero"}
ITEM_SECTIONS = {"items", "item"}


@dataclass
class ParsedLine:
    patch_id: str
    index: int
    section: str
    depth: int
    text: str
    subject_kind: str  # "hero", "item" or "general"
    subject: str | None  # canonical hero or item name
    ability: str | None = None
    topic: str | None = None  # general topic prefix, e.g. "Permanent Buffs"
    mode: str = "normal"  # "normal", "street_brawl" or "sandbox"
    tier: int | None = None
    clause: str = ""
    parent: int | None = None
    unresolved: str | None = None  # a subject-like prefix that matched nothing
    mentions: list[str] = field(default_factory=list)  # heroes named in a sub-bullet

    def to_dict(self) -> dict:
        return asdict(self)


def _resolve_ability(cat: Catalog, hero: str, rest: str) -> tuple[str | None, str]:
    if " - " in rest:
        head, tail = rest.split(" - ", 1)
        ab = cat.ability(hero, head)
        if ab:
            return ab, tail
    lead = cat.leading_ability(hero, rest)
    if lead and lead[1]:
        return lead
    return None, rest


def parse_line(patch_id: str, ln: Line, cat: Catalog, parent: ParsedLine | None = None) -> ParsedLine:
    p = ParsedLine(patch_id, ln.index, ln.section, ln.depth, ln.text, "general", None, parent=ln.parent)
    section = ln.section.casefold()
    text = ln.text

    if parent is not None:
        # Sub-bullets belong to their parent line's subject.
        p.subject_kind, p.subject, p.ability = parent.subject_kind, parent.subject, parent.ability
        p.mode, p.topic = parent.mode, parent.topic
        lead = cat.leading_hero(text)
        if lead:
            p.mentions.append(lead[0])
        p.clause = text
        return p

    m = _PREFIX.match(text)
    prefix, rest = (m.group(1).strip(), m.group(2).strip()) if m else (None, text)

    if prefix and norm(prefix) in MODE_PREFIXES:
        p.mode = MODE_PREFIXES[norm(prefix)]
        p.topic = prefix
        text = rest
        m = _PREFIX.match(text)
        prefix, rest = (m.group(1).strip(), m.group(2).strip()) if m else (None, text)
        if prefix is None:
            lead = cat.leading_item(text)
            if lead:
                prefix, rest = lead

    hero = cat.hero(prefix) if prefix else None
    item = None if hero or not prefix else cat.item(prefix)
    if hero:
        p.subject_kind, p.subject = "hero", hero
        p.ability, p.clause = _resolve_ability(cat, hero, rest)
    elif item:
        p.subject_kind, p.subject, p.clause = "item", item, rest
    else:
        p.clause = rest if prefix else text
        if prefix:
            p.topic = p.topic or prefix
            if section in HERO_SECTIONS | ITEM_SECTIONS:
                p.unresolved = prefix
                p.subject_kind = "hero" if section in HERO_SECTIONS else "item"
        elif section in HERO_SECTIONS:
            lead = cat.leading_hero(text)
            if lead:
                p.subject_kind, p.subject = "hero", lead[0]
                p.ability, p.clause = _resolve_ability(cat, lead[0], lead[1])

    t = _TIER.match(p.clause)
    if t:
        p.tier = int(t.group(1))
    return p


def parse_patch(patch_id: str, lines: list[Line], cat: Catalog) -> list[ParsedLine]:
    out: list[ParsedLine] = []
    by_index: dict[int, ParsedLine] = {}
    for ln in lines:
        if not ln.is_bullet:
            continue
        parent = by_index.get(ln.parent) if ln.parent is not None else None
        pl = parse_line(patch_id, ln, cat, parent)
        by_index[ln.index] = pl
        out.append(pl)
    return out
