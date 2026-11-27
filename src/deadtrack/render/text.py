"""Embeds for the private (only-you-can-see) views behind the dashboard buttons
and slash commands. Pure functions of the meta snapshot and change reports.

Discord limits: description 4096 chars, 25 fields, 1024 chars per field.
Everything here stays under them.
"""
from __future__ import annotations

from typing import Any

from ..gamedata.catalog import norm

COLOR = 0xE0B04F
TIERS = ("S", "A", "B", "C", "D")
LABEL = {"buff": "▲", "nerf": "▼", "changed": "◆", "fix": "🔧", "new": "✚", "removed": "✖", "ui": "·"}
VERDICT = {"buffed": "▲", "nerfed": "▼", "mixed": "◆", "reworked": "✚", "changed": "◆", "fixes only": "🔧",
           "interface only": "·", "unlisted change": "❔"}
HERO_SORTS = {"tier": "Tier", "win": "Win rate", "pick": "Pick rate", "ban": "Ban rate", "change": "Change since patch"}
ITEM_SORTS = {"tier": "Tier", "vs": "vs same cost", "buy": "Buy rate", "change": "Change since patch"}
DESC_MAX = 4000


def pct(x: float | None, d: int = 1) -> str:
    return "–" if x is None else f"{100 * x:.{d}f}%"


def signed(x: float | None) -> str:
    return "–" if x is None else f"{x:+.1f}"


def _clip(s: str, n: int = DESC_MAX) -> str:
    return s if len(s) <= n else s[: n - 2] + "\n…"


def bracket_label(meta: dict, b: str) -> str:
    return next((x["label"] for x in meta["brackets"] if x["name"] == b), b)


def window_label(meta: dict, w: str) -> str:
    return f"{'this patch' if w == 'current' else 'previous patch'} ({meta['patches'][w]['id']})"


def _move(e: dict) -> str:
    m = e.get("movement")
    if not m:
        return ""
    return f" {signed(m['diff_points'])}{'●' if m['real'] else ''}"


def find(meta: dict, kind: str, name_or_id: str) -> dict | None:
    pool = meta["heroes" if kind == "hero" else "items"]
    if str(name_or_id) in pool:
        return pool[str(name_or_id)]
    key = norm(str(name_or_id))
    exact = [x for x in pool.values() if norm(x["name"]) == key]
    if exact:
        return exact[0]
    part = [x for x in pool.values() if key and key in norm(x["name"])]
    return part[0] if len(part) == 1 else None


def notice(meta: dict, bracket: str, window: str) -> str:
    s = meta.get("samples", {}).get(bracket, {}).get(window, {})
    if s.get("provisional"):
        return f"*Provisional: ~{s.get('approx_matches', 0):,} matches so far.*\n"
    return ""


# -- heroes ---------------------------------------------------------------------
def hero_rows(meta: dict, bracket: str, window: str) -> list[tuple[dict, dict, dict]]:
    out = []
    for h in meta["heroes"].values():
        e = h["brackets"].get(bracket) or {}
        r = e.get(window)
        if r:
            out.append((h, e, r))
    return out


def hero_list(meta: dict, bracket: str = "ranked", window: str = "current", sort: str = "tier") -> dict[str, Any]:
    rows = hero_rows(meta, bracket, window)
    key = {"tier": lambda x: x[2]["score_z"] or -9, "win": lambda x: x[2]["win_rate"],
           "pick": lambda x: x[2]["pick_rate"], "ban": lambda x: x[2]["ban_rate"] or 0,
           "change": lambda x: (x[1].get("movement") or {}).get("diff_points", -99)}[sort]
    rows.sort(key=key, reverse=True)
    lines = [notice(meta, bracket, window)]
    if sort == "tier":
        for t in TIERS:
            members = [x for x in rows if x[2]["tier"] == t]
            if members:
                lines.append(f"**{t}** · " + " · ".join(
                    f"{h['name']}{'?' if r['provisional'] else ''} {pct(r['win_rate'])}" for h, e, r in members))
    else:
        for i, (h, e, r) in enumerate(rows, 1):
            lines.append(f"`{i:>2}` **{r['tier']}** {h['name']} — {pct(r['win_rate'])} win · {pct(r['pick_rate'], 0)} pick"
                         f" · {pct(r['ban_rate'], 0)} ban{_move(e) if window == 'current' else ''}")
    lines.append("\n? = few games · ● = change beyond sampling noise · pick a hero below for details")
    return {"title": f"Hero tiers · {bracket_label(meta, bracket)} · {window_label(meta, window)}",
            "description": _clip("\n".join(x for x in lines if x is not None)), "color": COLOR}


