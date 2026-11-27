"""One refresh: patch posts -> registry -> game versions -> change reports -> stats.

Shared by the live bot (run when Steam updates the game, plus a daily check)
and the autonomous GitHub Actions run.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone

from .config import Settings
from .gamedata import snapshot
from .gamedata.catalog import Catalog, build_catalog
from .gamedata.diff import diff_versions
from .gamedata.versions import match_version
from .http import Http, HttpError, RawResponse
from .overrides import Overrides, load_overrides
from .patches.analyze import build_report
from .patches.classify import balance_line_count, classify_patch
from .patches.parse import parse_patch
from .patches.registry import Registry, UpdateResult
from .sources import deadlock_api, steam
from .stats.collect import collect_window
from .stats.meta import build_meta
from .stats.scoring import load_tier_config
from .stats.windows import patch_windows
from .store import Store

log = logging.getLogger(__name__)


@dataclass
class RefreshReport:
    started_at: str
    update: UpdateResult = field(default_factory=UpdateResult)
    matched_versions: dict[str, tuple[int | None, str]] = field(default_factory=dict)
    change_reports: dict[str, dict] = field(default_factory=dict)  # patch_id -> summary
    stats_collected: list[str] = field(default_factory=list)
    stats_skipped_final: list[str] = field(default_factory=list)
    source_errors: list[str] = field(default_factory=list)
    stale_cache: list[str] = field(default_factory=list)
    network_requests: int = 0
    latest_build: int | None = None  # newest client version deadlock-api knows
    new_builds: list[int] = field(default_factory=list)  # from GameTracking-Deadlock

    @property
    def found_new(self) -> bool:
        u = self.update
        return bool(u.new_patches or u.new_hotfixes or u.revised or u.rolled_over or self.new_builds)


async def _offline_fetch(url: str, params: dict[str, str]) -> RawResponse:
    raise HttpError(0, url, "offline mode: no network")


def _catalog_from(d: dict | None, ov: Overrides) -> Catalog | None:
    return Catalog.from_dict(d, ov.hero_aliases, ov.item_aliases) if d else None


async def refresh(s: Settings, *, now: datetime | None = None, offline: bool = False,
                  overrides: Overrides | None = None) -> RefreshReport:
    now = now or datetime.now(timezone.utc)
    ov = overrides if overrides is not None else load_overrides()
    store = Store(s.data_dir)
    rep = RefreshReport(started_at=now.isoformat())
    async with Http(s.cache_dir, s.user_agent, fetcher=_offline_fetch if offline else None) as http:
        api = deadlock_api.DeadlockApi(http, s)
        known_cat = _catalog_from(store.latest_catalog(), ov)

        def counter(lines):  # gameplay lines only, once game data is known
            return balance_line_count(classify_patch(parse_patch("", lines, known_cat)))

        reg = store.load_registry(s.hotfix_max_lines, balance_counter=counter if known_cat else None,
                                  kind_overrides=ov.kinds)

        # 1. Patch posts from both feeds. One failing feed must not stop the other.
        posts = []
        for name, fetch in (("steam", lambda: steam.announcements(http, s)), ("forum", api.forum_posts)):
            try:
                posts += await fetch()
            except Exception as e:  # noqa: BLE001 - reported, not fatal
                log.warning("%s feed failed: %s", name, e)
                rep.source_errors.append(f"{name} feed: {e}")
        rep.update = reg.update(posts, now)
        if reg.current is None:
            rep.source_errors.append("no patch posts found; nothing to track yet")
            store.save_registry(reg)
            return _finish(rep, http)

        # 2. Which client build shipped each tracked patch.
        infos = await api.steam_infos()
        order = [i["client_version"] for i in infos]
        rep.latest_build = order[-1] if order else None
        fps = store.fingerprints()

        async def fingerprint_of(v: int) -> str:
            if str(v) not in fps:
                heroes, items = await api.heroes(v), await api.items(v)
                fps[str(v)] = snapshot.fingerprint(snapshot.gameplay_values(heroes, items))
            return fps[str(v)]

        for rec in reg.tracked():
            if rec.game_version is None:
                m = await match_version(rec.posted_dt, infos, fingerprint_of)
                rec.game_version, rec.game_version_basis = m.version, m.basis
                rep.matched_versions[rec.id] = (m.version, m.basis)
            if rec.game_version is not None and rec.previous_version is None and rec.game_version in order:
                i = order.index(rec.game_version)
                rec.previous_version = order[i - 1] if i > 0 else None
            if rec.game_version is not None and store.gamedata_summary(rec.game_version) is None:
                heroes, items = await api.heroes(rec.game_version), await api.items(rec.game_version)
                store.save_gamedata(rec.game_version, {
                    "client_version": rec.game_version,
                    "fingerprint": snapshot.fingerprint(snapshot.gameplay_values(heroes, items)),
                    **snapshot.summary(heroes, items),
                })
        store.save_fingerprints(fps)
        store.save_registry(reg)

        # 2b. Every build since the baseline patch, with or without notes (GameTracking-Deadlock).
        try:
            await _track_builds(s, store, reg, api, rep)
        except Exception as e:  # noqa: BLE001 - builds are extra; never block the rest
            log.warning("build tracking failed: %s", e)
            rep.source_errors.append(f"builds: {e}")

        # 3. Change reports: labelled lines, verdicts, and the game-data check.
        majors = [p for p in reg.tracked() if p.kind == "patch"]
        latest_build = order[-1] if order else None
        for k, p in enumerate(majors):
            to_v = majors[k + 1].previous_version if k + 1 < len(majors) else latest_build
            from_v = p.previous_version
            try:
                new_raw = (await api.heroes(to_v), await api.items(to_v)) if to_v else None
                cat = build_catalog(to_v, *new_raw) if new_raw else known_cat
                if cat is None:
                    raise RuntimeError("no game data for names")
                cat = Catalog.from_dict(cat.to_dict(), ov.hero_aliases, ov.item_aliases)
                if k + 1 == len(majors) and to_v:
                    store.save_catalog(to_v, cat.to_dict())
                gd = None
                if from_v and to_v and new_raw:
                    gd = diff_versions(from_v, (await api.heroes(from_v), await api.items(from_v)), to_v, new_raw)
                role = "current" if p.id == reg.state.current else "baseline" if p.id == reg.state.baseline else "history"
                report = build_report(p, role, reg.hotfixes_of(p.id), cat, gd, ov.labels, now)
                store.save_changes(p.id, report)
                rep.change_reports[p.id] = report["summary"]
            except Exception as e:  # noqa: BLE001
                log.warning("change report for %s failed: %s", p.id, e)
                rep.source_errors.append(f"changes {p.id}: {e}")

        # 4. Stats for every tracked patch window and bracket.
        for w in patch_windows(reg, s.window_buffer_s):
            for b in s.brackets:
                tag = f"{w.patch_id}/{b.name}"
                saved = store.load_stats(w.patch_id, b.name)
                if saved and saved.get("final"):
                    rep.stats_skipped_final.append(tag)
                    continue
                try:
                    store.save_stats(w.patch_id, b.name, await collect_window(api, s, w, b, now))
                    rep.stats_collected.append(tag)
                except Exception as e:  # noqa: BLE001 - keep the other windows going
                    log.warning("stats for %s failed: %s", tag, e)
                    rep.source_errors.append(f"stats {tag}: {e}")

        # 5. The meta snapshot the bot and web page read.
        try:
            store.save_meta(build_meta(s, reg, store, load_tier_config(), now))
        except Exception as e:  # noqa: BLE001
            log.warning("meta snapshot failed: %s", e)
            rep.source_errors.append(f"meta: {e}")
        return _finish(rep, http)


async def _track_builds(s: Settings, store: Store, reg: Registry, api, rep: RefreshReport) -> None:
    from .config import read_env
    from .sources.gametracking import BuildUpdate, GameTracking, block_names, build_updates

    floor = reg.baseline.game_version if reg.baseline and reg.baseline.game_version else None
    if floor is None:
        return
    known = {b["client_version"]: b for b in store.load_builds() if b["client_version"] > floor}
    names_v = max((p.game_version for p in reg.tracked() if p.game_version), default=None)
    names = block_names(await api.heroes(names_v), await api.items(names_v)) if names_v else {}
    gt = GameTracking(s.cache_dir, s.user_agent, os.environ.get("GITHUB_TOKEN") or read_env().get("GITHUB_TOKEN"))
    try:
        new = await build_updates(gt, {int(k): BuildUpdate.from_dict(v) for k, v in known.items()}, floor, names,
                                  s.data_dir / "cache" / "gametracking", ttl=s.builds_ttl_s)
    finally:
        await gt.close()
    for b in new:
        known[b.client_version] = b.to_dict()
    rep.new_builds = [b.client_version for b in new]
    store.save_builds(list(known.values()))


def _finish(rep: RefreshReport, http: Http) -> RefreshReport:
    rep.stale_cache = list(http.stale_hits)
    rep.network_requests = http.network_requests
    return rep


def load(s: Settings) -> tuple[Registry, Store]:
    store = Store(s.data_dir)
    return store.load_registry(s.hotfix_max_lines), store
