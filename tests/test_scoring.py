import math
from datetime import datetime, timezone

import pytest

from deadtrack.config import Settings
from deadtrack.patches.registry import PatchRecord, Registry, TrackingState
from deadtrack.stats.heroes import hero_rows
from deadtrack.stats.items import ItemInfo, item_rows
from deadtrack.stats.meta import build_meta
from deadtrack.stats.scoring import (TierRules, blend, load_tier_config, movement, shrunk_rate, tier_for, tier_steps,
                                     zscores)
from deadtrack.store import Store

RULES = TierRules(500, {"win_rate": 0.7, "presence": 0.3}, {"S": 1.25, "A": 0.5, "B": -0.5, "C": -1.25}, 1000)
ITEM_RULES = TierRules(2000, {"win_rate_vs_tier": 0.7, "buy_rate": 0.3}, RULES.cutoffs, 3000)


def test_shrink_and_tiers():
    assert shrunk_rate(60, 100, 500) == pytest.approx(310 / 600)  # small sample barely moves off 50%
    assert shrunk_rate(60_000, 100_000, 500) == pytest.approx(0.5995, abs=1e-4)
    z = zscores([1.0, 2.0, 3.0])
    assert z == pytest.approx([-1.0, 0.0, 1.0])
    assert [tier_for(x, RULES.cutoffs) for x in (2, 1, 0, -1, -2, None)] == ["S", "A", "B", "C", "D", None]
    assert tier_steps("C", "A") == 2 and tier_steps("A", "B") == -1


def test_blend_weights_and_missing():
    z = blend({"win_rate": [0.45, 0.5, 0.55], "presence": [0.3, 0.3, 0.3]}, {"win_rate": 1, "presence": 1})
    assert z[0] < z[1] < z[2]
    z = blend({"win_rate_vs_tier": [None, 0.01, 0.02], "buy_rate": [0.1, 0.2, 0.3]},
              {"win_rate_vs_tier": 0.7, "buy_rate": 0.3})
    assert z[0] is not None  # falls back to the signal it has


def test_movement_needs_size_and_significance():
    m = movement(0.53, 2_000, 0.56, 300_000, 2.58, 0.5)  # -3 pts, se ~1.1 -> z ~ -2.7
    assert m.real and m.direction == "down" and m.diff_points == pytest.approx(-3.0)
    assert not movement(0.53, 200, 0.56, 300_000, 2.58, 0.5).real  # same gap, far too few games
    assert not movement(0.5004, 10**7, 0.5, 10**7, 2.58, 0.5).real  # significant but tiny


def _doc(heroes, bans=None, items=None, nw=None):
    return {"data": {"heroes": heroes, "bans": bans or [], "items": items or [], "items_by_networth": nw or [],
                     "heroes_daily": []}}


def test_hero_rows_rates():
    heroes = [{"hero_id": i, "matches": 600, "wins": w, "total_deaths": 600, "total_kills": 600, "total_assists": 600}
              for i, w in zip(range(1, 13), [400, 350, 320, 300, 300, 300, 300, 300, 300, 280, 250, 200])]
    bans = [{"hero_id": 1, "bans": 30, "matches": 500}]
    rows = {r.hero_id: r for r in hero_rows(_doc(heroes, bans), {1: "One"}, RULES)}
    one = rows[1]
    assert one.name == "One" and one.pick_rate == pytest.approx(1.0)  # 12 heroes, 600 matches each
    assert one.ban_rate == pytest.approx(0.06) and rows[2].ban_rate == 0.0
    assert one.kda == pytest.approx(2.0) and one.provisional  # 600 < 1000 games
    assert one.tier == "S" and rows[12].tier == "D"


