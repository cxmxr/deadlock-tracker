"""Text previews of the meta snapshot, for tuning tiers.yaml from the terminal."""
from __future__ import annotations

from typing import Any

from .gamedata.catalog import norm

ARROW = {None: " ", 0: "=", 1: "↑", 2: "↑↑", 3: "↑↑↑", -1: "↓", -2: "↓↓", -3: "↓↓↓"}
VERDICT = {"buffed": "▲", "nerfed": "▼", "mixed": "◆", "reworked": "✚", "changed": "◆", "fixes only": "🔧",
           "interface only": "·", "unlisted change": "?"}


def pct(x: float | None, nd: int = 1) -> str:
    return "  –  " if x is None else f"{100 * x:.{nd}f}%"


def pts(x: float | None) -> str:
    return "  –  " if x is None else f"{x:+.1f}"


def _patch_mark(entry: dict) -> str:
    v = (entry.get("patch") or {}).get("current")
    return VERDICT.get(v["verdict"], " ") if v else " "


def _move(e: dict) -> str:
    m = e.get("movement")
    if not m:
        return "        "
    flag = "*" if m["real"] else " "
    return f"{m['diff_points']:+5.1f}{flag}"


def hero_tiers(meta: dict, bracket: str, role: str = "current") -> str:
    rows = [(h, h["brackets"][bracket]) for h in meta["heroes"].values() if bracket in h["brackets"]]
    rows = [(h, e) for h, e in rows if e.get(role)]
    rows.sort(key=lambda he: -(he[1][role]["score_z"] or -99))
    label = next(b["label"] for b in meta["brackets"] if b["name"] == bracket)
    p = meta["patches"][role]
    samp = meta["samples"].get(bracket, {}).get(role, {})
    out = [f"HERO TIERS · {label} · {p['title']} ({role}) · ~{samp.get('approx_matches', 0):,} matches"
           + ("  PROVISIONAL" if samp.get("provisional") else ""),
           "  tier  hero              win%   shrunk  pick%  ban%   games    vs base  tier  patch",
           "  (* = beyond sampling noise; patch = what the current patch did to the hero)"]
    last = None
    for h, e in rows:
        r = e[role]
        if r["tier"] != last:
            out.append(f"  {r['tier']}")
            last = r["tier"]
        out.append(f"   {'?' if r['provisional'] else ' '}  {h['name']:<16} {pct(r['win_rate'])} {pct(r['win_rate_shrunk'])}"
                   f"  {pct(r['pick_rate'])} {pct(r['ban_rate'])} {r['games']:>8,}  {_move(e) if role == 'current' else '':>8}"
                   f"  {ARROW.get(e.get('tier_change')) if role == 'current' else '':<4}  {_patch_mark(h)}")
    out.append("  ? = provisional (few games)")
    return "\n".join(out)


def item_tiers(meta: dict, bracket: str, cost: int | None, role: str = "current") -> str:
    out = []
    costs = sorted({i["cost"] for i in meta["items"].values()}) if cost is None else [cost]
    for c in costs:
        rows = [(i, i["brackets"][bracket]) for i in meta["items"].values() if i["cost"] == c and bracket in i["brackets"]]
        rows = [(i, e) for i, e in rows if e.get(role)]
        rows.sort(key=lambda ie: -(ie[1][role]["score_z"] or -99))
        out.append(f"ITEMS {c} souls · {bracket} · {role}")
        out.append("  tier  item                     slot      vs tier  raw win%  buy%   games    vs base  patch")
        for it, e in rows:
            r = e[role]
            out.append(f"   {r['tier'] or '-'}{'?' if r['provisional'] else ' '} {it['name']:<24} {it['slot'] or '':<9}"
                       f" {pts(r['vs_tier_shrunk'] * 100 if r['vs_tier_shrunk'] is not None else None):>6}"
                       f"   {pct(r['win_rate'])}  {pct(r['buy_rate'])} {r['games']:>8,}  {_move(e) if role == 'current' else '':>8}"
                       f"  {_patch_mark(it)}")
        out.append("")
    out.append("vs tier = win-rate points vs same-cost items bought at the same net worth (shrunk for small samples)")
    return "\n".join(out)


def find(meta: dict, kind: str, name: str) -> dict | None:
    pool = meta["heroes" if kind == "hero" else "items"].values()
    key = norm(name)
    exact = [x for x in pool if norm(x["name"]) == key]
    if exact:
        return exact[0]
    part = [x for x in pool if key in norm(x["name"])]
    return part[0] if len(part) == 1 else None


