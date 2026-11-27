"""Names the patch notes use: heroes, their abilities, and shop items.

Built from one client version's game data. Lookups are case- and
punctuation-insensitive, accept aliases ("Doorman", "Danny"), and fall back
to a close fuzzy match for typos in the notes ("Shadow Tranformation").
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from typing import Any, Iterable

from .snapshot import is_active_hero

# Short forms Valve uses in notes. Extendable from overrides.yaml.
DEFAULT_HERO_ALIASES = {
    "danny": "Deadman Danny",
    "doorman": "The Doorman",
    "mo and krill": "Mo & Krill",
    "talon": "Grey Talon",
    "geist": "Lady Geist",
}
FUZZY_CUTOFF = 0.86


def norm(s: str) -> str:
    s = s.casefold().replace("’", "'").replace("&", " and ")
    s = re.sub(r"[^a-z0-9' ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


@dataclass
class HeroInfo:
    id: int
    name: str
    abilities: dict[str, str] = field(default_factory=dict)  # display name -> class_name
    icon: str | None = None  # image URL


@dataclass
class ItemInfo:
    id: int
    name: str
    class_name: str
    tier: int | None
    slot: str | None
    shopable: bool
    icon: str | None = None


@dataclass
class Catalog:
    client_version: int
    heroes: dict[str, HeroInfo]  # by display name
    items: dict[str, ItemInfo]  # by display name (upgrades only)
    hero_aliases: dict[str, str] = field(default_factory=dict)  # norm alias -> hero name
    item_aliases: dict[str, str] = field(default_factory=dict)
    # Abilities with no hero in the game data (e.g. Silver's wolf-form kit).
    unowned_abilities: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._hero_keys: dict[str, str] = {}
        for name in self.heroes:
            self._hero_keys[norm(name)] = name
            if name.lower().startswith("the "):
                self._hero_keys[norm(name[4:])] = name
        for a, name in {**DEFAULT_HERO_ALIASES, **self.hero_aliases}.items():
            if name in self.heroes:
                self._hero_keys[norm(a)] = name
        self._item_keys = {norm(n): n for n in self.items}
        for a, name in self.item_aliases.items():
            if name in self.items:
                self._item_keys[norm(a)] = name
        self._ability_keys = {
            h: {norm(a): a for a in info.abilities} for h, info in self.heroes.items()
        }
        self._unowned_keys = {norm(a): a for a in self.unowned_abilities}

    # -- exact-or-fuzzy lookups ------------------------------------------
    @staticmethod
    def _find(keys: dict[str, str], text: str, fuzzy: bool) -> str | None:
        k = norm(text)
        if not k:
            return None
        if k in keys:
            return keys[k]
        if fuzzy:
            m = difflib.get_close_matches(k, keys.keys(), n=1, cutoff=FUZZY_CUTOFF)
            if m:
                return keys[m[0]]
        return None

    def hero(self, text: str, fuzzy: bool = True) -> str | None:
        return self._find(self._hero_keys, text, fuzzy)

    def item(self, text: str, fuzzy: bool = True) -> str | None:
        return self._find(self._item_keys, text, fuzzy)

    def ability(self, hero: str, text: str, fuzzy: bool = True) -> str | None:
        found = self._find(self._ability_keys.get(hero, {}), text, fuzzy)
        # Only after the hero's own kit, and exact only: unowned names are generic.
        return found or self._find(self._unowned_keys, text, fuzzy=False)

    def _leading(self, keys: dict[str, str], text: str) -> tuple[str, str] | None:
        """Longest known name at the start of ``text``; returns (name, rest)."""
        words = text.split()
        for n in range(min(5, len(words) - 1), 0, -1):
            head = " ".join(words[:n])
            k = norm(head)
            if k in keys:
                return keys[k], " ".join(words[n:])
        return None

    def leading_hero(self, text: str) -> tuple[str, str] | None:
        return self._leading(self._hero_keys, text)

    def leading_item(self, text: str) -> tuple[str, str] | None:
        return self._leading(self._item_keys, text)

    def leading_ability(self, hero: str, text: str) -> tuple[str, str] | None:
        return self._leading(self._ability_keys.get(hero, {}), text)

    # -- persistence -----------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        return {
            "client_version": self.client_version,
            "heroes": {n: {"id": h.id, "abilities": h.abilities, "icon": h.icon} for n, h in self.heroes.items()},
            "items": {n: {"id": i.id, "class_name": i.class_name, "tier": i.tier, "slot": i.slot,
                          "shopable": i.shopable, "icon": i.icon} for n, i in self.items.items()},
            "unowned_abilities": sorted(self.unowned_abilities),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any], hero_aliases: dict[str, str] | None = None,
                  item_aliases: dict[str, str] | None = None) -> "Catalog":
        heroes = {n: HeroInfo(x["id"], n, dict(x["abilities"]), x.get("icon")) for n, x in d["heroes"].items()}
        items = {n: ItemInfo(x["id"], n, x["class_name"], x["tier"], x["slot"], x["shopable"], x.get("icon"))
                 for n, x in d["items"].items()}
        return cls(d["client_version"], heroes, items, dict(hero_aliases or {}), dict(item_aliases or {}),
                   list(d.get("unowned_abilities", [])))


def build_catalog(client_version: int, heroes: Iterable[dict], items: Iterable[dict]) -> Catalog:
    items = list(items)
    by_class = {i["class_name"]: i for i in items}
    hero_rows = [h for h in heroes if is_active_hero(h)]
    out_heroes: dict[str, HeroInfo] = {}
    for h in hero_rows:
        abilities: dict[str, str] = {}
        slots = h.get("items") or {}
        for slot, cls_name in slots.items():
            it = by_class.get(cls_name)
            if it and it.get("name") and (slot.startswith("signature") or slot.startswith("weapon")):
                abilities[it["name"]] = cls_name
        for it in items:
            if it.get("type") == "ability" and it.get("hero") == h["id"] and it.get("name"):
                abilities.setdefault(it["name"], it["class_name"])
        img = h.get("images") or {}
        out_heroes[h["name"]] = HeroInfo(int(h["id"]), h["name"], abilities,
                                         img.get("icon_image_small_webp") or img.get("icon_image_small"))
    out_items = {}
    for it in items:
        if it.get("type") != "upgrade" or not it.get("name") or it.get("disabled"):
            continue
        out_items.setdefault(it["name"], ItemInfo(int(it["id"]), it["name"], it["class_name"],
                                                  it.get("item_tier"), it.get("item_slot_type"),
                                                  bool(it.get("shopable")),
                                                  it.get("shop_image_webp") or it.get("image_webp") or it.get("image")))
    unowned = sorted({it["name"] for it in items
                      if it.get("type") == "ability" and it.get("name") and not it.get("hero") and not it.get("heroes")})
    return Catalog(client_version, out_heroes, out_items, unowned_abilities=unowned)
