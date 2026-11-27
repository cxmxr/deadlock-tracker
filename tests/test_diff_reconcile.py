import copy

from deadtrack.gamedata.diff import diff_versions
from deadtrack.patches.classify import Change
from deadtrack.patches.reconcile import reconcile

ACTIVE = {"player_selectable": True, "disabled": False, "development_state": "release"}


def hero(i, name, health=700, boon=30.0):
    return {"id": i, "class_name": f"hero_{name.lower()}", "name": name, **ACTIVE,
            "starting_stats": {"max_health": {"value": health}},
            "standard_level_up_upgrades": {"MODIFIER_VALUE_BASE_HEALTH_FROM_LEVEL": boon}}


def ability(i, hero_id, name, cd=20.0, t2=None):
    return {"id": i, "type": "ability", "class_name": f"ab_{i}", "name": name, "hero": hero_id,
            "properties": {"AbilityCooldown": {"value": cd, "label": "Cooldown", "postfix": "s"}},
            "upgrades": [{"property_upgrades": []}, {"property_upgrades": t2 or []}]}


def item(i, name, cost=800, cd="45", shop=True):
    return {"id": i, "type": "upgrade", "class_name": f"up_{i}", "name": name, "cost": cost, "shopable": shop,
            "properties": {"AbilityCooldown": {"value": cd, "label": "Cooldown"}}}


def weapon(i, hero_id, clip=10, dps=25.0):
    return {"id": i, "type": "weapon", "class_name": f"w_{i}", "name": "Gun", "hero": hero_id,
            "weapon_info": {"clip_size": clip, "damage_per_second_with_reload": dps}}


def world():
    heroes = [hero(1, "Alpha"), hero(2, "Bravo"), hero(3, "Charlie"), hero(4, "Delta")]
    items = [ability(10, 1, "Zap"), ability(11, 2, "Bonk"), ability(12, 3, "Quiet"),
             item(20, "Healbane"), item(21, "Old Item"), weapon(30, 1)]
    return heroes, items


def change(subject, text, kind="hero", ability=None, old=(), new=(), delta=None, label="nerf"):
    return Change("p", 0, "Heroes", text, kind, subject, ability, None, "normal", None, label, "high", "",
                  old=list(old), new=list(new), delta_pct=delta)


def test_diff_finds_changes_global_and_shop_status():
    h0, i0 = world()
    h1, i1 = copy.deepcopy((h0, i0))
    for h in h1:  # every hero: base health down 8%, boon health +2
        h["starting_stats"]["max_health"]["value"] = 644
        h["standard_level_up_upgrades"]["MODIFIER_VALUE_BASE_HEALTH_FROM_LEVEL"] += 2
    h1[1]["standard_level_up_upgrades"]["MODIFIER_VALUE_BASE_HEALTH_FROM_LEVEL"] = 36.0  # Bravo: extra
    i1[0]["properties"]["AbilityCooldown"]["value"] = 22.0  # Zap cooldown 20 -> 22
    i1[2]["properties"]["AbilityCooldown"]["value"] = 18.0  # Quiet: changed, not in notes
    i1[3]["cost"] = 1600  # Healbane
    i1[4]["shopable"] = False  # Old Item leaves the shop
    i1[5]["weapon_info"]["damage_per_second_with_reload"] = 30.0  # derived: ignored
    i1.append(item(22, "New Item"))

    gd = diff_versions(1, (h0, i0), 2, (h1, i1))
    assert {g.label for g in gd.global_changes} == {"max health", "base health per boon"}
    assert gd.added == [{"kind": "item", "name": "New Item", "hero": None}]
    assert gd.removed == [{"kind": "item", "name": "Old Item", "hero": None}]
    names = {(e.kind, e.name): e for e in gd.entities}
    assert ("weapon", "Gun") not in names  # only a derived stat changed
    assert [c.label for c in names[("hero", "Bravo")].changes] == ["base health per boon"]  # off the trend
    zap = names[("ability", "Zap")].changes[0]
    assert (zap.label, zap.old, zap.new, zap.label_guess) == ("Cooldown", 20.0, 22.0, "nerf")
    assert names[("item", "Healbane")].changes[0].label_guess == "nerf"  # cost up

    notes = [
        change("Alpha", "Alpha: Zap - Cooldown increased from 20s to 22s", ability="Zap", old=[20], new=[22]),
        change("Healbane", "Healbane: Cost increased from 800 to 1600", kind="item", old=[800], new=[1600]),
        change("Bravo", "Bravo: Health per boon increased by 20%", delta=20.0, label="buff"),
    ]
    rec = reconcile(notes, gd)
    assert (rec.confirmed_lines, rec.numeric_lines) == (3, 3)
    assert [(u.kind, u.name, u.verdict) for u in rec.unlisted] == [("ability", "Quiet", "buffed")]


def test_unlisted_ability_on_mentioned_hero():
    h0, i0 = world()
    h1, i1 = copy.deepcopy((h0, i0))
    i1[0]["properties"]["AbilityCooldown"]["value"] = 22.0
    i1[0]["upgrades"][1]["property_upgrades"] = [{"name": "AbilityCooldown", "bonus": "-5"}]
    gd = diff_versions(1, (h0, i0), 2, (h1, i1))
    # The notes talk about Alpha, but never name Zap: its change is unlisted.
    rec = reconcile([change("Alpha", "Alpha: Bullet damage increased by 5%", delta=5.0, label="buff")], gd)
    assert [(u.name, u.hero) for u in rec.unlisted] == [("Zap", "Alpha")]
    assert {c["label"] for c in rec.unlisted[0].changes} == {"Cooldown", "T2 Cooldown"}
