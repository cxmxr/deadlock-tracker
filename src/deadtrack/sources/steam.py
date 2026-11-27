"""Official Deadlock announcements from Steam's news API."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from ..config import Settings
from ..http import Http
from . import Post


def parse_announcements(payload: dict[str, Any]) -> list[Post]:
    posts = []
    for n in payload.get("appnews", {}).get("newsitems", []):
        if n.get("feedname") != "steam_community_announcements":
            continue
        posts.append(
            Post(
                source="steam",
                key=str(n["gid"]),
                title=n["title"].strip(),
                posted_at=datetime.fromtimestamp(int(n["date"]), tz=timezone.utc),
                url=n.get("url", ""),
                body=n.get("contents", ""),
                body_format="bbcode",
                tags=tuple(n.get("tags") or ()),
            )
        )
    return posts


async def announcements(http: Http, s: Settings, count: int = 50) -> list[Post]:
    payload = await http.get_json(
        f"{s.steam_api}/ISteamNews/GetNewsForApp/v2/",
        {"appid": s.app_id, "count": count, "maxlength": 0, "feeds": "steam_community_announcements"},
        ttl=s.feed_ttl_s,
    )
    return parse_announcements(payload)
