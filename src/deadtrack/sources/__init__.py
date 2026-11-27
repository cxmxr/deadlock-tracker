"""Clients for the outside data sources."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Post:
    """One announcement as published by a source, before any parsing."""

    source: str  # "steam" or "forum"
    key: str  # Steam gid or forum thread guid
    title: str
    posted_at: datetime  # UTC
    url: str
    body: str
    body_format: str  # "bbcode" or "html"
    tags: tuple[str, ...] = ()
