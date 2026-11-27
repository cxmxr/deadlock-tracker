"""Label each parsed line, then roll lines up into a verdict per hero and item.

Labels: buff, nerf, changed, fix, new, removed, ui.
Anything the rules cannot read with confidence is "changed", never guessed.
General lines (economy, objectives, systems) are not a buff or nerf to any
one hero or item, so they are "changed" too, with the direction recorded.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from typing import Iterable

from .lexicon import polarity
from .parse import ParsedLine

LABELS = ("buff", "nerf", "changed", "fix", "new", "removed", "ui")
GAMEPLAY = {"buff", "nerf", "changed", "new", "removed"}

_PAREN = re.compile(r"\([^()]*\)")
_NUM = re.compile(r"(?<![\w.])([+\-−]?)(\d+(?:\.\d+)?)")
_FIX = re.compile(r"^(?:T[1-5]'?s?\s+)?(fixed|fixes|fix|applied (?:similar )?fix(?:es)?)\b", re.I)
_UI = re.compile(
    r"\b(tooltips?|indicators?|hud|highlighted|outline|icons?|graphs?|panel|ui|visual updates?|countdown"
    r"|shows?|shown|hovering|sees which|numbers next to)\b",
    re.I,
)
_NEW = re.compile(r"^(?:added (?:a )?)?new (hero|item|ability)\b", re.I)
_REMOVED = re.compile(r"\bremoved from the (?:game|shop)\b", re.I)
_REWRITE = re.compile(r"\bchanged from\b|\bswapped\b|\brework(?:ed)?\b|\bredesigned\b", re.I)
_VERB = re.compile(r"\b(increased|increases|raised|improved|reduced|reduces|decreased|lowered)\b", re.I)
_UP = {"increased", "increases", "raised", "improved"}
_BY_PCT = re.compile(r"^\s*(?:for all heroes\s+)?by\s+~?\+?(\d+(?:\.\d+)?)%")
_LESS_MORE = re.compile(r"\b(?:\d+(?:\.\d+)?%?\s+)?(less|more)\s+([a-z]+(?:\s[a-z]+)?)", re.I)
_ADDS = re.compile(r"^(?:\S+\s+){0,2}?(?:now also|now does|now has|can now)\b", re.I)
_NO_LONGER = re.compile(r"\bno longer\b|\bcan no longer\b", re.I)


@dataclass
class Change:
    patch_id: str
    index: int
    section: str
    text: str
    subject_kind: str
    subject: str | None
    ability: str | None
    tier: int | None
    mode: str
    topic: str | None
    label: str
    confidence: str  # "high", "medium", "low" or "manual"
    reason: str
    direction: int | None = None  # +1 value went up, -1 down, None unknown/mixed
    polarity: int | None = None  # +1 higher helps, -1 lower helps
    old: list[float] = field(default_factory=list)
    new: list[float] = field(default_factory=list)
    delta_pct: float | None = None  # "reduced by 20%" -> -20.0
    parent: int | None = None
    mentions: list[str] = field(default_factory=list)
    unresolved: str | None = None
    hotfix_of: str | None = None  # set when the line came from a folded hotfix

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Change":
        return cls(**d)


def numbers(s: str) -> list[float]:
    out = []
    for sign, num in _NUM.findall(s):
        v = float(num)
        out.append(-v if sign in ("-", "−") else v)
    return out


def from_to(clause: str) -> tuple[list[float], list[float]] | None:
    """Numbers before and after the 'to' in '... from X to Y'."""
    m = re.search(r"\bfrom\b", clause, re.I)
    if not m:
        arrow = re.search(r"([+\-−]?\d+(?:\.\d+)?)\S*\s*(?:->|→|=>)\s*([+\-−]?\d+(?:\.\d+)?)", clause)
        if arrow:
            return numbers(arrow.group(1)), numbers(arrow.group(2))
        return None
    after = clause[m.end():]
    for t in re.finditer(r"\bto\b", after, re.I):
        old, new = numbers(after[: t.start()]), numbers(after[t.end():])
        if old and new:
            return old, new
    return None


def pair_direction(old: list[float], new: list[float]) -> tuple[int | None, bool]:
    """(+1/-1/None, all-negative). Negative values are modifiers or debuffs
    ("-32% slow"), so their size is compared, not their signed value."""
    if len(old) == len(new):
        pairs = list(zip(old, new))
    elif len(new) == 1:
        pairs = [(a, new[0]) for a in old]
    elif len(old) == 1:
        pairs = [(old[0], b) for b in new]
    else:
        pairs = list(zip(old, new))
    dirs, all_neg = set(), True
    for a, b in pairs:
        neg = a <= 0 and b <= 0 and (a < 0 or b < 0)
        all_neg &= neg
        d = (abs(b) > abs(a)) - (abs(b) < abs(a)) if neg else (b > a) - (b < a)
        if d:
            dirs.add(d)
    if len(dirs) != 1:
        return None, all_neg
    return dirs.pop(), all_neg


def _label_from(direction: int, pol: int) -> str:
    return "buff" if direction * pol > 0 else "nerf"


def classify_line(p: ParsedLine, parent: Change | None = None) -> Change:
    c = Change(p.patch_id, p.index, p.section, p.text, p.subject_kind, p.subject, p.ability, p.tier,
               p.mode, p.topic, "changed", "low", "no rule matched", parent=p.parent,
               mentions=list(p.mentions), unresolved=p.unresolved)
    clause = p.clause
    main = _PAREN.sub(" ", clause).strip()

    def done(label: str, conf: str, reason: str) -> Change:
        c.label, c.confidence, c.reason = label, conf, reason
        return c

    if parent is not None and parent.label in ("fix", "ui"):
        return done(parent.label, parent.confidence, f"inherits parent line ({parent.label})")
    if _FIX.match(clause) or _FIX.match(p.text):
        return done("fix", "high", "starts with 'Fixed'")
    if p.mode == "sandbox":
        return done("ui", "high", "Sandbox tooling")
    if _NEW.search(main):
        return done("new", "high", "announces something new")
    if _REMOVED.search(main):
        return done("removed", "high", "removed from the game")
    if _UI.search(main) and not _VERB.search(main):
        return done("ui", "medium", f"interface wording ({_UI.search(main).group(0)})")
    if _REWRITE.search(clause):
        return done("changed", "medium", "rewritten or swapped, not a simple up/down")

    general = p.subject_kind == "general"

    def verdict(direction: int | None, pol: int | None, conf: str, why: str) -> Change:
        c.direction, c.polarity = direction, pol
        if direction is None:
            return done("changed", "low", why + "; direction unclear")
        if pol is None:
            return done("changed", "low", why + "; no rule for which direction helps")
        if general:
            return done("changed", conf, why + "; general change, not one hero or item")
        return done(_label_from(direction, pol), conf, why)

    ft = from_to(main)
    if ft:
        c.old, c.new = ft
        d, neg = pair_direction(*ft)
        if neg:
            pol = -1 if re.search(r"penalt|self", main, re.I) else +1
            return verdict(d, pol, "high", f"negative modifier {ft[0]} -> {ft[1]}: size compared")
        pol, word = polarity(main)
        return verdict(d, pol, "high", f"{ft[0]} -> {ft[1]}; '{word}' {'higher' if pol == 1 else 'lower'} is better"
                       if pol else f"{ft[0]} -> {ft[1]}")

    v = _VERB.search(main)
    if v and _NO_LONGER.search(main):
        # "No longer does reduced damage": the verb is negated, so do not trust it.
        return done("changed", "low", "'no longer' negates the change; direction unclear")
    if v:
        d = +1 if v.group(1).lower() in _UP else -1
        by = _BY_PCT.search(main[v.end():])
        if by:
            c.delta_pct = d * float(by.group(1))
        pol, word = polarity(main)
        return verdict(d, pol, "medium", f"'{v.group(1)}'" + (f"; '{word}' {'higher' if pol == 1 else 'lower'} is better" if pol else ""))

    lm = _LESS_MORE.search(main)
    if lm:
        pol, word = polarity(lm.group(2))
        if pol is not None:
            d = +1 if lm.group(1).lower() == "more" else -1
            return verdict(d, pol, "medium", f"'{lm.group(1)} {lm.group(2)}'")

    if _ADDS.search(main) and not _NO_LONGER.search(main):
        if general:
            return done("changed", "low", "adds an effect; general change")
        return done("buff", "medium", "adds an effect ('now also' / 'can now')")
    if _NO_LONGER.search(main):
        return done("changed", "low", "'no longer': removes an effect, direction unclear")
    return c


@dataclass
class LabelOverride:
    patch: str
    line: str  # start of the line text
    label: str
    note: str = ""


def apply_overrides(changes: Iterable[Change], overrides: Iterable[LabelOverride]) -> int:
    n = 0
    ovs = list(overrides)
    for c in changes:
        for o in ovs:
            if o.patch == c.patch_id and c.text.startswith(o.line):
                if o.label not in LABELS:
                    raise ValueError(f"override label {o.label!r} for {o.line!r}")
                c.label, c.confidence, c.reason = o.label, "manual", o.note or "manual override"
                n += 1
    return n


def classify_patch(parsed: list[ParsedLine]) -> list[Change]:
    out: list[Change] = []
    by_index: dict[int, Change] = {}
    for p in parsed:
        parent = by_index.get(p.parent) if p.parent is not None else None
        c = classify_line(p, parent)
        by_index[p.index] = c
        out.append(c)
    return out


# -- verdicts ------------------------------------------------------------------
# An ability counts as reworked when it has many gameplay lines and several of
# them are changes the rules cannot score (Apollo's Riposte on 11-26: 10 lines,
# 7 unscored). Three vague lines on one ability are not a rework.
REWORK_MIN_LINES = 5
REWORK_MIN_CHANGED = 3


@dataclass
class Verdict:
    subject_kind: str
    subject: str
    verdict: str  # "buffed", "nerfed", "mixed", "reworked", "changed", "fixes only", "unchanged"
    counts: dict[str, int]
    reworked_abilities: list[str] = field(default_factory=list)
    silent: dict[str, int] = field(default_factory=dict)  # labels of unlisted game-data changes

    def to_dict(self) -> dict:
        return asdict(self)


def verdict_for(counts: Counter, reworked: list[str]) -> str:
    b, n = counts.get("buff", 0), counts.get("nerf", 0)
    if reworked or counts.get("new", 0):
        return "reworked"
    if b and n:
        return "mixed"
    if b:
        return "buffed"
    if n:
        return "nerfed"
    if counts.get("changed", 0) or counts.get("removed", 0):
        return "changed"
    if counts.get("fix", 0):
        return "fixes only"
    if counts.get("ui", 0):
        return "interface only"
    return "unchanged"


def verdicts(changes: Iterable[Change], mode: str = "normal") -> dict[str, Verdict]:
    """One verdict per hero and item mentioned in normal-mode lines."""
    groups: dict[tuple[str, str], list[Change]] = {}
    for c in changes:
        if c.subject and c.subject_kind in ("hero", "item") and c.mode == mode:
            groups.setdefault((c.subject_kind, c.subject), []).append(c)
    out = {}
    for (kind, subj), cs in sorted(groups.items()):
        counts = Counter(c.label for c in cs)
        gameplay = Counter(c.ability for c in cs if c.ability and c.label in ("buff", "nerf", "changed"))
        unscored = Counter(c.ability for c in cs if c.ability and c.label == "changed")
        reworked = sorted(a for a in gameplay
                          if gameplay[a] >= REWORK_MIN_LINES and unscored[a] >= REWORK_MIN_CHANGED)
        out[subj] = Verdict(kind, subj, verdict_for(counts, reworked), dict(counts), reworked)
    return out


def balance_line_count(changes: Iterable[Change]) -> int:
    """Gameplay lines (not fixes or UI): decides patch vs hotfix."""
    return sum(1 for c in changes if c.label in GAMEPLAY)
