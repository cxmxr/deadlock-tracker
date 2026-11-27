"""Player-facing value changes between two client versions.

Each change is tied to who it affects (a hero, one of their abilities or
their weapon, or a shop item) and given a readable label from the game's own
property labels where it has one ("Cooldown", "Cast Range").

Not compared:
- presentation fields (images, text, sounds);
- weapon stats the game derives from others (DPS, damage per magazine);
- inactive heroes and items that are not in the shop.

A property that changes on at least half of all heroes ("Hero base health
reduced by 8%") is reported once as a global change, not per hero.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Iterable

from ..patches.lexicon import humanize, polarity
from .snapshot import is_active_hero

DERIVED_WEAPON = ("per_second", "per_magazine", "with_reload")
WEAPON_SKIP = ("bullet_whiz_distance", "can_zoom", "bullet_inherit_shooter_velocity_scale")
GLOBAL_SHARE = 0.5


def _num(v: Any) -> float | None:
    if isinstance(v, bool):
        return float(v)
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        s = v.strip().rstrip("msx%").strip()
        try:
            return float(s)
        except ValueError:
            return None
    return None


@dataclass(frozen=True)
class Value:
    key: str
    label: str
    value: Any
    mode: str = "normal"  # "street_brawl" for Street Brawl-only values


@dataclass
class ValueChange:
    key: str
    label: str
    old: Any
    new: Any
    mode: str = "normal"
    label_guess: str = "changed"  # buff / nerf / changed, from the label's polarity

    @property
    def old_num(self) -> float | None:
        return _num(self.old)

    @property
    def new_num(self) -> float | None:
        return _num(self.new)


@dataclass
class EntityDiff:
    kind: str  # "hero", "ability", "weapon", "item"
    name: str
    hero: str | None  # owner, for abilities and weapons
    changes: list[ValueChange] = field(default_factory=list)


@dataclass
class GlobalChange:
    key: str
    label: str
    heroes_changed: int
    heroes_total: int
    examples: list[tuple[str, Any, Any]] = field(default_factory=list)


@dataclass
class GameDiff:
    from_version: int
    to_version: int
    entities: list[EntityDiff] = field(default_factory=list)
    global_changes: list[GlobalChange] = field(default_factory=list)
    added: list[dict] = field(default_factory=list)  # {"kind", "name", "hero"?}
    removed: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


# -- value extraction -----------------------------------------------------------
def _prop_values(props: dict[str, Any], prefix: str = "") -> list[Value]:
    out = []
    for name, p in (props or {}).items():
        if not isinstance(p, dict):
            continue
        label = p.get("label") or humanize(name)
        for vk, mode in (("value", "normal"), ("street_brawl_value", "street_brawl")):
            if vk in p and p[vk] is not None:
                out.append(Value(f"{prefix}prop.{name}.{vk}", f"{label}", p[vk], mode))
        sf = p.get("scale_function") or {}
        if isinstance(sf, dict) and sf.get("stat_scale") is not None:
            out.append(Value(f"{prefix}prop.{name}.scale", f"{label} spirit scaling", sf["stat_scale"]))
    return out


def _upgrade_values(upgrades: list[dict] | None, props: dict[str, Any]) -> list[Value]:
    out = []
    for t, up in enumerate(upgrades or [], start=1):
        for pu in up.get("property_upgrades") or []:
            name = pu.get("name")
            label = (props.get(name) or {}).get("label") if isinstance(props.get(name), dict) else None
            out.append(Value(f"T{t}.{name}", f"T{t} {label or humanize(name)}", pu.get("bonus")))
    return out


def hero_values(h: dict) -> list[Value]:
    out = []
    for k, v in (h.get("starting_stats") or {}).items():
        out.append(Value(f"start.{k}", humanize(k), v.get("value") if isinstance(v, dict) else v))
    for k, v in (h.get("scaling_stats") or {}).items():
        out.append(Value(f"scaling.{k}", humanize(k.lstrip("E")) + " scaling",
                         v.get("scale") if isinstance(v, dict) else v))
    for k, v in (h.get("standard_level_up_upgrades") or {}).items():
        short = k.replace("MODIFIER_VALUE_", "").replace("_FROM_LEVEL", "")
        out.append(Value(f"boon.{k}", humanize(short) + " per boon", v))
    return out


def ability_values(i: dict) -> list[Value]:
    props = i.get("properties") or {}
    return _prop_values(props) + _upgrade_values(i.get("upgrades"), props)


def weapon_values(i: dict) -> list[Value]:
    out = _prop_values(i.get("properties") or {})
    for k, v in (i.get("weapon_info") or {}).items():
        if isinstance(v, (dict, list)) or k in WEAPON_SKIP or any(d in k for d in DERIVED_WEAPON):
            continue
        out.append(Value(f"weapon.{k}", humanize(k), v))
    return out


def item_values(i: dict) -> list[Value]:
    out = [Value("cost", "cost", i.get("cost"))]
    return out + _prop_values(i.get("properties") or {})


def _guess(label: str, old: Any, new: Any) -> str:
    a, b = _num(old), _num(new)
    if a is None or b is None or a == b:
        return "changed"
    pol, _ = polarity(label)
    if pol is None:
        return "changed"
    neg = a <= 0 and b <= 0
    d = (abs(b) > abs(a)) - (abs(b) < abs(a)) if neg else (b > a) - (b < a)
    if neg:
        pol = +1
    return "buff" if d * pol > 0 else "nerf"


def _entities(heroes: Iterable[dict], items: Iterable[dict]) -> dict[tuple[str, str], tuple[str, str | None, list[Value]]]:
    heroes, items = list(heroes), list(items)
    active = {h["id"]: h for h in heroes if is_active_hero(h)}
    out: dict[tuple[str, str], tuple[str, str | None, list[Value]]] = {}
    for h in active.values():
        out[("hero", h["class_name"])] = (h["name"], None, hero_values(h))
    for i in items:
        t, owner = i.get("type"), active.get(i.get("hero"))
        if t == "ability" and owner and i.get("name"):
            out[("ability", i["class_name"])] = (i["name"], owner["name"], ability_values(i))
        elif t == "weapon" and owner:
            out[("weapon", i["class_name"])] = (i.get("name") or "weapon", owner["name"], weapon_values(i))
        elif t == "upgrade" and i.get("shopable") and not i.get("disabled") and i.get("name"):
            out[("item", i["class_name"])] = (i["name"], None, item_values(i))
    return out


def diff_versions(from_v: int, old: tuple[list, list], to_v: int, new: tuple[list, list]) -> GameDiff:
    a, b = _entities(*old), _entities(*new)
    gd = GameDiff(from_v, to_v)
    for k in sorted(b.keys() - a.keys()):
        name, hero, _ = b[k]
        gd.added.append({"kind": k[0], "name": name, "hero": hero})
    for k in sorted(a.keys() - b.keys()):
        name, hero, _ = a[k]
        gd.removed.append({"kind": k[0], "name": name, "hero": hero})

    raw: list[EntityDiff] = []
    for k in sorted(a.keys() & b.keys()):
        name, hero, va = a[k]
        _, _, vb = b[k]
        da = {v.key: v for v in va}
        db = {v.key: v for v in vb}
        ed = EntityDiff(k[0], name, hero)
        for key in sorted(da.keys() | db.keys()):
            x, y = da.get(key), db.get(key)
            if (x.value if x else None) == (y.value if y else None):
                continue
            ref = y or x
            ed.changes.append(ValueChange(key, ref.label, x.value if x else None, y.value if y else None,
                                          ref.mode, _guess(ref.label, x.value if x else None, y.value if y else None)))
        if ed.changes:
            raw.append(ed)

    # Pull out hero properties that changed on at least half of all heroes.
    n_heroes = sum(1 for k in b if k[0] == "hero")
    per_key: dict[str, list[tuple[str, Any, Any]]] = {}
    for ed in raw:
        if ed.kind == "hero":
            for c in ed.changes:
                per_key.setdefault(c.key, []).append((ed.name, c.old, c.new))
    global_keys = {k for k, v in per_key.items() if n_heroes and len(v) / n_heroes >= GLOBAL_SHARE}
    typical: dict[str, tuple[float | None, float | None]] = {}
    for k in sorted(global_keys):
        label = next(c.label for ed in raw if ed.kind == "hero" for c in ed.changes if c.key == k)
        gd.global_changes.append(GlobalChange(k, label, len(per_key[k]), n_heroes, per_key[k][:3]))
        typical[k] = (_median([_ratio(o, n) for _, o, n in per_key[k]]),
                      _median([_delta(o, n) for _, o, n in per_key[k]]))
    for ed in raw:
        if ed.kind == "hero":
            # A hero who moved differently from everyone else (Holliday's bullet
            # growth went down while the global change raised it) keeps the change.
            ed.changes = [c for c in ed.changes if c.key not in global_keys or _off_trend(c, *typical[c.key])]
        if ed.changes:
            gd.entities.append(ed)
    return gd


def _ratio(old: Any, new: Any) -> float | None:
    a, b = _num(old), _num(new)
    if a is None or b is None or a == 0:
        return None
    return b / a


def _delta(old: Any, new: Any) -> float | None:
    a, b = _num(old), _num(new)
    return None if a is None or b is None else b - a


def _median(xs: list[float | None]) -> float | None:
    vals = sorted(x for x in xs if x is not None)
    return vals[len(vals) // 2] if vals else None


def _off_trend(c: ValueChange, ratio: float | None, delta: float | None, tol: float = 0.01) -> bool:
    """True unless the change matches the typical change, as a ratio or as an amount."""
    r, d = _ratio(c.old, c.new), _delta(c.old, c.new)
    same_ratio = r is not None and ratio is not None and abs(r - ratio) <= tol * abs(ratio)
    same_delta = d is not None and delta is not None and abs(d - delta) <= tol * max(abs(delta), 1e-9)
    return not (same_ratio or same_delta)
