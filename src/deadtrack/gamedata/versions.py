"""Match a patch post to the client build that shipped its changes.

``version_datetime`` from deadlock-api is the build's compile time, with no
time zone, and builds ship hours after compiling (6871 was compiled 09:08 on
11-26; the notes went up 17:21 UTC). So the matcher searches a wide window
and picks the last gameplay change before the post.

The match is made once, when the notes first arrive, and then stored: builds
compiled later cannot be mistaken for the patch build. If more than one
gameplay change falls in the window the match is marked ambiguous, and
milestone 2 checks it against the numbers in the notes.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Awaitable, Callable

# The naive build time may be UTC or up to 8 h behind it (Pacific).
LOOKBACK = timedelta(hours=36)
# Builds stamped up to this long "after" the post still count, which covers a
# naive time that is really UTC and a build pushed shortly before the notes.
LOOKAHEAD = timedelta(hours=1)


@dataclass(frozen=True)
class VersionMatch:
    version: int | None
    basis: str
    candidates: tuple[int, ...]
    change_points: tuple[int, ...]


def _naive(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=None)


async def match_version(
    posted_at: datetime,
    infos: list[dict],
    fingerprint_of: Callable[[int], Awaitable[str]],
) -> VersionMatch:
    """``infos`` are steam-info rows sorted by client_version."""
    post = posted_at.replace(tzinfo=None)  # compare naive to naive; slack covers the offset
    lo, hi = post - LOOKBACK, post + LOOKAHEAD
    in_range = [i for i in infos if lo <= _naive(i["version_datetime"]) <= hi]
    if not in_range:
        before = [i for i in infos if _naive(i["version_datetime"]) <= hi]
        v = before[-1]["client_version"] if before else None
        return VersionMatch(v, "no builds near the post; latest build before it", (), ())

    first_idx = infos.index(in_range[0])
    chain = ([infos[first_idx - 1]] if first_idx > 0 else []) + in_range
    fps = [await fingerprint_of(i["client_version"]) for i in chain]
    changes = [chain[k]["client_version"] for k in range(1, len(chain)) if fps[k] != fps[k - 1]]
    cands = tuple(i["client_version"] for i in in_range)
    if len(changes) == 1:
        return VersionMatch(changes[0], "only gameplay change before the post", cands, tuple(changes))
    if changes:
        return VersionMatch(
            changes[-1], f"ambiguous: {len(changes)} gameplay changes near the post; took the last", cands, tuple(changes)
        )
    return VersionMatch(
        in_range[-1]["client_version"], "no gameplay change near the post; latest build before it", cands, ()
    )
