"""Build the static dashboard into one folder (default: ./site).

    site/
      index.html, app.js, style.css     copied from web/
      vendor/discord-sdk.mjs            Discord's Activity library (MIT)
      data/meta.json                    the meta snapshot
      data/changes-current.json         labelled lines etc., trimmed for the page
      data/changes-baseline.json
      data/site.json                    build time, icon paths, credits
      icons/h/<hero id>.webp, icons/i/<item id>.webp

Everything the page needs ships in the folder: Discord's Activity sandbox
blocks requests to other sites, so icons are downloaded at build time.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import aiohttp

from .config import ROOT, Settings
from .stats.meta import icon_urls
from .store import Store

log = logging.getLogger(__name__)
WEB = ROOT / "web"
CHANGE_FIELDS = ("index", "text", "label", "confidence", "reason", "section", "subject_kind", "subject", "ability",
                 "tier", "mode", "topic", "hotfix_of", "parent")
ICON_HOSTS = ("assets-bucket.deadlock-api.com",)


@dataclass
class SiteReport:
    out: Path
    icons_ok: int = 0
    icons_failed: list[str] = field(default_factory=list)
    bytes_total: int = 0


def icon_cache_path(url: str, cache: Path) -> Path:
    ext = os.path.splitext(url.split("?")[0])[1] or ".webp"
    return cache / (hashlib.sha256(url.encode()).hexdigest()[:24] + ext)


def stamp_assets(out: Path) -> None:
    """Point index.html at app.js?v=<hash> and style.css?v=<hash>.

    Discord's Activity browser and GitHub Pages (max-age=600) cache these
    files; a new hash per build makes every viewer load the new code.
    """
    index = out / "index.html"
    html = index.read_text(encoding="utf-8")
    for name in ("app.js", "style.css"):
        digest = hashlib.sha256((out / name).read_bytes()).hexdigest()[:10]
        html = html.replace(f'"{name}"', f'"{name}?v={digest}"')
    index.write_text(html, encoding="utf-8")


def _write_json(p: Path, data) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def trim_changes(rep: dict | None) -> dict | None:
    if not rep:
        return None
    gd = rep.get("game_diff") or {}
    rc = rep.get("reconciliation") or {}
    return {
        **{k: rep.get(k) for k in ("patch_id", "title", "role", "hotfixes", "from_version", "to_version", "summary")},
        "verdicts": rep.get("verdicts", {}),
        "changes": [{k: c.get(k) for k in CHANGE_FIELDS} for c in rep.get("changes", [])],
        "game": {
            "global_changes": gd.get("global_changes", []),
            "added": gd.get("added", []),
            "removed": gd.get("removed", []),
            "unlisted": rc.get("unlisted", []),
            "confirmed_share": rc.get("confirmed_share"),
        },
    }


async def _fetch_icons(urls: dict[str, dict[str, str]], out: Path, cache: Path, user_agent: str,
                       offline: bool) -> tuple[dict[str, dict[str, str]], list[str]]:
    paths: dict[str, dict[str, str]] = {"heroes": {}, "items": {}}
    failed: list[str] = []
    cache.mkdir(parents=True, exist_ok=True)
    async with aiohttp.ClientSession(headers={"User-Agent": user_agent},
                                     timeout=aiohttp.ClientTimeout(total=60)) as session:
        for kind, sub in (("heroes", "h"), ("items", "i")):
            for ident, url in sorted(urls[kind].items()):
                if not any(url.startswith(f"https://{h}/") for h in ICON_HOSTS):
                    failed.append(url)  # only fetch from the known asset host
                    continue
                cached = icon_cache_path(url, cache)
                ext = cached.suffix
                if not cached.exists() and not offline:
                    try:
                        async with session.get(url) as r:
                            if r.status != 200 or not r.headers.get("Content-Type", "").startswith("image/"):
                                raise RuntimeError(f"HTTP {r.status} {r.headers.get('Content-Type')}")
                            cached.write_bytes(await r.read())
                    except Exception as e:  # noqa: BLE001 - one bad icon must not stop the build
                        log.warning("icon %s failed: %s", url, e)
                        failed.append(url)
                        continue
                if cached.exists():
                    dest = out / "icons" / sub / f"{ident}{ext}"
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(cached, dest)
                    paths[kind][ident] = f"icons/{sub}/{ident}{ext}"
    return paths, failed


def build_site(s: Settings, out: Path, *, offline: bool = False) -> SiteReport:
    store = Store(s.data_dir)
    meta = store.load_meta()
    cat = store.latest_catalog()
    if not meta or not cat:
        raise RuntimeError("no meta snapshot yet: run `python -m deadtrack refresh` first")
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(WEB, out)
    stamp_assets(out)
    rep = SiteReport(out)

    _write_json(out / "data" / "meta.json", meta)
    for role in ("current", "baseline"):
        pid = (meta["patches"].get(role) or {}).get("id")
        trimmed = trim_changes(store.load_changes(pid) if pid else None)
        if trimmed:
            _write_json(out / "data" / f"changes-{role}.json", trimmed)

    icons, failed = asyncio.run(_fetch_icons(icon_urls(cat), out, s.data_dir / "cache" / "icons", s.user_agent, offline))
    rep.icons_ok = sum(len(v) for v in icons.values())
    rep.icons_failed = failed
    _write_json(out / "data" / "site.json", {
        "built_at": datetime.now(timezone.utc).isoformat(),
        "meta_generated_at": meta.get("generated_at"),
        "icons": icons,
        "credits": "Data: Valve's Steam announcements and deadlock-api.com. Not affiliated with Valve.",
    })
    rep.bytes_total = sum(f.stat().st_size for f in out.rglob("*") if f.is_file())
    return rep
