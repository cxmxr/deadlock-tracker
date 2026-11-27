import asyncio
from datetime import datetime, timedelta, timezone

from conftest import DAY, T0, make_post

from deadtrack.gamedata.snapshot import fingerprint, gameplay_values, is_active_hero
from deadtrack.gamedata.versions import match_version
from deadtrack.patches.registry import Registry
from deadtrack.stats.windows import patch_windows


def _infos(rows):
    return [{"client_version": v, "version_datetime": t} for v, t in rows]


def _fp(table):
    async def f(v):
        return table[v]
    return f


# Real build times around the 11-26 patch (notes at 17:21 UTC).
NOV26 = _infos([(6865, "2026-11-23T11:30:19"), (6866, "2026-11-24T11:36:01"),
                (6868, "2026-11-24T15:39:34"), (6871, "2026-11-26T09:08:58")])


def test_matches_the_single_gameplay_change():
    m = asyncio.run(match_version(T0, NOV26, _fp({6865: "a", 6866: "a", 6868: "a", 6871: "b"})))
    assert m.version == 6871 and m.change_points == (6871,) and "only" in m.basis


def test_builds_outside_the_window_are_only_the_comparison_point():
    # 6866 and 6868 are more than 36 h before the notes: 6868 is the "before" build.
    m = asyncio.run(match_version(T0, NOV26, _fp({6865: "a", 6866: "b", 6868: "c", 6871: "c"})))
    assert m.candidates == (6871,) and m.change_points == () and "no gameplay change" in m.basis


def test_ambiguous_takes_last_and_says_so():
    infos = _infos([(1, "2026-11-25T08:00:00"), (2, "2026-11-25T20:00:00"),
                    (3, "2026-11-26T06:00:00"), (4, "2026-11-26T09:00:00")])
    m = asyncio.run(match_version(T0, infos, _fp({1: "a", 2: "b", 3: "b", 4: "c"})))
    assert m.version == 4 and m.change_points == (2, 4) and m.basis.startswith("ambiguous")


def test_no_change_falls_back_to_latest_build():
    m = asyncio.run(match_version(T0, NOV26, _fp({6865: "a", 6866: "a", 6868: "a", 6871: "a"})))
    assert m.version == 6871 and "no gameplay change" in m.basis


def test_cosmetic_fields_do_not_change_fingerprint():
    item = {"type": "upgrade", "class_name": "upgrade_x", "id": 1, "name": "X", "cost": 800,
            "properties": {"Cooldown": {"value": "10", "label": "Cooldown", "icon": "a.svg"}}}
    cosmetic = {**item, "properties": {"Cooldown": {"value": "10", "label": "CD", "icon": "b.svg"}}}
    real = {**item, "properties": {"Cooldown": {"value": "9", "label": "Cooldown", "icon": "a.svg"}}}
    fp = lambda i: fingerprint(gameplay_values([], [i]))  # noqa: E731
    assert fp(item) == fp(cosmetic) != fp(real)


def test_active_hero_uses_release_state():
    base = {"player_selectable": True, "disabled": False}
    assert is_active_hero({**base, "in_development": True, "development_state": "release"})
    assert not is_active_hero({**base, "in_development": True, "development_state": "in_development"})
    assert not is_active_hero({**base, "player_selectable": False, "development_state": "release"})


def test_windows_buffer_and_hotfix_does_not_split(steam_posts):
    reg = Registry()
    reg.update(steam_posts + [make_post("Minor Update - 11-28-2026", 4, T0 + 2 * DAY)], now=T0)
    ws = patch_windows(reg, buffer_s=1800)
    assert [(w.patch_id, w.role) for w in ws] == [("2026-11-04", "baseline"), ("2026-11-26", "current")]
    base, cur = ws
    assert base.start == datetime(2026, 11, 5, 5, 32, 30, tzinfo=timezone.utc)
    assert base.end == T0 and cur.end is None and cur.is_open
    assert cur.params() == {"min_unix_timestamp": int((T0 + timedelta(minutes=30)).timestamp())}
    assert not base.settled(T0 + DAY, timedelta(hours=48))
    assert base.settled(T0 + 2 * DAY, timedelta(hours=48))