def _patch_lines(changes: dict | None, name: str, limit: int = 12) -> str:
    if not changes:
        return ""
    lines = [c for c in changes.get("changes", []) if c["subject"] == name and c["label"] != "ui"]
    shown = "\n".join(f"{LABEL[c['label']]} {c['text'][:160]}" for c in lines[:limit])
    more = f"\n…and {len(lines) - limit} more" if len(lines) > limit else ""
    return (shown + more)[:1024]


def hero_detail(meta: dict, changes: dict[str, dict | None], key: str, bracket: str = "ranked") -> dict[str, Any] | None:
    h = find(meta, "hero", key)
    if not h:
        return None
    fields = []
    for b in meta["brackets"]:
        e = h["brackets"].get(b["name"])
        if not e:
            continue
        parts = []
        for w in ("current", "baseline"):
            r = e.get(w)
            if r:
                parts.append(f"**{'This' if w == 'current' else 'Prev.'} patch:** tier **{r['tier']}**"
                             f"{' (provisional)' if r['provisional'] else ''} · {pct(r['win_rate'])} win"
                             f" ±{196 * r['std_error']:.1f} · {pct(r['pick_rate'], 0)} pick · {pct(r['ban_rate'], 0)} ban"
                             f" · {r['games']:,} games")
        m = e.get("movement")
        if m:
            parts.append(f"Since the patch: **{signed(m['diff_points'])} pts** "
                         + ("(beyond sampling noise)" if m["real"] else "(within sampling noise)"))
        mu = (e.get("matchups") or {}).get("baseline") or (e.get("matchups") or {}).get("current")
        if mu and b["name"] == bracket:
            good = ", ".join(f"{x['enemy']} {signed(x['vs_own'])}" for x in mu["good_against"]) or "–"
            bad = ", ".join(f"{x['enemy']} {signed(x['vs_own'])}" for x in mu["struggles_against"]) or "–"
            parts.append(f"Good against: {good}\nStruggles against: {bad}")
        fields.append({"name": b["label"], "value": "\n".join(parts)[:1024], "inline": False})
    for role in ("current", "baseline"):
        v = (h.get("patch") or {}).get(role)
        txt = _patch_lines(changes.get(role), h["name"])
        if v or txt:
            title = meta["patches"][role]["title"]
            head = f"{VERDICT.get(v['verdict'], '')} {v['verdict']}" if v else ""
            fields.append({"name": f"{title} · {head}"[:256], "value": txt or "No lines.", "inline": False})
    return {"title": h["name"], "color": COLOR, "fields": fields[:25],
            "footer": {"text": "Win ± = 95% range · matchups: points above/below what both heroes' win rates predict"}}


# -- items ----------------------------------------------------------------------
def item_rows(meta: dict, bracket: str, window: str, cost: int | None = None, slot: str | None = None):
    out = []
    for it in meta["items"].values():
        if (cost and it["cost"] != cost) or (slot and it["slot"] != slot):
            continue
        e = it["brackets"].get(bracket) or {}
        r = e.get(window)
        if r:
            out.append((it, e, r))
    return out


def item_list(meta: dict, bracket: str = "ranked", window: str = "current", cost: int = 6400,
              slot: str | None = None, sort: str = "tier") -> dict[str, Any]:
    rows = item_rows(meta, bracket, window, cost, slot)
    key = {"tier": lambda x: x[2]["score_z"] or -9, "vs": lambda x: x[2]["vs_tier_shrunk"] or -9,
           "buy": lambda x: x[2]["buy_rate"],
           "change": lambda x: ((x[1].get("movement") or {}) or {}).get("diff_points", -99)}[sort]
    rows.sort(key=key, reverse=True)
    lines = [notice(meta, bracket, window)]
    for i, (it, e, r) in enumerate(rows, 1):
        vs = "–" if r["vs_tier_shrunk"] is None else signed(100 * r["vs_tier_shrunk"])
        lines.append(f"`{i:>2}` **{r['tier']}** {it['name']} — {vs} vs same cost · {pct(r['buy_rate'])} bought"
                     f"{_move(e) if window == 'current' else ''}")
    lines.append("\n\"vs same cost\" = win-rate points against same-cost items bought at the same net worth.")
    slot_txt = f" · {slot}" if slot else ""
    return {"title": f"Items · {cost:,} souls{slot_txt} · {bracket_label(meta, bracket)} · {window_label(meta, window)}",
            "description": _clip("\n".join(lines)), "color": COLOR}


