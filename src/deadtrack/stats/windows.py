"""Time windows for each tracked patch.

A patch's window runs from its notes (plus a buffer, because the first matches
after the notes can still be on the old build) to the next *patch's* notes.
Hotfixes do not split a window: they are folded into the patch that was
current when they were posted.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from ..patches.registry import Registry


@dataclass(frozen=True)
class Window:
    patch_id: str
    role: str  # "current", "baseline" or "history"
    start: datetime
    end: datetime | None  # None while the patch is current

    @property
    def is_open(self) -> bool:
        return self.end is None

    def params(self) -> dict[str, int]:
        p = {"min_unix_timestamp": int(self.start.timestamp())}
        if self.end is not None:
            p["max_unix_timestamp"] = int(self.end.timestamp())
        return p

    def settled(self, now: datetime, settle: timedelta) -> bool:
        """Closed long enough ago that late-ingested matches have arrived."""
        return self.end is not None and now >= self.end + settle


def patch_windows(reg: Registry, buffer_s: int) -> list[Window]:
    majors = [p for p in reg.tracked() if p.kind == "patch"]
    out = []
    for k, p in enumerate(majors):
        start = p.posted_dt + timedelta(seconds=buffer_s)
        end = majors[k + 1].posted_dt if k + 1 < len(majors) else None
        role = "current" if p.id == reg.state.current else "baseline" if p.id == reg.state.baseline else "history"
        out.append(Window(p.id, role, start, end))
    return out
