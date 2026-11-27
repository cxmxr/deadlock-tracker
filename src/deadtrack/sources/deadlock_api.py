"""deadlock-api.com: forum patch posts, versioned game data and match stats.

A free community service. Everything goes through the cached, one-at-a-time
``Http`` client, and the bot credits the service wherever its data is shown.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Mapping

from ..config import Settings
from ..http import Http
from . import Post


def parse_forum_feed(items: list[dict[str, Any]]) -> list[Post]:
    """Forum entries from ``/v2/patches``. Steam entries there duplicate Steam's own feed."""
    posts = []
    for x in items:
        if x.get("source") != "forum":
            continue
        guid = x.get("guid")
        key = guid.get("text") if isinstance(guid, dict) else str(guid or x.get("link"))
        posts.append(
            Post(
                source="forum",
                key=key,
                title=x["title"].strip(),
                posted_at=datetime.fromisoformat(x["pub_date"].replace("Z", "+00:00")),
                url=x.get("link", ""),
                body=x.get("content", ""),
                body_format="html",
            )
        )
    return posts


class DeadlockApi:
    def __init__(self, http: Http, s: Settings) -> None:
        self.http = http
        self.s = s

    def _url(self, path: str) -> str:
        return self.s.deadlock_api + path

    async def forum_posts(self) -> list[Post]:
        items = await self.http.get_json(self._url("/v2/patches"), ttl=self.s.feed_ttl_s)
        return parse_forum_feed(items)

    async def steam_infos(self) -> list[dict[str, Any]]:
        """Every known client version with its build time, oldest first."""
        infos = await self.http.get_json(self._url("/v1/assets/steam-info/all"), ttl=self.s.versions_ttl_s)
        return sorted(infos, key=lambda i: i["client_version"])

    async def heroes(self, client_version: int) -> list[dict[str, Any]]:
        return await self.http.get_json(
            self._url("/v1/assets/heroes"), {"client_version": client_version}, immutable=True
        )

    async def items(self, client_version: int) -> list[dict[str, Any]]:
        return await self.http.get_json(
            self._url("/v1/assets/items"), {"client_version": client_version}, immutable=True
        )

    async def _analytics(self, path: str, params: Mapping[str, Any], closed: bool) -> list[dict[str, Any]]:
        return await self.http.get_json(
            self._url(path), params, ttl=self.s.open_stats_ttl_s, immutable=closed
        )

    async def hero_stats(self, params: Mapping[str, Any], *, closed: bool = False) -> list[dict[str, Any]]:
        return await self._analytics("/v1/analytics/hero-stats", params, closed)

    async def item_stats(self, params: Mapping[str, Any], *, closed: bool = False) -> list[dict[str, Any]]:
        return await self._analytics("/v1/analytics/item-stats", params, closed)

    async def hero_ban_stats(self, params: Mapping[str, Any], *, closed: bool = False) -> list[dict[str, Any]]:
        return await self._analytics("/v1/analytics/hero-ban-stats", params, closed)

    async def hero_counter_stats(self, params: Mapping[str, Any], *, closed: bool = False) -> list[dict[str, Any]]:
        """Win rate of each hero against each enemy hero."""
        return await self._analytics("/v1/analytics/hero-counter-stats", params, closed)
