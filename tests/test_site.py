import asyncio
import re
import json

import pytest

from deadtrack.config import ROOT
from deadtrack.site import CHANGE_FIELDS, _fetch_icons, trim_changes
from deadtrack.stats.heroes import HeroRow
from deadtrack.stats.meta import _matchups, log5
from deadtrack.stats.scoring import load_tier_config


def test_log5():
    assert log5(0.5, 0.5) == pytest.approx(0.5)
    assert log5(0.6, 0.4) > 0.6  # strong vs weak beats both averages
    assert log5(0.55, 0.55) == pytest.approx(0.5)


def _hero(i, wr):
    return HeroRow(i, f"H{i}", 10000, int(10000 * wr), wr, wr, 0.005, 0.3, 0.05, 0.35, 2.0,
                   None, None, None, None, None)


def test_matchups_discount_weak_enemies():
    heroes = {1: _hero(1, 0.52), 2: _hero(2, 0.41), 3: _hero(3, 0.50)}
    names = {1: "H1", 2: "H2", 3: "H3"}
    doc = {"data": {"counters": [
        # Beats the weak hero only as much as expected: not a "good against".
        {"hero_id": 1, "enemy_hero_id": 2, "wins": int(5000 * log5(0.52, 0.41)), "matches_played": 5000},
        # Beats an average hero by far more than expected: a real counter.
        {"hero_id": 1, "enemy_hero_id": 3, "wins": 3000, "matches_played": 5000},
        {"hero_id": 3, "enemy_hero_id": 1, "wins": 100, "matches_played": 400},  # below min games
    ]}}
    cfg = load_tier_config()
    out = _matchups(doc, heroes, names, cfg)
    good = out[1]["good_against"]
    assert [g["enemy"] for g in good] == ["H3"]
    assert 3 not in out


def test_trim_changes_keeps_only_page_fields():
    rep = {"patch_id": "p", "title": "T", "role": "current", "hotfixes": [], "summary": {"x": 1},
           "verdicts": {"A": {}}, "changes": [{**{k: 1 for k in CHANGE_FIELDS}, "old": [1], "secret": 2}],
           "game_diff": {"global_changes": [1], "entities": ["big"]}, "reconciliation": {"unlisted": [2]}}
    t = trim_changes(rep)
    assert set(t["changes"][0]) == set(CHANGE_FIELDS)
    assert t["game"]["unlisted"] == [2] and "entities" not in json.dumps(t["game"])
    assert trim_changes(None) is None


def test_icons_only_from_the_asset_host(tmp_path):
    urls = {"heroes": {"1": "https://evil.example/x.webp"}, "items": {}}
    paths, failed = asyncio.run(_fetch_icons(urls, tmp_path / "out", tmp_path / "cache", "test", offline=True))
    assert paths == {"heroes": {}, "items": {}} and failed == ["https://evil.example/x.webp"]


def test_web_files_exist_and_reference_local_assets_only():
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    js = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    assert 'src="app.js"' in html and 'href="style.css"' in html
    # The Activity sandbox blocks other hosts: the page must not load anything remote.
    import re
    css = (ROOT / "web" / "style.css").read_text(encoding="utf-8")
    for text in (html, js, css):
        assert not re.findall(r"https?://", text)
    assert "import(\"./vendor/discord-sdk.mjs\")" in js
    assert (ROOT / "web" / "vendor" / "discord-sdk.mjs").stat().st_size > 100_000


def test_built_page_links_versioned_assets(tmp_path):
    import shutil
    from deadtrack.site import WEB, stamp_assets
    out = tmp_path / "site"
    shutil.copytree(WEB, out)
    stamp_assets(out)
    html = (out / "index.html").read_text(encoding="utf-8")
    assert re.search(r'src="app\.js\?v=[0-9a-f]{10}"', html) and re.search(r'href="style\.css\?v=[0-9a-f]{10}"', html)
