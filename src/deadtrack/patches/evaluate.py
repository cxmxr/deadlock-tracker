"""Measure the classifier against hand labels (tests/fixtures/gold_labels.txt)."""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .classify import Change

CODE = {"B": "buff", "N": "nerf", "C": "changed", "F": "fix", "U": "ui"}
_ROW = re.compile(r"^(\d{2}-\d{2})#(\d{3})(?:-(\d{3}))?\s+([BNCFU])\s*$")


def load_gold(path: Path, year: int = 2026) -> dict[tuple[str, int], str]:
    gold: dict[tuple[str, int], str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 2)
        s = raw.strip()
        if not s or s.startswith("#"):
            continue
        m = _ROW.match(s)
        if not m:
            raise ValueError(f"bad gold row: {raw!r}")
        md, a, b, code = m.groups()
        for i in range(int(a), int(b or a) + 1):
            gold[(f"{year}-{md}", i)] = CODE[code]
    return gold


@dataclass
class Score:
    labelled_bn: int = 0  # lines the classifier called buff or nerf
    correct_bn: int = 0
    gold_bn: int = 0  # lines the hand labels call buff or nerf
    gold_bn_left_changed: int = 0
    gold_bn_other: int = 0  # gold buff/nerf the classifier put in fix/ui
    wrong: list[tuple[str, int, str, str, str]] = field(default_factory=list)
    missed: list[tuple[str, int, str, str]] = field(default_factory=list)
    confusion: Counter = field(default_factory=Counter)

    @property
    def precision(self) -> float:
        return self.correct_bn / self.labelled_bn if self.labelled_bn else 1.0

    @property
    def coverage(self) -> float:
        """Share of true buffs/nerfs the classifier labelled (correctly or not)."""
        return 1 - (self.gold_bn_left_changed + self.gold_bn_other) / self.gold_bn if self.gold_bn else 1.0


def score(changes: list[Change], gold: dict[tuple[str, int], str]) -> Score:
    s = Score()
    for c in changes:
        g = gold.get((c.patch_id, c.index))
        if g is None:
            continue
        s.confusion[(g, c.label)] += 1
        if c.label in ("buff", "nerf"):
            s.labelled_bn += 1
            if c.label == g:
                s.correct_bn += 1
            else:
                s.wrong.append((c.patch_id, c.index, g, c.label, c.text))
        if g in ("buff", "nerf"):
            s.gold_bn += 1
            if c.label == "changed":
                s.gold_bn_left_changed += 1
                s.missed.append((c.patch_id, c.index, g, c.text))
            elif c.label not in ("buff", "nerf"):
                s.gold_bn_other += 1
                s.missed.append((c.patch_id, c.index, g, c.text))
    return s
