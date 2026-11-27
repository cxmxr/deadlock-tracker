from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from deadtrack.sources import Post
from deadtrack.sources.deadlock_api import parse_forum_feed
from deadtrack.sources.steam import parse_announcements

FIX = Path(__file__).parent / "fixtures"


@pytest.fixture
def steam_posts() -> list[Post]:
    return parse_announcements(json.loads((FIX / "steam_news.json").read_text(encoding="utf-8")))


@pytest.fixture
def forum_posts() -> list[Post]:
    return parse_forum_feed(json.loads((FIX / "v2_patches.json").read_text(encoding="utf-8")))


def make_post(title: str, n_lines: int, when: datetime, *, source: str = "steam", key: str | None = None,
              extra: str = "") -> Post:
    body = "".join(f"[p]- Hero{i}: Ability - Cooldown reduced from {20 + i}s to {19 + i}s[/p]" for i in range(n_lines))
    return Post(source, key or f"{source}-{title}", title, when, f"https://example.test/{key or title}",
                body + extra, "bbcode")


T0 = datetime(2026, 11, 26, 17, 21, 48, tzinfo=timezone.utc)
DAY = timedelta(days=1)
