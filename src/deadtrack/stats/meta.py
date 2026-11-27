"""The meta snapshot: everything the Discord bot and web page show, in one file.

Built from saved stats and change reports only (no network), so editing
tiers.yaml and rebuilding is instant.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from ..config import Settings
from ..gamedata.catalog import Catalog
from ..patches.registry import Registry
from ..store import Store
from .heroes import HeroRow, hero_rows
from .items import TIER_COST, ItemInfo, ItemRow, item_rows
from .scoring import TierConfig, movement, std_error, tier_steps
from .windows import patch_windows

import math


def _names(cat: Catalog) -> tuple[dict[int, str], dict[int, ItemInfo]]:
    heroes = {h.id: h.name for h in cat.heroes.values()}
    items = {i.id: ItemInfo(i.id, i.name, TIER_COST.get(i.tier or 0, 0), i.slot)
             for i in cat.items.values() if i.shopable}
    return heroes, items


def icon_urls(cat_d: dict) -> dict[str, dict[str, str]]:
    """{"heroes": {id: url}, "items": {id: url}} for the site builder."""
    return {"heroes": {str(x["id"]): x["icon"] for x in cat_d["heroes"].values() if x.get("icon")},
            "items": {str(x["id"]): x["icon"] for x in cat_d["items"].values() if x.get("icon") and x.get("shopable")}}


def _item_movement(new: ItemRow, old: ItemRow, cfg: TierConfig) -> dict | None:
    if new.vs_tier is None or old.vs_tier is None or not new.vs_tier_se or not old.vs_tier_se:
        return None
    diff = (new.vs_tier - old.vs_tier) * 100
    se = math.hypot(new.vs_tier_se, old.vs_tier_se) * 100
    z = diff / se if se else 0.0
    real = abs(z) >= cfg.movement_z and abs(diff) >= cfg.movement_min_points
    return {"diff_points": round(diff, 2), "z": round(z, 2), "real": real,
            "direction": ("up" if diff > 0 else "down") if real else "flat"}


def build_meta(s: Settings, reg: Registry, store: Store, cfg: TierConfig,
               now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    cat_d = store.latest_catalog()
    if not cat_d or reg.current is None:
        raise RuntimeError("no data yet: run `python -m deadtrack refresh` first")
    hero_names, item_info = _names(Catalog.from_dict(cat_d))
    windows = {w.role: w for w in patch_windows(reg, s.window_buffer_s) if w.role in ("baseline", "current")}
    reports = {role: store.load_changes(w.patch_id) for role, w in windows.items()}

    def verdict(role: str, name: str) -> dict | None:
        rep = reports.get(role)
        v = (rep or {}).get("verdicts", {}).get(name)
        return {"verdict": v["verdict"], "counts": v["counts"], "silent": v["silent"],
                "reworked_abilities": v["reworked_abilities"]} if v else None

    meta: dict[str, Any] = {
        "generated_at": now.isoformat(),
        "patches": {role: {"id": w.patch_id, "title": reg.patches[w.patch_id].title,
                           "window": {"start": w.start.isoformat(), "end": w.end.isoformat() if w.end else None}}
                    for role, w in windows.items()},
        "brackets": [{"name": b.name, "label": b.label} for b in s.brackets],
        "samples": {},
        "tuning": {"heroes": cfg.heroes.__dict__, "items": cfg.items.__dict__, "movement_z": cfg.movement_z,
                   "movement_min_points": cfg.movement_min_points},
        "heroes": {}, "items": {}, "lists": {},
    }

    rows_h: dict[str, dict[str, dict[int, HeroRow]]] = defaultdict(dict)
    rows_i: dict[str, dict[str, dict[int, ItemRow]]] = defaultdict(dict)
    matchups: dict[str, dict[str, dict[int, dict]]] = defaultdict(dict)
    for b in s.brackets:
        for role, w in windows.items():
            doc = store.load_stats(w.patch_id, b.name)
            if not doc:
                continue
            meta["samples"].setdefault(b.name, {})[role] = {**doc["summary"], "collected_at": doc["collected_at"],
                                                            "final": doc["final"]}
            rows_h[b.name][role] = {r.hero_id: r for r in hero_rows(doc, hero_names, cfg.heroes)}
            rows_i[b.name][role] = {r.item_id: r for r in item_rows(doc, item_info, cfg.items, cfg.item_cost_tiers)}
            matchups[b.name][role] = _matchups(doc, rows_h[b.name][role], hero_names, cfg)

    # Heroes.
    trend = _daily_trend(store, windows)
    for hid, name in sorted(hero_names.items(), key=lambda kv: kv[1]):
        entry: dict[str, Any] = {"id": hid, "name": name, "brackets": {},
                                 "patch": {"current": verdict("current", name), "baseline": verdict("baseline", name)},
                                 "trend": trend.get(hid, [])}
        for b in s.brackets:
            cur = rows_h[b.name].get("current", {}).get(hid)
            base = rows_h[b.name].get("baseline", {}).get(hid)
            if not cur and not base:
                continue
            e: dict[str, Any] = {"current": cur.to_dict() if cur else None, "baseline": base.to_dict() if base else None}
            games = (cur.games if cur else 0) + (base.games if base else 0)
            wins = (cur.wins if cur else 0) + (base.wins if base else 0)
            e["since_tracking"] = {"games": games, "win_rate": round(wins / games, 5) if games else None}
            if cur and base:
                e["movement"] = movement(cur.win_rate, cur.games, base.win_rate, base.games,
                                         cfg.movement_z, cfg.movement_min_points).to_dict()
                e["tier_change"] = tier_steps(base.tier, cur.tier)
            e["matchups"] = {role: m[hid] for role, m in matchups[b.name].items() if hid in m}
            entry["brackets"][b.name] = e
        if entry["brackets"]:
            meta["heroes"][str(hid)] = entry

    # Items.
    for iid, it in sorted(item_info.items(), key=lambda kv: (kv[1].cost, kv[1].name)):
        if it.cost not in cfg.item_cost_tiers:
            continue
        entry = {"id": iid, "name": it.name, "cost": it.cost, "slot": it.slot, "brackets": {},
                 "patch": {"current": verdict("current", it.name), "baseline": verdict("baseline", it.name)}}
        for b in s.brackets:
            cur = rows_i[b.name].get("current", {}).get(iid)
            base = rows_i[b.name].get("baseline", {}).get(iid)
            if not cur and not base:
                continue
            e = {"current": cur.to_dict() if cur else None, "baseline": base.to_dict() if base else None}
            if cur and base:
                e["movement"] = _item_movement(cur, base, cfg)
                e["tier_change"] = tier_steps(base.tier, cur.tier)
            entry["brackets"][b.name] = e
        if entry["brackets"]:
            meta["items"][str(iid)] = entry

    meta["lists"] = _lists(meta, s, cfg)
    meta["builds"] = _builds(store, reg)
    return meta


def _builds(store: Store, reg: Registry) -> list[dict]:
    """Game builds after the baseline patch, newest first, for the "latest update" note."""
    from ..sources.gametracking import BuildUpdate, describe_edit, display_name

    cur_v = reg.current.game_version if reg.current else None
    out = []
    for raw in sorted(store.load_builds(), key=lambda b: -b["client_version"]):
        b = BuildUpdate.from_dict(raw)
        out.append({
            "client_version": b.client_version, "committed_at": b.committed_at, "url": b.url,
            "summary": b.summary, "categories": b.categories, "other_files": b.other_files,
            "after_current_patch": cur_v is not None and b.client_version > cur_v,
            "is_patch_build": any(p.game_version == b.client_version for p in reg.patches.values()),
            "entities": [{"name": display_name(e), "hero": e.hero, "kind": e.kind,
                          "edits": [describe_edit(x) for x in e.edits[:12]], "more": max(0, len(e.edits) - 12)}
                         for e in b.entities[:60]],
        })
    return out


def log5(p_a: float, p_b: float) -> float:
    """Expected win rate of A against B from their overall win rates."""
    den = p_a * (1 - p_b) + p_b * (1 - p_a)
    return p_a * (1 - p_b) / den if den else 0.5


def _matchups(doc: dict, heroes: dict[int, HeroRow], names: dict[int, str], cfg: TierConfig) -> dict[int, dict]:
    """Per hero: enemies they beat or lose to more than both heroes' overall
    win rates predict (so a hero who loses to everyone is not everyone's best matchup)."""
    per: dict[int, list[dict]] = defaultdict(list)
    for r in doc["data"].get("counters") or []:
        me, foe, g = heroes.get(r["hero_id"]), heroes.get(r["enemy_hero_id"]), r["matches_played"]
        if not me or not foe or g < cfg.matchup_min_games:
            continue
        expected = log5(me.win_rate, foe.win_rate)
        shrunk = (r["wins"] + cfg.matchup_prior_games * expected) / (g + cfg.matchup_prior_games)
        per[r["hero_id"]].append({"enemy": names.get(foe.hero_id, foe.name), "enemy_id": foe.hero_id, "games": g,
                                  "win_rate": round(r["wins"] / g, 4), "expected": round(expected, 4),
                                  "vs_own": round((shrunk - expected) * 100, 2)})
    out = {}
    for hid, rows in per.items():
        rows.sort(key=lambda x: -x["vs_own"])
        n = cfg.matchup_show
        out[hid] = {"good_against": [x for x in rows[:n] if x["vs_own"] > 0],
                    "struggles_against": [x for x in reversed(rows[-n:]) if x["vs_own"] < 0]}
    return out


def _daily_trend(store: Store, windows: dict) -> dict[int, list[dict]]:
    """All-ranked daily win rate per hero, across baseline and current windows."""
    out: dict[int, dict[int, list[int]]] = defaultdict(dict)
    for role in ("baseline", "current"):
        w = windows.get(role)
        doc = store.load_stats(w.patch_id, "ranked") if w else None
        for r in (doc or {}).get("data", {}).get("heroes_daily") or []:
            out[r["hero_id"]][r["bucket"]] = [r["wins"], r["matches"], role]
    return {hid: [{"day": datetime.fromtimestamp(d, timezone.utc).date().isoformat(), "games": g,
                   "win_rate": round(w / g, 4) if g else None, "patch": role}
                  for d, (w, g, role) in sorted(days.items())] for hid, days in out.items()}


def _lists(meta: dict, s: Settings, cfg: TierConfig) -> dict[str, Any]:
    out: dict[str, Any] = {}
    heroes = list(meta["heroes"].values())
    for b in s.brackets:
        rows = [(h, h["brackets"].get(b.name)) for h in heroes if h["brackets"].get(b.name)]
        moved = [(h["name"], e["movement"]["diff_points"], e["movement"]["z"]) for h, e in rows
                 if e.get("movement") and e["movement"]["real"]]
        cur = [(h["name"], e["current"]) for h, e in rows if e.get("current")]
        out[b.name] = {
            "risers": sorted([m for m in moved if m[1] > 0], key=lambda m: -m[1]),
            "fallers": sorted([m for m in moved if m[1] < 0], key=lambda m: m[1]),
            "most_banned": sorted([(n, c["ban_rate"]) for n, c in cur if c["ban_rate"] is not None],
                                  key=lambda x: -x[1])[:5],
            "most_picked": sorted([(n, c["pick_rate"]) for n, c in cur], key=lambda x: -x[1])[:5],
        }
    # Where the high-rank view disagrees with all ranked. Uses the current
    # window only once both brackets have enough games; until then, baseline.
    if len(s.brackets) >= 2:
        a, b = s.brackets[0].name, s.brackets[1].name
        samples = meta["samples"]
        cur_ok = all(not samples.get(x, {}).get("current", {}).get("provisional", True) for x in (a, b))
        role = "current" if cur_ok else "baseline"
        out["bracket_disagreements_window"] = role
        dis = []
        for h in heroes:
            ea, eb = h["brackets"].get(a, {}).get(role), h["brackets"].get(b, {}).get(role)
            if not ea or not eb or ea["provisional"] or eb["provisional"]:
                continue
            steps = tier_steps(ea["tier"], eb["tier"])
            se = math.hypot(std_error(ea["win_rate"], ea["games"]), std_error(eb["win_rate"], eb["games"]))
            z = (eb["win_rate"] - ea["win_rate"]) / se if se else 0.0
            if (steps is not None and abs(steps) >= cfg.disagree_steps) or abs(z) >= cfg.movement_z and \
                    abs(eb["win_rate"] - ea["win_rate"]) * 100 >= 2 * cfg.movement_min_points:
                dis.append({"name": h["name"], "tiers": [ea["tier"], eb["tier"]],
                            "win_rates": [round(ea["win_rate"], 4), round(eb["win_rate"], 4)], "z": round(z, 2)})
        out["bracket_disagreements"] = sorted(dis, key=lambda d: -abs(d["z"]))
    return out
