"""Which direction of a stat helps its owner.

Checked in order; the first match wins, so specific phrases come before the
words they contain ("cooldown reduction" before "cooldown", "self damage" and
"time to max stacks" before "damage" and "stacks").

+1: higher helps (damage, range, duration ...)
-1: lower helps (cooldown, cost, cast/arm/cycle time ...)
"""
from __future__ import annotations

import re

_RULES: list[tuple[str, int]] = [
    # Unclear on purpose: an "extension" of a timer can help either side.
    (r"\bextension\b", 0),
    # Reductions applied by you, or to your cooldowns: more is better.
    (r"\b(cooldown|cd) reduction\b", +1),
    (r"\b(damage|resist(ance)?|armor|healing|heal) reduction\b", +1),
    (r"\breduction\b", +1),
    # Costs to yourself.
    (r"\bself[- ]?damage\b|\bdamage taken\b|\bpenalt(y|ies)\b", -1),
    (r"\bspread\b|\brecoil\b|\bair drag\b", -1),
    # Time-to-do-something: faster is better. Durations are handled below.
    (r"\btimes?\b(?! *duration)|\bcycle\b|\bdelay\b|\bwind[- ]?up\b|\bcast point\b|\blockout\b|\bfuse\b", -1),
    (r"\bcooldowns?\b|\bcd\b|\bcost\b|\bprice\b", -1),
    # Everything here: higher is better.
    (r"\bdamage\b|\bdps\b|\bhealth\b|\bhp\b|\bheal(s|ing)?\b|\bregen\b|\blife ?steal\b", +1),
    (r"\bresist(s|ance)?\b|\barmor\b|\bshield\b|\bbarrier\b", +1),
    (r"\brange\b|\bradius\b|\bwidth\b|\bsize\b|\barea\b|\bangle\b|\bdistance\b", +1),
    (r"\bduration\b|\bspeed\b|\bvelocity\b|\bfire rate\b|\bammo\b|\bclip\b|\bmagazine\b", +1),
    (r"\bcharges?\b|\bstacks?\b|\bscaling\b|\bspirit\b|\bamp\b|\bbonus\b|\bmultiplier\b", +1),
    (r"\bslow\b|\bstun\b|\bsilence\b|\broot\b|\bdisarm\b|\bknock ?(up|back)\b|\blift\b|\bpull\b", +1),
    (r"\bthreshold\b|\bchance\b|\bsouls?\b|\bgeneration\b|\bheadshot\b|\bcrit\b|\bboons?\b", +1),
]
_COMPILED = [(re.compile(p, re.I), s) for p, s in _RULES]


def polarity(text: str) -> tuple[int | None, str | None]:
    """(+1 | -1 | None, the phrase that decided it)."""
    for rx, sign in _COMPILED:
        m = rx.search(text)
        if m:
            return (sign or None), m.group(0).lower()
    return None, None


def humanize(name: str) -> str:
    """'AbilityCooldown' / 'max_move_speed' -> 'ability cooldown' / 'max move speed'."""
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name).replace("_", " ")
    return re.sub(r"\s+", " ", s).strip().lower()
