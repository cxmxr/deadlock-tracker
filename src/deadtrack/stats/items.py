"""Item stats compared fairly.

A raw item win rate mostly says who was already ahead: late, expensive items
are bought by players with more souls. So each item is compared with the
other items of the same cost, bought at the same net worth:

    vs_tier = sum over net-worth buckets b of
              games(item, b) * (win_rate(item, b) - win_rate(all same-cost items, b))
              / games(item)

then shrunk toward 0 for small samples. Buy rate is the share of player-games
in which the item was bought.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass
from typing import Any

from .scoring import TierRules, blend, ranks, std_error, tier_for

TIER_COST = {1: 800, 2: 1600, 3: 3200, 4: 6400, 5: 9999}


@dataclass
class ItemInfo:
    id: int
    name: str
    cost: int
    slot: str | None


@dataclass
class ItemRow:
    item_id: int
    name: str
    cost: int
    slot: str | None
    games: int
    wins: int
    win_rate: float
    vs_tier: float | None  # win-rate points vs same-cost items at the same net worth (fraction)
    vs_tier_shrunk: float | None
    vs_tier_se: float | None
    buy_rate: float
    avg_buy_time_s: float | None
    sell_rate: float | None
    provisional: bool = False
    score_z: float | None = None
    tier: str | None = None
    rank: int | None = None  # within its cost tier

    def to_dict(self) -> dict[str, Any]:
        return {k: (round(v, 5) if isinstance(v, float) else v) for k, v in asdict(self).items()}


def item_rows(doc: dict[str, Any], info: dict[int, ItemInfo], rules: TierRules,
              cost_tiers: tuple[int, ...]) -> list[ItemRow]:
    data = doc["data"]
    player_games = sum(h["matches"] for h in data.get("heroes") or [])
    by_nw: dict[int, dict[int, tuple[int, int]]] = defaultdict(dict)  # item -> bucket -> (wins, games)
    for r in data.get("items_by_networth") or []:
        by_nw[r["item_id"]][r["bucket"]] = (r["wins"], r["matches"])

    # Pooled win rate per (cost, bucket) over all items of that cost.
    pool: dict[tuple[int, int], list[int]] = defaultdict(lambda: [0, 0])
    for iid, buckets in by_nw.items():
        it = info.get(iid)
        if not it or it.cost not in cost_tiers:
            continue
        for b, (w, g) in buckets.items():
            pool[(it.cost, b)][0] += w
            pool[(it.cost, b)][1] += g

    rows = []
    for r in data.get("items") or []:
        it = info.get(r["item_id"])
        if not it or it.cost not in cost_tiers or r["matches"] <= 0:
            continue
        g, w = r["matches"], r["wins"]
        vs, se = _vs_tier(by_nw.get(it.id, {}), pool, it.cost)
        shrunk = vs * g / (g + rules.prior_games) if vs is not None else None
        rows.append(ItemRow(
            item_id=it.id, name=it.name, cost=it.cost, slot=it.slot, games=g, wins=w, win_rate=w / g,
            vs_tier=vs, vs_tier_shrunk=shrunk, vs_tier_se=se,
            buy_rate=g / player_games if player_games else 0.0,
            avg_buy_time_s=r.get("avg_buy_time_s"),
            sell_rate=(r.get("sold") or 0) / g if g else None,
            provisional=g < rules.min_games,
        ))
    for cost in cost_tiers:
        score_items([x for x in rows if x.cost == cost], rules)
    return rows


def _vs_tier(buckets: dict[int, tuple[int, int]], pool: dict, cost: int) -> tuple[float | None, float | None]:
    num = games = 0.0
    var = 0.0
    for b, (w, g) in buckets.items():
        pw, pg = pool.get((cost, b), (0, 0))
        if g <= 0 or pg <= 0:
            continue
        p = w / g
        num += g * (p - pw / pg)
        games += g
        var += g * g * std_error(p, g) ** 2
    if not games:
        return None, None
    return num / games, (var ** 0.5) / games


def score_items(rows: list[ItemRow], rules: TierRules) -> None:
    signals = {"win_rate_vs_tier": [r.vs_tier_shrunk for r in rows], "buy_rate": [r.buy_rate for r in rows]}
    z = blend(signals, rules.weights)
    for r, zz, rk in zip(rows, z, ranks(z)):
        r.score_z, r.tier, r.rank = zz, tier_for(zz, rules.cutoffs), rk
