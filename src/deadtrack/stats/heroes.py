"""Hero win, pick and ban rates for one window and bracket, and their tiers.

- win rate: wins / games, also shown shrunk toward 50% for small samples;
- pick rate: share of matches the hero was in (each match has 12 heroes);
- ban rate: share of matches (with ban data) where the hero was banned;
- presence: pick + ban rate.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from .scoring import TierRules, blend, ranks, safe_div, shrunk_rate, std_error, tier_for

PLAYERS_PER_MATCH = 12


@dataclass
class HeroRow:
    hero_id: int
    name: str
    games: int
    wins: int
    win_rate: float
    win_rate_shrunk: float
    std_error: float
    pick_rate: float
    ban_rate: float | None
    presence: float
    kda: float | None
    kills: float | None
    deaths: float | None
    assists: float | None
    net_worth: float | None  # per game
    player_damage: float | None  # per game
    provisional: bool = False
    score_z: float | None = None
    tier: str | None = None
    rank: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {k: (round(v, 5) if isinstance(v, float) else v) for k, v in asdict(self).items()}


def hero_rows(doc: dict[str, Any], names: dict[int, str], rules: TierRules) -> list[HeroRow]:
    data = doc["data"]
    heroes = [h for h in data.get("heroes") or [] if h["matches"] > 0]
    total = sum(h["matches"] for h in heroes)
    n_matches = total / PLAYERS_PER_MATCH if total else 0
    bans = {b["hero_id"]: b for b in data.get("bans") or []}
    ban_matches = max((b["matches"] for b in bans.values()), default=0)
    rows = []
    for h in heroes:
        g, w = h["matches"], h["wins"]
        wr = w / g
        b = bans.get(h["hero_id"])
        ban_rate = b["bans"] / ban_matches if b and ban_matches else (0.0 if ban_matches else None)
        pick = g / n_matches if n_matches else 0.0
        d = h.get("total_deaths") or 0
        rows.append(HeroRow(
            hero_id=h["hero_id"], name=names.get(h["hero_id"], f"hero {h['hero_id']}"),
            games=g, wins=w, win_rate=wr, win_rate_shrunk=shrunk_rate(w, g, rules.prior_games),
            std_error=std_error(wr, g), pick_rate=pick, ban_rate=ban_rate,
            presence=min(1.0, pick + (ban_rate or 0.0)),
            kda=safe_div((h.get("total_kills") or 0) + (h.get("total_assists") or 0), d) if d else None,
            kills=safe_div(h.get("total_kills") or 0, g), deaths=safe_div(d, g),
            assists=safe_div(h.get("total_assists") or 0, g),
            net_worth=safe_div(h.get("total_net_worth") or 0, g),
            player_damage=safe_div(h.get("total_player_damage") or 0, g),
            provisional=g < rules.min_games,
        ))
    score_heroes(rows, rules)
    return rows


def score_heroes(rows: list[HeroRow], rules: TierRules) -> None:
    signals = {"win_rate": [r.win_rate_shrunk for r in rows], "presence": [r.presence for r in rows]}
    z = blend(signals, rules.weights)
    for r, zz, rk in zip(rows, z, ranks(z)):
        r.score_z, r.tier, r.rank = zz, tier_for(zz, rules.cutoffs), rk
