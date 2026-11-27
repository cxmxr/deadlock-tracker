"""Load overrides.yaml (manual labels, aliases, patch kinds)."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .config import ROOT
from .patches.classify import LABELS, LabelOverride


@dataclass
class Overrides:
    hero_aliases: dict[str, str] = field(default_factory=dict)
    item_aliases: dict[str, str] = field(default_factory=dict)
    labels: list[LabelOverride] = field(default_factory=list)
    kinds: dict[str, str] = field(default_factory=dict)


def load_overrides(path: Path | None = None) -> Overrides:
    path = path or ROOT / "overrides.yaml"
    if not path.exists():
        return Overrides()
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    aliases = raw.get("aliases") or {}
    labels = []
    for x in raw.get("labels") or []:
        o = LabelOverride(str(x["patch"]), str(x["line"]), str(x["label"]), str(x.get("note", "")))
        if o.label not in LABELS:
            raise ValueError(f"overrides.yaml: unknown label {o.label!r} (use one of {', '.join(LABELS)})")
        labels.append(o)
    kinds = {str(k): str(v) for k, v in (raw.get("kinds") or {}).items()}
    for k, v in kinds.items():
        if v not in ("patch", "hotfix"):
            raise ValueError(f"overrides.yaml: kind for {k} must be patch or hotfix, not {v!r}")
    return Overrides(dict(aliases.get("heroes") or {}), dict(aliases.get("items") or {}), labels, kinds)
