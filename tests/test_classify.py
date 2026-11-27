import json
from pathlib import Path

import pytest
from conftest import FIX

from deadtrack.gamedata.catalog import Catalog
from deadtrack.patches.classify import (LabelOverride, apply_overrides, balance_line_count, classify_patch,
                                        pair_direction, verdicts)
from deadtrack.patches.evaluate import load_gold, score
from deadtrack.patches.parse import parse_patch
from deadtrack.patches.registry import patch_id_for
from deadtrack.patches.text import Line, to_lines


@pytest.fixture(scope="module")
def cat() -> Catalog:
    return Catalog.from_dict(json.loads((FIX / "catalog_6871.json").read_text(encoding="utf-8")))


@pytest.fixture
def both(steam_posts, cat):
    out = {}
    for p in steam_posts:
        if "Minor Update" in p.title:
            pid = patch_id_for(p)
            out[pid] = classify_patch(parse_patch(pid, to_lines(p.body, p.body_format), cat))
    return out


def one(text: str, cat: Catalog, section: str = "Heroes"):
    return classify_patch(parse_patch("x", [Line(0, section, 1, text)], cat))[0]


def test_gold_precision_and_coverage(both):
    s = score(both["2026-11-04"] + both["2026-11-26"], load_gold(FIX / "gold_labels.txt"))
    assert s.labelled_bn >= 100
    assert s.precision >= 0.95, s.wrong  # plan target: at least 95% of buff/nerf labels right
    assert s.coverage >= 0.80, s.missed  # most true buffs/nerfs get a label rather than "changed"


@pytest.mark.parametrize("text,label", [
    ("Apollo: Riposte - T1 increased from -8s Cooldown to -9s", "buff"),  # bigger cooldown reduction
    ("Celeste: Shining Wonder - Slow reduced from -32% Movement to -28%", "nerf"),  # weaker slow
    ("Baba: Feed The Birds - Time To Max Stacks increased from 3.5s to 4s", "nerf"),
    ("Lady Geist: Essence Bomb - Self damage increased from 30% to 50%", "nerf"),
    ("Calico: Leaping Slash - T3 increased from 50% CD Reduction on Hero Hit to 60%", "buff"),
    ("Graves: Cycle rate increased by 5% (means fire rate is 5% less)", "nerf"),
    ("Graves: Ghouls now do 25% less damage to objectives", "nerf"),
    ("Baba: Granny Long Legs - Heavy Melee now takes less time to play out (0.1s difference)", "buff"),
    ("Warden: Willpower - T1 now also increases the barrier by +50", "buff"),
    ("Kelvin: Ice Path - Heroes that break a path piece now also break the adjacent pieces", "changed"),
    ("Sinclair: Vexing Bolt - No longer does reduced damage to objectives", "changed"),
    ("Ivy: Stone Form - T2 changed from \"-25s Cooldown\" to \"+0.75s Stun Duration\"", "changed"),
    ("Silver: Tail Whack - Fixed not hitting enemies hidden in Steam Vents", "fix"),
    ("Wraith: Telekinesis - The tooltip now shows which movement abilities it disables", "ui"),
])
def test_known_wordings(text, label, cat):
    assert one(text, cat).label == label


def test_parse_subjects(cat):
    c = one("Doorman: Luggage Cart - Fixed the cart being removed", cat)
    assert (c.subject, c.ability) == ("The Doorman", "Luggage Cart")
    c = one("Yamato: Shadow Tranformation - Fixed issues casting", cat)  # typo in the notes
    assert c.ability == "Shadow Transformation"
    c = one("Holliday: Crackshot spirit scaling reduced from 1.116 to 0.9", cat)
    assert (c.ability, c.label, c.old, c.new) == ("Crackshot", "nerf", [1.116], [0.9])
    c = one("Street Brawl: Cloak of Opportunity now also blocks Fear", cat, section="General")
    assert (c.subject_kind, c.subject, c.mode, c.label) == ("item", "Cloak of Opportunity", "street_brawl", "buff")
    c = one("Trooper damage against heroes increased by 10%", cat, section="General")
    assert (c.subject_kind, c.label, c.direction, c.delta_pct) == ("general", "changed", 1, 10.0)


def test_sub_bullets_inherit_parent(both):
    nov26 = {c.index: c for c in both["2026-11-26"]}
    child = nov26[117]  # "-- Doorman Door Recall no longer grants a charge"
    assert child.subject == "Restorative Locket" and child.label == "fix" and child.mentions == ["The Doorman"]


def test_pair_direction_rules():
    assert pair_direction([27], [28]) == (1, False)
    assert pair_direction([-32], [-28]) == (-1, True)
    assert pair_direction([0.5, 0.75, 1], [0.5, 1, 1.5]) == (1, False)
    assert pair_direction([15600, 234], [12500, 250]) == (None, False)  # mixed


def test_verdicts_and_rework(both):
    v = verdicts(both["2026-11-26"])
    assert v["Apollo"].verdict == "reworked" and v["Apollo"].reworked_abilities == ["Riposte"]
    assert v["Baba"].verdict == "mixed"
    assert v["Lady Geist"].verdict == "nerfed" and v["Lady Geist"].counts == {"nerf": 5}
    assert v["Healing Nova"].verdict == "buffed"
    assert v["Scourge"].verdict == "interface only"
    old = verdicts(both["2026-11-04"])
    assert old["Celeste"].verdict == "nerfed" and old["Mo & Krill"].verdict == "buffed"


def test_override_wins(both):
    cs = both["2026-11-26"]
    n = apply_overrides(cs, [LabelOverride("2026-11-26", "Kelvin: Ice Path - Heroes that break", "nerf", "enemy breaks more")])
    hit = next(c for c in cs if c.text.startswith("Kelvin: Ice Path - Heroes that break"))
    assert n == 1 and hit.label == "nerf" and hit.confidence == "manual"
    with pytest.raises(ValueError):
        apply_overrides(cs, [LabelOverride("2026-11-26", "Kelvin", "great", "")])


def test_balance_count_ignores_fixes_and_ui(both):
    cs = both["2026-11-26"]
    assert balance_line_count(cs) == sum(c.label in ("buff", "nerf", "changed", "new", "removed") for c in cs)
    assert balance_line_count([c for c in cs if c.label in ("fix", "ui")]) == 0
