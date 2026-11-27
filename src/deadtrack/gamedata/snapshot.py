"""Reduce a client version's heroes and items to gameplay values only.

Most client builds change no gameplay at all (11 of the 12 builds between the
11-04 and 11-26 patches changed nothing), so builds are compared by value, not
by version number. Cosmetic and UI fields (images, sounds, text, CSS) are left
out so they cannot create false "changes".
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Iterable

ITEM_FIELDS = ("cost", "item_tier", "item_slot_type", "shopable", "disabled", "properties", "weapon_info", "upgrades")
HERO_FIELDS = (
    "starting_stats",
    "scaling_stats",
    "level_info",
    "purchase_bonuses",
    "standard_level_up_upgrades",
    "disabled",
    "player_selectable",
    "in_development",
    "items",
)
# Substrings of flattened keys that are presentation, not gameplay.
SKIP = (
    "image", "icon", "svg", "png", "webp", "description", "tooltip", "label", "css_class",
    "model", "sound", "postfix", "prefix", "localized", "color", "conditional", "display",
    "velocityvolscale", "velocitypitchscale",
)


def _flat(o: Any, pre: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    if isinstance(o, dict):
        for k, v in o.items():
            out.update(_flat(v, f"{pre}.{k}" if pre else str(k)))
    elif isinstance(o, list):
        for i, v in enumerate(o):
            out.update(_flat(v, f"{pre}[{i}]"))
    else:
        out[pre] = o
    return out


def _keep(path: str) -> bool:
    low = path.lower()
    return not any(s in low for s in SKIP)


@dataclass(frozen=True)
class Entity:
    kind: str  # "hero", "ability", "weapon", "upgrade"
    class_name: str
    id: int
    name: str
    values: dict[str, Any]


def entities(heroes: Iterable[dict], items: Iterable[dict]) -> list[Entity]:
    out = []
    for h in heroes:
        vals = {k: v for k, v in _flat({f: h.get(f) for f in HERO_FIELDS}).items() if _keep(k)}
        out.append(Entity("hero", h["class_name"], int(h["id"]), h.get("name") or h["class_name"], vals))
    for i in items:
        vals = {k: v for k, v in _flat({f: i.get(f) for f in ITEM_FIELDS}).items() if _keep(k)}
        out.append(Entity(i["type"], i["class_name"], int(i["id"]), i.get("name") or i["class_name"], vals))
    return out


def gameplay_values(heroes: Iterable[dict], items: Iterable[dict]) -> dict[str, Any]:
    """Flat map "kind|class_name|path" -> value."""
    vals: dict[str, Any] = {}
    for e in entities(heroes, items):
        for k, v in e.values.items():
            vals[f"{e.kind}|{e.class_name}|{k}"] = v
    return vals


def fingerprint(values: dict[str, Any]) -> str:
    blob = json.dumps(values, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def is_active_hero(h: dict) -> bool:
    # ``in_development`` stays true on some released heroes (Violet, Baba in
    # 6871), so the release state decides.
    if not h.get("player_selectable") or h.get("disabled") or h.get("prerelease_only"):
        return False
    state = h.get("development_state")
    return state == "release" if state else not h.get("in_development")


def summary(heroes: list[dict], items: list[dict]) -> dict[str, int]:
    shop = [i for i in items if i.get("type") == "upgrade" and i.get("shopable") and not i.get("disabled")]
    return {
        "heroes_active": sum(1 for h in heroes if is_active_hero(h)),
        "shop_items": len(shop),
        "shop_items_by_tier": {str(t): sum(1 for i in shop if i.get("item_tier") == t) for t in range(1, 6)},
        "abilities": sum(1 for i in items if i.get("type") == "ability"),
    }
