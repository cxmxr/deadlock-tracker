"""Shared math: shrunk win rates, standard errors, z-scores, tiers, movement.

Nothing here knows about Deadlock; heroes.py and items.py feed it numbers.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Sequence

import yaml

from ..config import ROOT

TIERS = ("S", "A", "B", "C", "D")


@dataclass(frozen=True)
class TierRules:
    prior_games: float
    weights: dict[str, float]
    cutoffs: dict[str, float]
    min_games: int


@dataclass(frozen=True)
class TierConfig:
    heroes: TierRules
    items: TierRules
    item_cost_tiers: tuple[int, ...]
    movement_z: float
    movement_min_points: float
    disagree_steps: int
    matchup_min_games: int = 500
    matchup_prior_games: float = 300
    matchup_show: int = 3


def _rules(d: dict) -> TierRules:
    cut = {k: float(v) for k, v in d["tier_cutoffs"].items()}
    if list(cut) != ["S", "A", "B", "C"] or not all(a > b for a, b in zip(cut.values(), list(cut.values())[1:])):
        raise ValueError("tier_cutoffs must be S > A > B > C, in that order")
    w = {k: float(v) for k, v in d["weights"].items()}
    if any(v < 0 for v in w.values()) or not sum(w.values()):
        raise ValueError("weights must be non-negative and not all zero")
    return TierRules(float(d["prior_games"]), w, cut, int(d["min_games"]))


def load_tier_config(path: Path | None = None) -> TierConfig:
    raw = yaml.safe_load((path or ROOT / "tiers.yaml").read_text(encoding="utf-8"))
    mu = raw.get("matchups") or {}
    return TierConfig(
        _rules(raw["heroes"]),
        _rules(raw["items"]),
        tuple(int(x) for x in raw["items"]["cost_tiers"]),
        float(raw["movement"]["z"]),
        float(raw["movement"]["min_points"]),
        int(raw["brackets"]["disagree_steps"]),
        int(mu.get("min_games", 500)),
        float(mu.get("prior_games", 300)),
        int(mu.get("show", 3)),
    )


def shrunk_rate(wins: float, games: float, prior_games: float, center: float = 0.5) -> float:
    """Win rate pulled toward ``center`` as if ``prior_games`` extra games were played at it."""
    return (wins + prior_games * center) / (games + prior_games) if games + prior_games else center


def std_error(p: float, n: float) -> float:
    return math.sqrt(max(p * (1 - p), 1e-12) / n) if n > 0 else math.inf


def zscores(values: Sequence[float | None]) -> list[float | None]:
    xs = [v for v in values if v is not None]
    if len(xs) < 2:
        return [0.0 if v is not None else None for v in values]
    mean = sum(xs) / len(xs)
    sd = math.sqrt(sum((x - mean) ** 2 for x in xs) / (len(xs) - 1))
    return [None if v is None else (0.0 if sd == 0 else (v - mean) / sd) for v in values]


def blend(signals: dict[str, Sequence[float | None]], weights: dict[str, float]) -> list[float | None]:
    """Weighted sum of per-signal z-scores, re-standardised so tier cutoffs mean the same thing."""
    names = [k for k in weights if weights[k] > 0]
    n = len(next(iter(signals.values())))
    z = {k: zscores(signals[k]) for k in names}
    raw: list[float | None] = []
    for i in range(n):
        parts = [(weights[k], z[k][i]) for k in names if z[k][i] is not None]
        raw.append(sum(w * v for w, v in parts) / sum(w for w, _ in parts) if parts else None)
    return zscores(raw)


def tier_for(z: float | None, cutoffs: dict[str, float]) -> str | None:
    if z is None:
        return None
    for t in ("S", "A", "B", "C"):
        if z >= cutoffs[t]:
            return t
    return "D"


def tier_steps(a: str | None, b: str | None) -> int | None:
    """Positive when ``b`` is a better tier than ``a``."""
    if a is None or b is None:
        return None
    return TIERS.index(a) - TIERS.index(b)


@dataclass
class Movement:
    diff_points: float  # current minus baseline, percentage points
    z: float
    real: bool  # beyond sampling noise
    direction: str  # "up", "down" or "flat"

    def to_dict(self) -> dict:
        return {"diff_points": round(self.diff_points, 2), "z": round(self.z, 2), "real": self.real,
                "direction": self.direction}


def movement(p_new: float, n_new: float, p_old: float, n_old: float, z_crit: float, min_points: float) -> Movement:
    diff = (p_new - p_old) * 100
    se = math.sqrt(std_error(p_new, n_new) ** 2 + std_error(p_old, n_old) ** 2) * 100
    z = diff / se if se and math.isfinite(se) else 0.0
    real = abs(z) >= z_crit and abs(diff) >= min_points
    return Movement(diff, z, real, ("up" if diff > 0 else "down") if real else "flat")


def safe_div(a: float, b: float) -> float | None:
    return a / b if b else None


def rounded(d: dict, nd: int = 4) -> dict:
    return {k: (round(v, nd) if isinstance(v, float) else v) for k, v in d.items()}


def ranks(values: Iterable[float | None], reverse: bool = True) -> list[int | None]:
    vals = list(values)
    order = sorted((v, i) for i, v in enumerate(vals) if v is not None)
    if reverse:
        order.reverse()
    out: list[int | None] = [None] * len(vals)
    for r, (_, i) in enumerate(order, start=1):
        out[i] = r
    return out
