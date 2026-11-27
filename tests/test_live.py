import os
import time

import pytest

from deadtrack.auto import _discord_target
from deadtrack.config import Settings
from deadtrack.live.state import BotState, load_state, save_state
from deadtrack.live.steam import InstallInfo, SteamWatcher, read_state
from deadtrack.live.watchlist import ANY_PATCH, Watchlist
from deadtrack.render import dashboard as dash
from deadtrack.render import text


def manifest(build: str, flags: int) -> str:
    return f'"AppState"\n{{\n\t"appid"\t\t"1422450"\n\t"StateFlags"\t\t"{flags}"\n\t"installdir"\t\t"Deadlock"\n' \
           f'\t"buildid"\t\t"{build}"\n}}\n'


def test_steam_watcher_fires_once_per_installed_build(tmp_path):
    man = tmp_path / "appmanifest_1422450.acf"
    inf = tmp_path / "steam.inf"
    man.write_text(manifest("100", 4))
    inf.write_text("ClientVersion=6871\nServerVersion=6871\n")
    seen = []
    w = SteamWatcher(InstallInfo(man, inf), "100", seen.append)
    assert w.check() is None  # same build: nothing
    man.write_text(manifest("101", 1026))  # downloading
    assert w.check() is None and not seen
    man.write_text(manifest("101", 4))  # done
    inf.write_text("ClientVersion=6880\n")
    st = w.check()
    assert st and st.buildid == "101" and st.client_version == 6880 and len(seen) == 1
    assert w.check() is None and len(seen) == 1  # no repeat
    assert read_state(InstallInfo(tmp_path / "missing.acf", None)).buildid is None


def test_state_round_trip_hides_token(tmp_path):
    st = BotState(guild_id=1, channel_id=2, webhook_id=3, webhook_token="secret-token", message_id=4)
    save_state(tmp_path, st)
    again = load_state(tmp_path)
    assert again == st and again.webhook_url.endswith("/3/secret-token")
    assert "secret-token" not in repr(again)
    assert "secret-token" in (tmp_path / "webhook_url.txt").read_text()  # for the owner to copy, nowhere else


def test_lease_parsing():
    soon = int(time.time()) + 3600
    msg = {"embeds": [{"fields": [{"name": "Status", "value": dash.status_value("live", soon)}]}]}
    assert dash.lease_until(msg) == soon and dash.live_lease_valid(msg)
    assert not dash.live_lease_valid(msg, now=soon + 1)
    for mode in ("auto", "offline"):
        assert dash.lease_until({"embeds": [{"fields": [{"name": "Status", "value": dash.status_value(mode)}]}]}) is None
    assert dash.lease_until({"embeds": []}) is None


def _meta(n_heroes=44):
    heroes = {}
    for i in range(1, n_heroes + 1):
        r = {"tier": "SABCD"[i % 5], "score_z": 2 - i / 10, "win_rate": 0.5 + (i % 7) / 100, "pick_rate": 0.3,
             "ban_rate": 0.05, "games": 10000 + i, "provisional": False, "std_error": 0.005, "kda": 2.5}
        heroes[str(i)] = {"id": i, "name": f"Hero Number {i}", "trend": [],
                          "patch": {"current": {"verdict": "nerfed", "counts": {"nerf": 2}, "silent": {},
                                                "reworked_abilities": []}, "baseline": None},
                          "brackets": {"ranked": {"current": r, "baseline": r,
                                                  "movement": {"diff_points": -1.2, "z": -3, "real": True, "direction": "down"},
                                                  "tier_change": -1, "matchups": {}}}}
    items = {}
    for i in range(1, 50):
        r = {"tier": "A", "score_z": 0.6, "vs_tier_shrunk": 0.01, "win_rate": 0.55, "buy_rate": 0.1, "games": 50000,
             "provisional": False}
        items[str(1000 + i)] = {"id": 1000 + i, "name": f"Item Number {i}", "cost": 6400, "slot": "spirit",
                                "patch": {}, "brackets": {"ranked": {"current": r, "baseline": r}}}
    return {"generated_at": "2026-11-26T23:00:00+00:00", "heroes": heroes, "items": items,
            "brackets": [{"name": "ranked", "label": "All ranked"}],
            "patches": {"current": {"id": "2026-11-26", "title": "Minor Update - 11-26-2026"},
                        "baseline": {"id": "2026-11-04", "title": "Minor Update - 11-04-2026"}},
            "samples": {"ranked": {"current": {"approx_matches": 5000, "provisional": True}}},
            "lists": {"ranked": {"risers": [["A", 3.0, 3.1]], "fallers": [], "most_banned": [["B", 0.3]]}}}