def _spark(trend: list[dict]) -> str:
    bars = "▁▂▃▄▅▆▇█"
    pts_ = [t["win_rate"] for t in trend if t["win_rate"] is not None and t["games"] >= 200]
    if not pts_:
        return ""
    lo, hi = min(pts_), max(pts_)
    out = ""
    prev = None
    for t in trend:
        if t["win_rate"] is None or t["games"] < 200:
            continue
        if prev and prev != t["patch"]:
            out += "|"
        prev = t["patch"]
        out += bars[0 if hi == lo else int((t["win_rate"] - lo) / (hi - lo) * 7)]
    return f"{out}   ({pct(lo)}–{pct(hi)}; | = patch)"


def detail(meta: dict, kind: str, name: str, changes: dict[str, Any] | None) -> str:
    x = find(meta, kind, name)
    if not x:
        return f"No {kind} called {name!r}."
    out = [f"{x['name']}" + (f" · {x['cost']} souls · {x['slot']}" if kind == "item" else "")]
    for b in meta["brackets"]:
        e = x["brackets"].get(b["name"])
        if not e:
            continue
        out.append(f"  {b['label']}")
        for role in ("baseline", "current"):
            r = e.get(role)
            if not r:
                continue
            pid = meta["patches"][role]["id"]
            if kind == "hero":
                out.append(f"    {pid} {role:<8} tier {r['tier']}{'?' if r['provisional'] else ' '} win {pct(r['win_rate'])}"
                           f" (±{100 * 1.96 * r['std_error']:.1f})  pick {pct(r['pick_rate'])}  ban {pct(r['ban_rate'])}"
                           f"  {r['games']:,} games  KDA {r['kda'] or 0:.2f}")
            else:
                out.append(f"    {pid} {role:<8} tier {r['tier']}{'?' if r['provisional'] else ' '} vs tier "
                           f"{pts(r['vs_tier_shrunk'] * 100 if r['vs_tier_shrunk'] is not None else None)} pts  raw win "
                           f"{pct(r['win_rate'])}  buy {pct(r['buy_rate'])}  {r['games']:,} games")
        if e.get("movement"):
            m = e["movement"]
            out.append(f"    since the patch: {m['diff_points']:+.1f} pts (z {m['z']:+.1f}) "
                       + ("— real movement" if m["real"] else "— within sampling noise"))
        if kind == "hero" and "since_tracking" in e:
            st = e["since_tracking"]
            out.append(f"    since tracking began: win {pct(st['win_rate'])} over {st['games']:,} games")
    if kind == "hero" and x.get("trend"):
        out.append(f"  daily win rate (all ranked): {_spark(x['trend'])}")
    for role in ("current", "baseline"):
        v = (x.get("patch") or {}).get(role)
        if v:
            out.append(f"  {meta['patches'][role]['title']}: {VERDICT.get(v['verdict'], '')} {v['verdict']} {v['counts']}"
                       + (f" + unlisted {v['silent']}" if v["silent"] else ""))
    if changes:
        lines = [c for c in changes.get("changes", []) if c["subject"] == x["name"] and c["label"] not in ("ui",)]
        mark = {"buff": "▲", "nerf": "▼", "changed": "◆", "fix": "🔧", "new": "✚", "removed": "✖"}
        for c in lines[:25]:
            out.append(f"    {mark.get(c['label'], ' ')} {c['text']}")
    return "\n".join(out)


def meta_summary(meta: dict) -> str:
    out = []
    for b in meta["brackets"]:
        L = meta["lists"].get(b["name"], {})
        samp = meta["samples"].get(b["name"], {})
        cur = samp.get("current", {})
        out.append(f"{b['label']}: current patch ~{cur.get('approx_matches', 0):,} matches"
                   + (" (provisional)" if cur.get("provisional") else ""))
        out.append("  rising:  " + (", ".join(f"{n} {d:+.1f}" for n, d, _ in L.get("risers", [])[:6]) or "none beyond noise yet"))
        out.append("  falling: " + (", ".join(f"{n} {d:+.1f}" for n, d, _ in L.get("fallers", [])[:6]) or "none beyond noise yet"))
        out.append("  most banned: " + ", ".join(f"{n} {pct(r)}" for n, r in L.get("most_banned", [])))
        out.append("  most picked: " + ", ".join(f"{n} {pct(r)}" for n, r in L.get("most_picked", [])))
    dis = meta["lists"].get("bracket_disagreements", [])
    if dis:
        role = meta["lists"].get("bracket_disagreements_window", "current")
        out.append(f"Where Phantom+ disagrees with all ranked ({meta['patches'][role]['id']} {role} window; tier, win%):")
        for d in dis[:10]:
            out.append(f"  {d['name']:<16} {d['tiers'][0]} -> {d['tiers'][1]}   {pct(d['win_rates'][0])} -> {pct(d['win_rates'][1])}")
    return "\n".join(out)
