from dataclasses import replace

from conftest import DAY, T0, make_post

from deadtrack.patches.registry import Registry
from deadtrack.store import Store


def test_first_run_picks_last_two_patches_and_ignores_events(steam_posts, forum_posts):
    reg = Registry()
    res = reg.update(steam_posts + forum_posts, now=T0)
    assert reg.state.baseline == "2026-11-04"
    assert reg.state.current == "2026-11-26"
    # The ranked-season and hero-teaser posts are not patches; older forum posts are not backfilled.
    assert set(reg.patches) == {"2026-11-04", "2026-11-26"}
    assert res.new_patches == ["2026-11-04", "2026-11-26"] and not res.rolled_over


def test_steam_and_forum_copies_merge(steam_posts, forum_posts):
    reg = Registry()
    reg.update(steam_posts, now=T0)
    nov4 = next(p for p in steam_posts if "11-04" in p.title)
    forum_copy = replace(nov4, source="forum", key="urn:xenforo:thread:1", body_format="bbcode")
    reg.update(steam_posts + [forum_copy], now=T0)
    rec = reg.patches["2026-11-04"]
    assert {s.source for s in rec.sources} == {"steam", "forum"}
    assert len(rec.revisions) == 1  # same text, no new revision


def test_edit_creates_revision(steam_posts):
    reg = Registry()
    reg.update(steam_posts, now=T0)
    nov26 = next(p for p in steam_posts if "11-26" in p.title)
    edited = replace(nov26, body=nov26.body + "[p]- Wraith: Card Trick - Fixed a typo[/p]")
    res = reg.update([p for p in steam_posts if p is not nov26] + [edited], now=T0 + DAY)
    assert res.revised == ["2026-11-26"]
    assert len(reg.patches["2026-11-26"].revisions) == 2


def test_new_patch_rolls_forward(steam_posts):
    reg = Registry()
    reg.update(steam_posts, now=T0)
    new = make_post("Minor Update - 12-10-2026", 40, T0 + 14 * DAY)
    res = reg.update(steam_posts + [new], now=T0 + 14 * DAY)
    assert res.rolled_over
    assert (reg.state.baseline, reg.state.current) == ("2026-11-26", "2026-12-10")
    assert reg.state.history == ["2026-11-04"]
    # History is kept, not discarded.
    assert "2026-11-04" in reg.patches


def test_small_post_is_folded_not_rolled(steam_posts):
    reg = Registry()
    reg.update(steam_posts, now=T0)
    hot = make_post("Minor Update - 11-28-2026", 4, T0 + 2 * DAY)
    res = reg.update(steam_posts + [hot], now=T0 + 2 * DAY)
    assert not res.rolled_over and res.new_hotfixes == ["2026-11-28"]
    assert (reg.state.baseline, reg.state.current) == ("2026-11-04", "2026-11-26")
    assert reg.patches["2026-11-28"].folded_into == "2026-11-26"


def test_many_fixes_still_count_as_hotfix(steam_posts):
    # 30 lines, but only 3 are balance changes: with game data known, that is a hotfix.
    fixes = "".join(f"[p]- Hero{i}: Fixed bug {i}[/p]" for i in range(27))
    post = make_post("Minor Update - 11-28-2026", 3, T0 + 2 * DAY, extra=fixes)
    counter = lambda lines: sum(1 for ln in lines if ln.is_bullet and "Fixed" not in ln.text)  # noqa: E731
    reg = Registry(balance_counter=counter)
    res = reg.update(steam_posts + [post], now=T0 + 2 * DAY)
    assert res.new_hotfixes == ["2026-11-28"] and reg.state.current == "2026-11-26"
    # Without game data, every line counts and it would have rolled the baseline.
    assert Registry().update(steam_posts + [post], now=T0).new_patches[-1] == "2026-11-28"


def test_kind_override_from_config(steam_posts):
    hot = make_post("Minor Update - 11-28-2026", 4, T0 + 2 * DAY)
    reg = Registry(kind_overrides={"2026-11-28": "patch"})
    reg.update(steam_posts, now=T0)
    res = reg.update(steam_posts + [hot], now=T0 + 2 * DAY)
    assert res.rolled_over and reg.state.current == "2026-11-28"


def test_overrides_file(tmp_path):
    from deadtrack.overrides import load_overrides
    p = tmp_path / "o.yaml"
    p.write_text("aliases:\n  heroes: {Grey: Grey Talon}\nlabels:\n  - patch: 2026-11-26\n    line: 'Kelvin: Ice'\n"
                 "    label: nerf\nkinds:\n  2026-11-28: hotfix\n", encoding="utf-8")
    o = load_overrides(p)
    assert o.hero_aliases == {"Grey": "Grey Talon"} and o.labels[0].label == "nerf" and o.kinds == {"2026-11-28": "hotfix"}
    p.write_text("labels:\n  - {patch: x, line: y, label: great}\n", encoding="utf-8")
    import pytest
    with pytest.raises(ValueError):
        load_overrides(p)
    assert load_overrides(tmp_path / "missing.yaml").labels == []


def test_old_posts_never_backfilled(steam_posts):
    reg = Registry()
    reg.update(steam_posts, now=T0)
    old = make_post("Minor Update - 10-14-2026", 30, T0 - 43 * DAY)
    reg.update(steam_posts + [old], now=T0 + DAY)
    assert "2026-10-14" not in reg.patches


def test_kind_override_survives_edits_and_round_trip(steam_posts, tmp_path):
    reg = Registry()
    reg.update(steam_posts, now=T0)
    hot = make_post("Minor Update - 11-28-2026", 4, T0 + 2 * DAY)
    reg.update(steam_posts + [hot], now=T0 + 2 * DAY)
    reg.set_kind("2026-11-28", "patch")
    bigger = replace(hot, body=hot.body + "[p]- X: y from 1 to 2[/p]")
    reg.update(steam_posts + [bigger], now=T0 + 3 * DAY)
    assert reg.patches["2026-11-28"].kind == "patch"

    store = Store(tmp_path)
    store.save_registry(reg)
    again = store.load_registry(10)
    assert again.state == reg.state
    assert again.patches["2026-11-28"].kind_locked
    assert again.patches["2026-11-26"].lines == reg.patches["2026-11-26"].lines
