"""Fetch hero, ban and item stats for one window and bracket."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from ..config import Bracket, Settings
from ..sources.deadlock_api import DeadlockApi
from .windows import Window

PLAYERS_PER_MATCH = 12


def summarise(data: dict[str, list[dict[str, Any]]], provisional_min: int) -> dict[str, Any]:
    heroes = data.get("heroes") or []
    bans = data.get("bans") or []
    items = data.get("items") or []
    hero_matches = [h["matches"] for h in heroes]
    min_hero = min(hero_matches) if hero_matches else 0
    return {
        "approx_matches": sum(hero_matches) // PLAYERS_PER_MATCH,
        "heroes_with_stats": len(heroes),
        "min_hero_matches": min_hero,
        "provisional": min_hero < provisional_min,
        "ban_matches": max((b["matches"] for b in bans), default=0),
        "items_with_stats": len({i["item_id"] for i in items}),
        "days": len({r["bucket"] for r in data.get("heroes_daily") or []}),
    }


async def collect_window(
    api: DeadlockApi, s: Settings, w: Window, bracket: Bracket, now: datetime
) -> dict[str, Any]:
    base = {**bracket.params, **w.params()}
    final = w.settled(now, timedelta(seconds=s.closed_window_settle_s))
    # Ban stats take no game_mode; the others default to normal mode.
    data = {
        "heroes": await api.hero_stats(base, closed=final),
        "heroes_daily": await api.hero_stats({**base, "bucket": "start_time_day"}, closed=final),
        "bans": await api.hero_ban_stats(base, closed=final),
        "items": await api.item_stats(base, closed=final),
        # Net worth at the time of purchase, for comparing items fairly.
        "items_by_networth": await api.item_stats({**base, "bucket": "net_worth_by_5000"}, closed=final),
        "counters": await api.hero_counter_stats(base, closed=final),
    }
    return {
        "patch_id": w.patch_id,
        "role": w.role,
        "bracket": bracket.name,
        "bracket_label": bracket.label,
        "window": {"start": w.start.isoformat(), "end": w.end.isoformat() if w.end else None},
        "params": base,
        "collected_at": now.isoformat(),
        "final": final,
        "summary": summarise(data, s.provisional_min_hero_matches),
        "data": data,
    }
