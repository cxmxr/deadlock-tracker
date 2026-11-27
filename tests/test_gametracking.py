import time

from deadtrack.live.steam import _newer
from deadtrack.render.dashboard import latest_update_value
from deadtrack.sources.gametracking import (BuildUpdate, EntityEdits, ValueEdit, block_names, category, describe_edit,
                                            enclosing_path, parse_patch, summarize)

# Shape of scripts/abilities.vdata (KV3), trimmed.
FILE = """citadel_ability_zipline_boost =
{
\t_class = "citadel_ability_zipline_boost"
\tm_iMaxLevel = 1
\tm_AbilityBehaviorsBits = "BEHAVIOR_NO_TARGET | CITADEL_ABILITY_BEHAVIOR_MOVEMENT | CITADEL_ABILITY_BEHAVIOR_NON_COMBAT"
\tm_mapAbilityProperties =
\t{
\t\tAbilityCooldown =
\t\t{
\t\t\tm_strValue = "22"
\t\t}
\t}
}
upgrade_healbane =
{
\tm_iItemTier = 2
}
""".splitlines()

PATCH = """@@ -3,9 +3,9 @@
 \t_class = "citadel_ability_zipline_boost"
 \tm_iMaxLevel = 1
-\tm_AbilityBehaviorsBits = "BEHAVIOR_NO_TARGET | CITADEL_ABILITY_BEHAVIOR_MOVEMENT"
+\tm_AbilityBehaviorsBits = "BEHAVIOR_NO_TARGET | CITADEL_ABILITY_BEHAVIOR_MOVEMENT | CITADEL_ABILITY_BEHAVIOR_NON_COMBAT"
 \tm_mapAbilityProperties =
 \t{
 \t\tAbilityCooldown =
 \t\t{
-\t\t\tm_strValue = "20"
+\t\t\tm_strValue = "22"
 \t\t}"""


def test_enclosing_path_finds_blocks():
    assert enclosing_path(FILE, 9) == ["citadel_ability_zipline_boost", "m_mapAbilityProperties", "AbilityCooldown"]
    assert enclosing_path(FILE, 15) == ["upgrade_healbane"]


def test_patch_becomes_readable_edits():
    edits = parse_patch(PATCH, FILE)
    assert [p[0] for p, _ in edits] == ["citadel_ability_zipline_boost"] * 2
    flags, cd = (e for _, e in edits)
    assert describe_edit(flags) == "ability behaviors flags: + non combat"
    assert describe_edit(cd) == 'abilitycooldown: "20" → "22"'.replace("abilitycooldown", "ability cooldown")


def test_categories_and_summaries():
    assert category("game/citadel/steam.inf") is None and category("manifests/manifest_1.txt") is None
    assert category("game/citadel/pak01_dir/scripts/abilities.vdata") == "gameplay data"
    assert category("DumpSource2/convars.txt") == "engine/code"
    bump = BuildUpdate(6873, "s", "2026-11-27T05:29:43Z", "u")
    assert summarize(bump) == "Version bump only, no files changed"
    cfg = BuildUpdate(6872, "s", "t", "u", {"gameplay data": 1}, other_files=["game/citadel/pak01_dir/scripts/regions.txt"])
    assert summarize(cfg) == "Game config: regions.txt"
    many = BuildUpdate(6868, "s", "t", "u", {"gameplay data": 1}, [
        EntityEdits("heroes.vdata", f"hero_{i}", f"Hero {i}", None, "hero", [ValueEdit([], "Weight", None, "0.0")])
        for i in range(10)])
    assert summarize(many) == "Game data: 10 entries (weight: added 0.0)"


def test_shared_abilities_have_no_hero():
    heroes = [{"id": 1, "name": "A", "class_name": "hero_a", "items": {"s1": "ab_a", "j": "citadel_ability_jump"}},
              {"id": 2, "name": "B", "class_name": "hero_b", "items": {"s1": "ab_b", "j": "citadel_ability_jump"}}]
    items = [{"class_name": "ab_a", "name": "Zap", "type": "ability", "hero": 1},
             {"class_name": "citadel_ability_jump", "name": "Jump", "type": "ability", "hero": 1}]
    names = block_names(heroes, items)
    assert names["ab_a"]["hero"] == "A" and names["citadel_ability_jump"]["hero"] is None


def test_steam_build_ordering():
    assert _newer("26966428", "26965464") and not _newer("26965464", "26966428") and _newer("1", None)


def test_latest_update_field():
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    meta = {"builds": [
        {"client_version": 6875, "committed_at": now, "summary": "Game data: Zipline Boost (+ non combat)",
         "is_patch_build": False, "after_current_patch": True},
        {"client_version": 6873, "committed_at": now, "summary": "Version bump only", "is_patch_build": False,
         "after_current_patch": True}]}
    v = latest_update_value(meta)
    assert "Build **6875**" in v and "no patch notes" in v and "Zipline Boost" in v and "2 builds since this patch" in v
    assert latest_update_value({"builds": []}) is None
