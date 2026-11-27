"""Command line: ``python -m deadtrack refresh`` and ``python -m deadtrack status``."""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from collections import Counter
from datetime import datetime, timezone

from .config import Settings
from .ingest import load, refresh
from .stats.windows import patch_windows


def _fmt_dt(iso: str | None) -> str:
    if not iso:
        return "now"
    return datetime.fromisoformat(iso).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def cmd_refresh(s: Settings, offline: bool) -> int:
    rep = asyncio.run(refresh(s, offline=offline))
    u = rep.update
    print(f"Refresh at {_fmt_dt(rep.started_at)}  ({rep.network_requests} network requests)")
    print(f"  new patches: {u.new_patches or '-'}   new hotfixes: {u.new_hotfixes or '-'}   "
          f"revised: {u.revised or '-'}   rolled over: {u.rolled_over}")
    for pid, (v, basis) in rep.matched_versions.items():
        print(f"  {pid} -> client {v} ({basis})")
    for pid, sm in rep.change_reports.items():
        lab = sm["labels"]
        print(f"  {pid}: ▲{lab.get('buff', 0)} ▼{lab.get('nerf', 0)} ◆{lab.get('changed', 0)} "
              f"confirmed {sm['confirmed_lines']}, unlisted {sm['unlisted_entities']}")
    print(f"  stats collected: {len(rep.stats_collected)}   already final: {len(rep.stats_skipped_final)}")
    for e in rep.source_errors:
        print(f"  ! {e}")
    if rep.stale_cache:
        print(f"  ! served {len(rep.stale_cache)} response(s) from stale cache")
    return 1 if rep.source_errors else 0


def cmd_status(s: Settings) -> int:
    reg, store = load(s)
    if reg.current is None:
        print("Nothing tracked yet. Run: python -m deadtrack refresh")
        return 1
    st = reg.state
    print(f"Tracking since {_fmt_dt(st.started_at)}   baseline {st.baseline}   current {st.current}"
          + (f"   earlier: {', '.join(st.history)}" if st.history else ""))
    print()
    print("PATCHES")
    for p in reg.tracked():
        role = "current" if p.id == st.current else "baseline" if p.id == st.baseline else p.kind
        sections = Counter(ln.section or "(intro)" for ln in p.lines if ln.is_bullet)
        print(f"  {p.id}  [{role}]  {p.title!r}")
        print(f"      posted {_fmt_dt(p.posted_at)}  sources: {', '.join(sorted({x.source for x in p.sources}))}"
              f"  revisions: {len(p.revisions)}")
        print(f"      change lines: {p.change_lines}  by section: {dict(sections)}")
        if p.kind == "hotfix":
            print(f"      folded into: {p.folded_into}")
        gd = store.gamedata_summary(p.game_version) if p.game_version else None
        print(f"      game version: {p.game_version} ({p.game_version_basis})")
        if gd:
            print(f"      game data: {gd['heroes_active']} heroes, {gd['shop_items']} shop items "
                  f"{gd['shop_items_by_tier']}, {gd['abilities']} abilities")
    print()
    print("STATS WINDOWS")
    for w in patch_windows(reg, s.window_buffer_s):
        print(f"  {w.patch_id} [{w.role}]  {_fmt_dt(w.start.isoformat())} -> "
              f"{_fmt_dt(w.end.isoformat()) if w.end else 'now'}")
        for b in s.brackets:
            saved = store.load_stats(w.patch_id, b.name)
            if not saved:
                print(f"      {b.label:<11} not collected")
                continue
            m = saved["summary"]
            flag = "PROVISIONAL" if m["provisional"] else "ok"
            print(f"      {b.label:<11} ~{m['approx_matches']:>9,} matches  least-played hero {m['min_hero_matches']:>7,}"
                  f"  bans from {m['ban_matches']:>7,} matches  items {m['items_with_stats']:>3}"
                  f"  days {m['days']:>2}  {flag}{'  final' if saved['final'] else ''}"
                  f"  (collected {_fmt_dt(saved['collected_at'])})")
    return 0


