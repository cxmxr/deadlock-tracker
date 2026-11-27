"""One autonomous run (GitHub Actions every 3 hours, or by hand).

1. Refresh notes, game data and stats.
2. Build the web page into ./site (the workflow publishes it to GitHub Pages).
3. Update the Discord dashboard, unless the live bot holds a valid lease on it.
   Without the live bot, buttons can't be answered, so the message shows only
   the "Browser ↗" link.

Discord settings come from the environment (GitHub secret/variable):
  DEADTRACK_WEBHOOK_URL  the bot-created webhook (secret)
  DEADTRACK_MESSAGE_ID   the dashboard message id
For a local test run they fall back to data/local/bot.json.
"""
from __future__ import annotations

import asyncio
import logging
import os

from .config import ROOT, Settings
from .ingest import refresh
from .live.state import load_state
from .render.image import render_dashboard
from .render.publish import publish_dashboard
from .site import build_site
from .store import Store

log = logging.getLogger(__name__)


def _discord_target(s: Settings) -> tuple[str | None, int | None]:
    url = os.environ.get("DEADTRACK_WEBHOOK_URL") or None
    mid = os.environ.get("DEADTRACK_MESSAGE_ID") or None
    if not url or not mid:
        st = load_state(s.local_dir)
        url = url or st.webhook_url
        mid = mid or (str(st.message_id) if st.message_id else None)
    return url, int(mid) if mid else None


def run_auto(s: Settings) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s", force=True)
    rep = asyncio.run(refresh(s))
    print(f"refresh: new patches {rep.update.new_patches or '-'}, hotfixes {rep.update.new_hotfixes or '-'}, "
          f"revised {rep.update.revised or '-'}, rolled over {rep.update.rolled_over}, "
          f"{rep.network_requests} requests")
    for e in rep.source_errors:
        print(f"  ! {e}")
    site = build_site(s, ROOT / "site")
    print(f"site: {site.bytes_total // 1024} KB, {site.icons_ok} icons"
          + (f", {len(site.icons_failed)} failed" if site.icons_failed else ""))

    url, mid = _discord_target(s)
    if not url or not mid:
        print("discord: no webhook/message configured; skipped")
        return 0
    store = Store(s.data_dir)
    meta, cat = store.load_meta(), store.latest_catalog()
    if not meta or not cat:
        print("discord: no meta snapshot; skipped")
        return 1
    cur_id = meta["patches"]["current"]["id"]
    png = render_dashboard(meta, cat, s.icon_cache_dir)
    result = asyncio.run(publish_dashboard(url, mid, meta, store.load_changes(cur_id), mode="auto", until=None,
                                           pages_url=s.pages_url, png=png, respect_live_lease=True,
                                           user_agent=s.user_agent))
    print(f"discord: {result}")
    return 0