def test_items_compared_at_same_net_worth():
    # "Late" is bought only by rich players and wins more raw, but no more than
    # other 3200 items bought at the same net worth. "Good" really is better.
    info = {1: ItemInfo(1, "Late", 3200, "spirit"), 2: ItemInfo(2, "Early", 3200, "weapon"),
            3: ItemInfo(3, "Good", 3200, "vitality")}
    nw = [
        {"item_id": 1, "bucket": 30000, "wins": 6000, "matches": 10000},
        {"item_id": 2, "bucket": 10000, "wins": 4500, "matches": 10000},
        {"item_id": 2, "bucket": 30000, "wins": 600, "matches": 1000},
        {"item_id": 3, "bucket": 10000, "wins": 5500, "matches": 10000},
    ]
    items = [{"item_id": 1, "wins": 6000, "matches": 10000}, {"item_id": 2, "wins": 5100, "matches": 11000},
             {"item_id": 3, "wins": 5500, "matches": 10000}]
    heroes = [{"hero_id": 1, "matches": 100000, "wins": 50000}]
    rows = {r.name: r for r in item_rows(_doc(heroes, items=items, nw=nw), info, ITEM_RULES, (3200,))}
    assert rows["Late"].win_rate > rows["Good"].win_rate
    assert rows["Good"].vs_tier > rows["Late"].vs_tier
    assert rows["Late"].vs_tier == pytest.approx(0.6 - 6600 / 11000)
    assert rows["Good"].buy_rate == pytest.approx(0.1)


def test_tier_config_file_loads_and_validates(tmp_path):
    cfg = load_tier_config()
    assert cfg.heroes.weights == {"win_rate": 0.7, "presence": 0.3} and 9999 not in cfg.item_cost_tiers
    bad = tmp_path / "t.yaml"
    bad.write_text((Settings().data_dir.parent / "tiers.yaml").read_text(encoding="utf-8")
                   .replace("S: 1.25, A: 0.5", "S: 0.1, A: 0.5", 1), encoding="utf-8")
    with pytest.raises(ValueError):
        load_tier_config(bad)


def test_build_meta_end_to_end(tmp_path):
    s = Settings(data_dir=tmp_path)
    store = Store(tmp_path)
    t0 = datetime(2026, 11, 5, 5, 0, tzinfo=timezone.utc)
    t1 = datetime(2026, 11, 26, 17, 0, tzinfo=timezone.utc)
    base = PatchRecord("2026-11-04", "Minor Update - 11-04-2026", t0.isoformat(), "patch", [], "h")
    cur = PatchRecord("2026-11-26", "Minor Update - 11-26-2026", t1.isoformat(), "patch", [], "h")
    reg = Registry({base.id: base, cur.id: cur}, TrackingState("2026-11-04", "2026-11-26"))
    store.save_catalog(6871, {"client_version": 6871,
                              "heroes": {"Alpha": {"id": 1, "abilities": {}}, "Bravo": {"id": 2, "abilities": {}}},
                              "items": {"Cheat Death": {"id": 9, "class_name": "x", "tier": 4, "slot": "vitality",
                                                        "shopable": True}}})
    for pid, (wa, wb) in {"2026-11-04": (330_000, 270_000), "2026-11-26": (2_400, 2_600)}.items():
        n = 600_000 if pid == "2026-11-04" else 5_000
        heroes = [{"hero_id": 1, "matches": n, "wins": wa}, {"hero_id": 2, "matches": n, "wins": wb}]
        for b in s.brackets:
            store.save_stats(pid, b.name, {"summary": {"approx_matches": n // 6, "provisional": pid == "2026-11-26"},
                                           "collected_at": t1.isoformat(), "final": False, **_doc(heroes)})
    store.save_changes("2026-11-26", {"verdicts": {"Alpha": {"verdict": "nerfed", "counts": {"nerf": 3}, "silent": {},
                                                             "reworked_abilities": []}}})
    meta = build_meta(s, reg, store, load_tier_config(), now=t1)
    a = meta["heroes"]["1"]
    assert a["patch"]["current"]["verdict"] == "nerfed"
    m = a["brackets"]["ranked"]["movement"]
    assert m["real"] and m["direction"] == "down" and m["diff_points"] == pytest.approx(-7.0)
    assert a["brackets"]["ranked"]["since_tracking"]["games"] == 605_000
    assert meta["lists"]["ranked"]["fallers"][0][0] == "Alpha"
    assert meta["lists"]["bracket_disagreements_window"] == "baseline"
    assert not math.isnan(a["brackets"]["ranked"]["current"]["score_z"])