MARK = {"buff": "▲", "nerf": "▼", "changed": "◆", "fix": "🔧", "new": "✚", "removed": "✖", "ui": "·"}
VERDICT_MARK = {"buffed": "▲", "nerfed": "▼", "mixed": "◆", "reworked": "✚", "changed": "◆",
                "fixes only": "🔧", "interface only": "·", "unlisted change": "?"}


def cmd_changes(s: Settings, patch_id: str | None, lines: bool) -> int:
    reg, store = load(s)
    pid = patch_id or reg.state.current
    rep = store.load_changes(pid) if pid else None
    if not rep:
        print(f"No change report for {pid}. Run: python -m deadtrack refresh")
        return 1
    sm = rep["summary"]
    print(f"{rep['title']}  [{rep['role']}]  builds {rep['from_version']} -> {rep['to_version']}"
          + (f"  hotfixes: {', '.join(rep['hotfixes'])}" if rep["hotfixes"] else ""))
    lab = sm["labels"]
    print("  " + "  ".join(f"{MARK[k]} {k} {lab.get(k, 0)}" for k in ("buff", "nerf", "changed", "fix", "new", "removed", "ui")))
    print(f"  heroes: {sm['heroes']}")
    print(f"  items:  {sm['items']}")
    print(f"  notes confirmed by game data: {sm['confirmed_lines']}   unlisted changes: {sm['unlisted_entities']}"
          f"   Street Brawl lines: {sm['street_brawl_lines']}   overrides applied: {rep['overrides_applied']}")
    if sm["unresolved_subjects"]:
        print(f"  ! names not recognised: {sm['unresolved_subjects']}")
    for kind, title in (("hero", "HEROES"), ("item", "ITEMS")):
        print(f"\n{title}")
        for name, v in rep["verdicts"].items():
            if v["subject_kind"] != kind:
                continue
            c = v["counts"]
            parts = [f"{MARK[k]}{c[k]}" for k in ("buff", "nerf", "changed", "new", "removed", "fix", "ui") if c.get(k)]
            silent = f"  + unlisted: {v['silent']}" if v["silent"] else ""
            rw = f" ({', '.join(v['reworked_abilities'])})" if v["reworked_abilities"] else ""
            print(f"  {VERDICT_MARK.get(v['verdict'], ' ')} {name:<20} {v['verdict']}{rw}  {' '.join(parts)}{silent}")
    gd = rep.get("game_diff") or {}
    if gd.get("global_changes"):
        print("\nGLOBAL (all heroes)")
        for g in gd["global_changes"]:
            print(f"  {g['label']}: {g['heroes_changed']}/{g['heroes_total']} heroes, e.g. {g['examples'][0]}")
    rc = rep.get("reconciliation") or {}
    if rc.get("unlisted"):
        print("\nCHANGED IN GAME DATA, NOT IN THE NOTES")
        for u in rc["unlisted"]:
            who = f"{u['hero']}: {u['name']}" if u["hero"] else u["name"]
            vals = "; ".join(f"{c['label']} {c['old']} -> {c['new']}" + (" (Street Brawl)" if c["mode"] != "normal" else "")
                             for c in u["changes"][:4])
            print(f"  {u['kind']:<7} {who:<30} {u['verdict']}: {vals}")
    if rc.get("unconfirmed"):
        print("\nNOTE LINES WITH NUMBERS NOT FOUND IN GAME DATA")
        for x in rc["unconfirmed"]:
            print(f"  #{x['index']:03d} {x['text']}")
    if lines:
        print("\nLINES")
        for c in rep["changes"]:
            who = c["subject"] or c["topic"] or "General"
            print(f"  #{c['index']:03d} {MARK[c['label']]} {c['label']:<7} {c['confidence']:<6} {who}"
                  f"{' / ' + c['ability'] if c['ability'] else ''}: {c['text'][:90]}")
    return 0