def _check_limits(e):
    assert len(e["title"]) <= 256 and len(e.get("description", "")) <= 4096
    assert len(e.get("fields", [])) <= 25 and all(len(f["value"]) <= 1024 and len(f["name"]) <= 256 for f in e.get("fields", []))
    total = len(e["title"]) + len(e.get("description", "")) + sum(len(f["name"]) + len(f["value"]) for f in e.get("fields", []))
    assert total <= 6000


def test_message_builders_fit_discord_limits():
    m = _meta()
    long_changes = {"title": "Minor Update - 11-26-2026", "summary": {"labels": {}, "confirmed_lines": "1/1"},
                    "verdicts": {}, "changes": [{"subject": "Hero Number 1", "label": "nerf", "text": "x" * 300}] * 60}
    for sort in text.HERO_SORTS:
        _check_limits(text.hero_list(m, sort=sort))
    for sort in text.ITEM_SORTS:
        _check_limits(text.item_list(m, cost=6400, sort=sort))
    _check_limits(text.hero_detail(m, {"current": long_changes}, "Hero Number 1"))
    _check_limits(text.subject_lines(long_changes, "Hero Number 1"))
    _check_limits(dash.build_embed(m, None, "live", int(time.time()) + 60))
    assert text.find(m, "hero", "hero number 12")["id"] == 12 and text.find(m, "hero", "Number") is None


def test_components_by_mode():
    live = dash.build_components("live", "https://example.test/")
    assert [c.get("custom_id") or c.get("url") for c in live[0]["components"]] == [
        dash.BTN_HEROES, dash.BTN_ITEMS, dash.BTN_CHANGES, dash.BTN_ACTIVITY, "https://example.test/"]
    auto = dash.build_components("auto", "https://example.test/")
    assert len(auto[0]["components"]) == 1 and auto[0]["components"][0]["style"] == 5  # link only


def test_watchlist(tmp_path):
    w = Watchlist(tmp_path / "w.db")
    assert w.add(1, "Wraith") and not w.add(1, "Wraith")
    w.add(2, ANY_PATCH)
    w.add(3, "Haze")
    assert w.recipients({"Wraith", "Kelvin"}) == {1: ["Wraith"], 2: [ANY_PATCH]}
    assert w.remove(1, "Wraith") and w.of(1) == []
    w.close()


def test_auto_target_prefers_environment(tmp_path, monkeypatch):
    s = Settings(data_dir=tmp_path)
    save_state(s.local_dir, BotState(webhook_id=9, webhook_token="t", message_id=42))
    monkeypatch.delenv("DEADTRACK_WEBHOOK_URL", raising=False)
    monkeypatch.delenv("DEADTRACK_MESSAGE_ID", raising=False)
    assert _discord_target(s) == ("https://discord.com/api/webhooks/9/t", 42)
    monkeypatch.setenv("DEADTRACK_WEBHOOK_URL", "https://discord.com/api/webhooks/1/x")
    monkeypatch.setenv("DEADTRACK_MESSAGE_ID", "7")
    assert _discord_target(s) == ("https://discord.com/api/webhooks/1/x", 7)
