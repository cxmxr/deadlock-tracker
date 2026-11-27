"""Build one patch's change report: labelled lines, verdicts, game-data check."""
from __future__ import annotations

from collections import Counter
from datetime import datetime
from typing import Any

from ..gamedata.catalog import Catalog
from ..gamedata.diff import GameDiff
from .classify import Change, Verdict, apply_overrides, classify_patch, verdicts
from .parse import parse_patch
from .reconcile import reconcile
from .registry import PatchRecord


def classify_record(rec: PatchRecord, cat: Catalog) -> list[Change]:
    return classify_patch(parse_patch(rec.id, rec.lines, cat))


def build_report(
    patch: PatchRecord,
    role: str,
    hotfixes: list[PatchRecord],
    cat: Catalog,
    gd: GameDiff | None,
    label_overrides: list,
    now: datetime,
) -> dict[str, Any]:
    changes = classify_record(patch, cat)
    for h in hotfixes:
        for c in classify_record(h, cat):
            c.hotfix_of = h.id
            changes.append(c)
    n_over = apply_overrides(changes, label_overrides)

    normal = [c for c in changes if c.mode == "normal"]
    vd: dict[str, Verdict] = verdicts(changes)
    rec = reconcile(changes, gd) if gd else None
    if rec:
        for u in rec.unlisted:
            owner = u.hero if u.kind in ("ability", "weapon") else u.name
            kind = "item" if u.kind == "item" else "hero"
            v = vd.get(owner) or Verdict(kind, owner, "unlisted change", {})
            for ch in u.changes:
                v.silent[ch["label_guess"]] = v.silent.get(ch["label_guess"], 0) + 1
            vd[owner] = v

    def tally(kind: str) -> dict[str, int]:
        return dict(Counter(v.verdict for v in vd.values() if v.subject_kind == kind))

    return {
        "patch_id": patch.id,
        "title": patch.title,
        "role": role,
        "hotfixes": [h.id for h in hotfixes],
        "from_version": gd.from_version if gd else None,
        "to_version": gd.to_version if gd else None,
        "catalog_version": cat.client_version,
        "generated_at": now.isoformat(),
        "overrides_applied": n_over,
        "summary": {
            "lines": len(changes),
            "labels": dict(Counter(c.label for c in normal)),
            "labels_by_subject": {k: dict(Counter(c.label for c in normal if c.subject_kind == k))
                                  for k in ("hero", "item", "general")},
            "heroes": tally("hero"),
            "items": tally("item"),
            "street_brawl_lines": sum(1 for c in changes if c.mode == "street_brawl"),
            "unlisted_entities": len(rec.unlisted) if rec else None,
            "confirmed_lines": f"{rec.confirmed_lines}/{rec.numeric_lines}" if rec else None,
            "unresolved_subjects": sorted({c.unresolved for c in changes if c.unresolved}),
        },
        "verdicts": {k: v.to_dict() for k, v in sorted(vd.items())},
        "street_brawl_verdicts": {k: v.to_dict() for k, v in sorted(verdicts(changes, "street_brawl").items())},
        "changes": [c.to_dict() for c in changes],
        "game_diff": gd.to_dict() if gd else None,
        "reconciliation": rec.to_dict() if rec else None,
    }