def _fresh_meta(s: Settings) -> dict:
    from .stats.meta import build_meta
    from .stats.scoring import load_tier_config
    reg, store = load(s)
    return build_meta(s, reg, store, load_tier_config())


def cmd_view(s: Settings, a: argparse.Namespace) -> int:
    from . import preview
    try:
        meta = _fresh_meta(s)  # rebuilt each time, so tiers.yaml edits show at once
    except RuntimeError as e:
        print(e)
        return 1
    bracket = a.bracket if hasattr(a, "bracket") else "ranked"
    if a.cmd == "tiers":
        if a.what == "heroes":
            print(preview.hero_tiers(meta, bracket, a.window))
        else:
            print(preview.item_tiers(meta, bracket, a.cost, a.window))
    elif a.cmd in ("hero", "item"):
        reg, store = load(s)
        print(preview.detail(meta, a.cmd, " ".join(a.name), store.load_changes(reg.state.current)))
    else:
        print(preview.meta_summary(meta))
    return 0


def main(argv: list[str] | None = None) -> int:
    if sys.stdout is not None:  # None under pythonw.exe (no console)
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="deadtrack")
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("refresh", help="fetch new patch posts, game data and stats")
    r.add_argument("--offline", action="store_true", help="use cached responses only")
    sub.add_parser("status", help="show what is tracked and how complete the data is")
    c = sub.add_parser("changes", help="buffs, nerfs and unlisted changes for a patch")
    c.add_argument("patch_id", nargs="?", help="e.g. 2026-11-26 (default: current)")
    c.add_argument("--lines", action="store_true", help="list every labelled line")
    brackets = [b.name for b in Settings().brackets]
    t = sub.add_parser("tiers", help="hero or item tier list (reads tiers.yaml)")
    t.add_argument("what", choices=["heroes", "items"])
    t.add_argument("--bracket", choices=brackets, default="ranked")
    t.add_argument("--window", choices=["current", "baseline"], default="current")
    t.add_argument("--cost", type=int, choices=[800, 1600, 3200, 6400])
    for kind in ("hero", "item"):
        x = sub.add_parser(kind, help=f"one {kind}: rates, tier, trend, patch changes")
        x.add_argument("name", nargs="+")
    sub.add_parser("meta", help="risers, fallers, bans, bracket disagreements")
    lv = sub.add_parser("live", help="run the live Discord bot (Steam-triggered refreshes, buttons, commands)")
    lv.add_argument("--channel", help="dashboard channel name or id (first run only; remembered after)")
    sub.add_parser("auto", help="one autonomous run: refresh, build site, update Discord unless the live bot owns it")
    w = sub.add_parser("site", help="build the static dashboard folder")
    w.add_argument("--out", default="site")
    w.add_argument("--offline", action="store_true", help="use cached icons only")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO if a.verbose else logging.WARNING,
                        format="%(levelname)s %(name)s: %(message)s")
    s = Settings()
    if a.cmd == "refresh":
        return cmd_refresh(s, a.offline)
    if a.cmd == "changes":
        return cmd_changes(s, a.patch_id, a.lines)
    if a.cmd in ("tiers", "hero", "item", "meta"):
        return cmd_view(s, a)
    if a.cmd == "live":
        from .live.bot import run
        return run(s, a.channel)
    if a.cmd == "auto":
        from .auto import run_auto
        return run_auto(s)
    if a.cmd == "site":
        from pathlib import Path
        from .site import build_site
        rep = build_site(s, Path(a.out), offline=a.offline)
        print(f"Built {rep.out} ({rep.bytes_total / 1024:.0f} KB): {rep.icons_ok} icons"
              + (f", {len(rep.icons_failed)} failed" if rep.icons_failed else ""))
        return 1 if rep.icons_failed else 0
    return cmd_status(s)


if __name__ == "__main__":
    raise SystemExit(main())
