"""Check the notes against the game data, and find what the notes left out.

- **Confirmed:** a note line with numbers ("from 27s to 28s") whose old and
  new values appear in the game-data change for the same hero or item. The
  share of such lines also confirms the patch was matched to the right build.
- **Unlisted (silent) change:** a hero, ability, weapon or item whose values
  changed although no note line mentions it.
- **Unmatched value:** a changed value on something the notes do mention,
  which no note line's numbers explain. Often a note worded as "by 8%", so
  these are reported for review, not posted as silent changes.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from ..gamedata.diff import EntityDiff, GameDiff, ValueChange
from .classify import Change

REL_TOL = 0.011


def _close(a: float | None, b: float | None) -> bool:
    if a is None or b is None:
        return False
    if a == b:
        return True
    for x in (b, b * 100, b / 100):  # notes may print a fraction as a percent
        if abs(abs(a) - abs(x)) <= REL_TOL * max(abs(a), abs(x), 1e-9):
            return True
    return False


PCT_TOL = 1.5  # percentage points: "reduced by ~10%" is approximate


def _pair_matches(c: Change, v: ValueChange) -> bool:
    a, b = v.old_num, v.new_num
    if a is None or b is None:
        return False
    if c.old and c.new:
        return any(_close(o, a) for o in c.old) and any(_close(n, b) for n in c.new)
    if c.delta_pct is not None and a != 0:
        # Compare sizes, so "-32% slow" weakening to "-28%" reads as a reduction.
        return abs((abs(b) / abs(a) - 1) * 100 - c.delta_pct) <= PCT_TOL
    return False


def _numeric(c: Change) -> bool:
    return bool(c.old and c.new) or c.delta_pct is not None


@dataclass
class Unlisted:
    kind: str
    name: str
    hero: str | None
    changes: list[dict]  # {"label", "old", "new", "mode", "label_guess"}
    verdict: str  # buffed / nerfed / mixed / changed (from game-data labels)


@dataclass
class Reconciliation:
    numeric_lines: int = 0
    confirmed_lines: int = 0
    unconfirmed: list[dict] = field(default_factory=list)  # note lines with no matching value
    unlisted: list[Unlisted] = field(default_factory=list)
    unmatched_values: list[dict] = field(default_factory=list)

    @property
    def confirmed_share(self) -> float | None:
        return self.confirmed_lines / self.numeric_lines if self.numeric_lines else None

    def to_dict(self) -> dict:
        d = asdict(self)
        d["confirmed_share"] = self.confirmed_share
        return d


def _owner(e: EntityDiff) -> str:
    return e.hero if e.kind in ("ability", "weapon") else e.name


def _game_verdict(changes: list[ValueChange]) -> str:
    labels = {c.label_guess for c in changes}
    if labels == {"buff"}:
        return "buffed"
    if labels == {"nerf"}:
        return "nerfed"
    if "buff" in labels and "nerf" in labels:
        return "mixed"
    return "changed"


def reconcile(changes: list[Change], gd: GameDiff) -> Reconciliation:
    rec = Reconciliation()
    by_subject: dict[str, list[EntityDiff]] = {}
    for e in gd.entities:
        by_subject.setdefault(_owner(e), []).append(e)

    mentioned_subjects = {c.subject for c in changes if c.subject} | {m for c in changes for m in c.mentions}
    mentioned_abilities = {(c.subject, c.ability) for c in changes if c.ability}
    explained: set[int] = set()

    for c in changes:
        if c.subject_kind not in ("hero", "item") or not _numeric(c) or c.label in ("fix", "ui"):
            continue
        rec.numeric_lines += 1
        hit = False
        for e in by_subject.get(c.subject or "", []):
            for v in e.changes:
                if _pair_matches(c, v):
                    explained.add(id(v))
                    hit = True
        if hit:
            rec.confirmed_lines += 1
        else:
            rec.unconfirmed.append({"index": c.index, "text": c.text})

    for e in gd.entities:
        owner = _owner(e)
        # Unlisted: the hero or item is never mentioned, or an ability changed
        # that the notes never name (notes always name the ability they touch).
        if owner not in mentioned_subjects or (e.kind == "ability" and (owner, e.name) not in mentioned_abilities):
            rec.unlisted.append(Unlisted(e.kind, e.name, e.hero,
                                         [{"label": v.label, "old": v.old, "new": v.new, "mode": v.mode,
                                           "label_guess": v.label_guess} for v in e.changes],
                                         _game_verdict(e.changes)))
            continue
        for v in e.changes:
            if id(v) not in explained:
                rec.unmatched_values.append({"kind": e.kind, "name": e.name, "hero": e.hero, "label": v.label,
                                             "old": v.old, "new": v.new, "mode": v.mode})
    return rec
