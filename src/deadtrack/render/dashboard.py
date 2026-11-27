"""The one dashboard message in the channel, as raw Discord JSON.

Raw JSON (not discord.py objects) so the live bot and the autonomous GitHub
run build exactly the same message. The "Status" field carries the lease:

    🟢 Live · buttons work until <t:1795740000:t>     (live bot owns it)
    ⚪ Auto-updating · buttons need the live bot       (autonomous run)

The autonomous run reads that field and leaves the message alone while a
live lease is still valid.
"""
from __future__ import annotations

import re
import time
from datetime import datetime
from typing import Any

STATUS_FIELD = "Status"
LIVE_RE = re.compile(r"🟢.*?<t:(\d+):")
IMAGE_NAME = "dashboard.png"
EMBED_COLOR = 0xE0B04F

# custom_ids the live bot answers; they never change, so buttons keep working
# across restarts.
BTN_HEROES = "dt:heroes"
BTN_ITEMS = "dt:items"
BTN_CHANGES = "dt:changes"
BTN_ACTIVITY = "dt:activity"


def lease_until(message: dict[str, Any]) -> int | None:
    """Unix time the live bot's claim ends, or None if it does not hold one."""
    for e in message.get("embeds") or []:
        for f in e.get("fields") or []:
            if f.get("name") == STATUS_FIELD:
                m = LIVE_RE.search(f.get("value") or "")
                if m:
                    return int(m.group(1))
    return None


def live_lease_valid(message: dict[str, Any], now: float | None = None) -> bool:
    t = lease_until(message)
    return t is not None and t > (now if now is not None else time.time())


def _names(rows: list, n: int, fmt) -> str:
    return "\n".join(fmt(r) for r in rows[:n]) or "—"


def status_value(mode: str, until: int | None = None) -> str:
    if mode == "live" and until:
        return f"🟢 Live · buttons work until <t:{until}:t>"
    if mode == "auto":
        return "⚪ Auto-updating · buttons return when the live bot is on"
    return "⚫ Offline · showing the last update"


def latest_update_value(meta: dict[str, Any]) -> str | None:
    """'Build 6875 · <t:…:R> · no patch notes' + what changed, for the newest build."""
    builds = meta.get("builds") or []
    if not builds:
        return None
    b = builds[0]
    ts = int(datetime.fromisoformat(b["committed_at"].replace("Z", "+00:00")).timestamp())
    notes = "patch notes" if b.get("is_patch_build") else "no patch notes"
    lines = [f"Build **{b['client_version']}** · <t:{ts}:R> · {notes}"]
    if not b.get("is_patch_build"):
        lines.append(b["summary"][:300])
    since = [x for x in builds if x.get("after_current_patch")]
    if len(since) > 1:
        lines.append(f"*{len(since)} builds since this patch · details under What changed*")
    return "\n".join(lines)[:1024]


def build_embed(meta: dict[str, Any], changes: dict[str, Any] | None, mode: str, until: int | None,
                bracket: str = "ranked") -> dict[str, Any]:
    cur, base = meta["patches"]["current"], meta["patches"].get("baseline")
    samp = meta.get("samples", {}).get(bracket, {}).get("current", {})
    L = meta.get("lists", {}).get(bracket, {})
    lines = []
    head = f"Compared with **{base['title']}**" if base else ""
    n = samp.get("approx_matches")
    if n is not None:
        head += f" · ~{n:,} ranked matches so far" + (" · *provisional*" if samp.get("provisional") else "")
    lines.append(head)
    if changes:
        h, it = changes["summary"].get("heroes", {}), changes["summary"].get("items", {})
        lines.append(f"Heroes: ▲ {h.get('buffed', 0)} buffed · ▼ {h.get('nerfed', 0)} nerfed · "
                     f"◆ {h.get('mixed', 0)} mixed · ✚ {h.get('reworked', 0)} reworked")
        unl = changes["summary"].get("unlisted_entities") or 0
        lines.append(f"Items: ▲ {it.get('buffed', 0)} · ▼ {it.get('nerfed', 0)}"
                     + (f" · ❔ {unl} changed without notes" if unl else ""))
    rising = _names(L.get("risers", []), 3, lambda r: f"▲ {r[0]} {r[1]:+.1f}")
    falling = _names(L.get("fallers", []), 3, lambda r: f"▼ {r[0]} {r[1]:+.1f}")
    banned = _names(L.get("most_banned", []), 3, lambda r: f"{r[0]} {100 * r[1]:.0f}%")
    gen = meta.get("generated_at")
    embed = {
        "title": f"DEADLOCK · {cur['title']}",
        "description": "\n".join(lines)[:4000],
        "color": EMBED_COLOR,
        "fields": [
            {"name": "Rising", "value": rising, "inline": True},
            {"name": "Falling", "value": falling, "inline": True},
            {"name": "Most banned", "value": banned, "inline": True},
            *([{"name": "Latest game update", "value": latest_update_value(meta), "inline": False}]
              if latest_update_value(meta) else []),
            {"name": STATUS_FIELD, "value": status_value(mode, until), "inline": False},
        ],
        "image": {"url": f"attachment://{IMAGE_NAME}"},
        "footer": {"text": "Stats: deadlock-api.com · Notes: Steam · Not affiliated with Valve · Stats updated"},
    }
    if gen:
        embed["timestamp"] = datetime.fromisoformat(gen).isoformat()
    return embed


def build_components(mode: str, pages_url: str) -> list[dict[str, Any]]:
    browser = {"type": 2, "style": 5, "label": "Browser ↗", "url": pages_url}
    if mode != "live":
        return [{"type": 1, "components": [browser]}]
    return [{"type": 1, "components": [
        {"type": 2, "style": 1, "label": "Heroes", "custom_id": BTN_HEROES},
        {"type": 2, "style": 1, "label": "Items", "custom_id": BTN_ITEMS},
        {"type": 2, "style": 1, "label": "What changed", "custom_id": BTN_CHANGES},
        {"type": 2, "style": 2, "label": "Open dashboard", "custom_id": BTN_ACTIVITY},
        browser,
    ]}]