def item_detail(meta: dict, changes: dict[str, dict | None], key: str) -> dict[str, Any] | None:
    it = find(meta, "item", key)
    if not it:
        return None
    fields = []
    for b in meta["brackets"]:
        e = it["brackets"].get(b["name"])
        if not e:
            continue
        parts = []
        for w in ("current", "baseline"):
            r = e.get(w)
            if r:
                vs = "–" if r["vs_tier_shrunk"] is None else signed(100 * r["vs_tier_shrunk"])
                parts.append(f"**{'This' if w == 'current' else 'Prev.'} patch:** tier **{r['tier']}** · {vs} vs same cost"
                             f" · {pct(r['buy_rate'])} bought · raw win {pct(r['win_rate'])} · {r['games']:,} games")
        fields.append({"name": b["label"], "value": "\n".join(parts)[:1024], "inline": False})
    for role in ("current", "baseline"):
        txt = _patch_lines(changes.get(role), it["name"])
        v = (it.get("patch") or {}).get(role)
        if v or txt:
            head = f"{VERDICT.get(v['verdict'], '')} {v['verdict']}" if v else ""
            fields.append({"name": f"{meta['patches'][role]['title']} · {head}"[:256], "value": txt or "No lines.",
                           "inline": False})
    return {"title": f"{it['name']} · {it['cost']:,} souls · {it['slot']}", "color": COLOR, "fields": fields[:25]}


# -- patch changes ----------------------------------------------------------------
def changes_summary(meta: dict, changes: dict | None) -> dict[str, Any]:
    if not changes:
        return {"title": "No change report yet", "description": "Run a refresh first.", "color": COLOR}
    v = changes.get("verdicts", {})
    def group(kind: str, verdict: str) -> str:
        names = [n for n, x in v.items() if x["subject_kind"] == kind and x["verdict"] == verdict]
        return ", ".join(names)
    lines = []
    for verdict in ("buffed", "nerfed", "mixed", "reworked", "changed", "unlisted change"):
        hs, its = group("hero", verdict), group("item", verdict)
        if hs:
            lines.append(f"{VERDICT[verdict]} **Heroes {verdict}:** {hs}")
        if its:
            lines.append(f"{VERDICT[verdict]} **Items {verdict}:** {its}")
    g = (changes.get("game") or {})
    if g.get("global_changes"):
        lines.append("**All heroes:** " + "; ".join(x["label"] for x in g["global_changes"]))
    since = [b for b in (meta.get("builds") or []) if b.get("after_current_patch")]
    if since:
        lines.append(f"\n**Game updates since this patch ({len(since)}, no notes):**")
        for b in since[:6]:
            lines.append(f"• Build {b['client_version']} (<t:{_ts(b['committed_at'])}:R>): {b['summary'][:220]}")
    lab = changes["summary"].get("labels", {})
    lines.append(f"\nLines: ▲{lab.get('buff', 0)} ▼{lab.get('nerf', 0)} ◆{lab.get('changed', 0)} "
                 f"🔧{lab.get('fix', 0)} ·{lab.get('ui', 0)} · notes confirmed by game files: "
                 f"{changes['summary'].get('confirmed_lines')}")
    return {"title": f"What changed · {changes['title']}", "description": _clip("\n".join(lines)), "color": COLOR,
            "footer": {"text": "Pick a hero or item below to see its lines"}}


def _ts(iso: str) -> int:
    from datetime import datetime
    return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp())


def subject_lines(changes: dict | None, name: str) -> dict[str, Any]:
    if not changes:
        return {"title": name, "description": "No change report.", "color": COLOR}
    lines = [c for c in changes.get("changes", []) if c["subject"] == name]
    v = changes.get("verdicts", {}).get(name)
    head = f"{VERDICT.get(v['verdict'], '')} {v['verdict']}\n\n" if v else ""
    body = "\n".join(f"{LABEL[c['label']]} {c['text']}" for c in lines) or "No lines."
    return {"title": f"{name} · {changes['title']}", "description": _clip(head + body), "color": COLOR}


HELP = (
    "**Buttons on the dashboard** open views only you can see.\n"
    "**/hero** `name` · **/item** `name` · **/patch** · **/status** · **/watch** to get a DM when something you follow changes.\n\n"
    "**Labels:** ▲ buff · ▼ nerf · ◆ changed (the rules could not score it) · 🔧 fix · ✚ new · ✖ removed · · interface.\n"
    "A line is a buff or nerf only when its numbers or wording say so; nothing is guessed.\n\n"
    "**Tiers:** heroes blend win rate (pulled toward 50% for small samples) with pick + ban presence; items are "
    "compared with same-cost items bought at the same net worth. A change is marked ● only when it is beyond "
    "sampling noise.\n\n"
    "Notes come from Valve's Steam announcements; stats from deadlock-api.com. Not affiliated with Valve."
)
