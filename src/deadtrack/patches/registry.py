"""Which patches exist, which one is the baseline and which is current.

Rules (from the approved plan):
- No backfill. On first run, the newest patch is *current* and the one before
  it is the *baseline*. Nothing older is tracked.
- A later patch post rolls forward: current becomes the baseline.
- A post with fewer than ``hotfix_max_lines`` change lines is a hotfix and is
  folded into the current patch, so the baseline does not move.
- Announcements without change lines (events, hero teasers) are ignored.
- A forum copy and a Steam copy of one patch are merged by patch ID.
- Edits are kept as revisions (content hash plus time first seen).
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Callable, Iterable

from ..sources import Post
from .text import Line, content_hash, to_lines

_TITLE_DATE = re.compile(r"(\d{2})-(\d{2})-(\d{4})")
_PATCHY_TITLE = re.compile(r"update|patch|hotfix|\d{2}-\d{2}-\d{4}", re.I)
MIN_PATCH_LINES = 3


def patch_id_for(post: Post) -> str:
    m = _TITLE_DATE.search(post.title)
    if m:
        mm, dd, yyyy = m.groups()
        try:
            return date(int(yyyy), int(mm), int(dd)).isoformat()
        except ValueError:
            pass
    return post.posted_at.date().isoformat()


def change_line_count(lines: list[Line]) -> int:
    return sum(1 for ln in lines if ln.is_bullet)


def is_patch_post(post: Post, lines: list[Line]) -> bool:
    return bool(_PATCHY_TITLE.search(post.title)) and change_line_count(lines) >= MIN_PATCH_LINES


@dataclass
class SourceRef:
    source: str
    key: str
    url: str
    posted_at: str


@dataclass
class Revision:
    hash: str
    seen_at: str
    source: str
    line_count: int


@dataclass
class PatchRecord:
    id: str  # "2026-11-04", from the title date
    title: str
    posted_at: str  # ISO UTC, earliest copy
    kind: str  # "patch" or "hotfix"
    lines: list[Line]
    content_hash: str
    sources: list[SourceRef] = field(default_factory=list)
    revisions: list[Revision] = field(default_factory=list)
    folded_into: str | None = None  # for hotfixes: the patch they belong to
    kind_locked: bool = False  # set by a manual override; edits then keep the kind
    game_version: int | None = None
    game_version_basis: str = ""
    previous_version: int | None = None  # the build just before game_version

    @property
    def posted_dt(self) -> datetime:
        return datetime.fromisoformat(self.posted_at)

    @property
    def change_lines(self) -> int:
        return change_line_count(self.lines)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["lines"] = [ln.to_dict() for ln in self.lines]
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "PatchRecord":
        d = dict(d)
        d["lines"] = [Line.from_dict(x) for x in d["lines"]]
        d["sources"] = [SourceRef(**x) for x in d.get("sources", [])]
        d["revisions"] = [Revision(**x) for x in d.get("revisions", [])]
        return cls(**d)


@dataclass
class TrackingState:
    baseline: str | None = None
    current: str | None = None
    # Earlier baselines, newest last. History grows forward only.
    history: list[str] = field(default_factory=list)
    started_at: str | None = None


@dataclass
class UpdateResult:
    new_patches: list[str] = field(default_factory=list)
    new_hotfixes: list[str] = field(default_factory=list)
    revised: list[str] = field(default_factory=list)
    rolled_over: bool = False


class Registry:
    def __init__(
        self,
        patches: dict[str, PatchRecord] | None = None,
        state: TrackingState | None = None,
        *,
        hotfix_max_lines: int = 10,
        balance_counter: Callable[[list[Line]], int] | None = None,
        kind_overrides: dict[str, str] | None = None,
    ) -> None:
        self.patches: dict[str, PatchRecord] = patches or {}
        self.state = state or TrackingState()
        self.hotfix_max_lines = hotfix_max_lines
        # Counts gameplay lines (not fixes/UI). Without one (no game data yet),
        # every change line counts.
        self.balance_counter = balance_counter
        self.kind_overrides = dict(kind_overrides or {})

    # -- queries ---------------------------------------------------------
    @property
    def baseline(self) -> PatchRecord | None:
        return self.patches.get(self.state.baseline or "")

    @property
    def current(self) -> PatchRecord | None:
        return self.patches.get(self.state.current or "")

    def tracked(self) -> list[PatchRecord]:
        """Patches and hotfixes from the first baseline onward, oldest first."""
        start = (self.state.history[0] if self.state.history else self.state.baseline) or ""
        return sorted((p for p in self.patches.values() if p.id >= start), key=lambda p: p.posted_at)

    def hotfixes_of(self, patch_id: str) -> list[PatchRecord]:
        return sorted((p for p in self.patches.values() if p.folded_into == patch_id), key=lambda p: p.posted_at)

    # -- updates ---------------------------------------------------------
    def update(self, posts: Iterable[Post], now: datetime | None = None) -> UpdateResult:
        now = now or datetime.now(timezone.utc)
        res = UpdateResult()
        candidates: dict[str, list[tuple[Post, list[Line]]]] = {}
        for post in posts:
            lines = to_lines(post.body, post.body_format)
            if is_patch_post(post, lines):
                candidates.setdefault(patch_id_for(post), []).append((post, lines))

        floor = (self.state.history[0] if self.state.history else self.state.baseline)
        for pid in sorted(candidates):
            if floor and pid < floor:
                continue  # no backfill
            copies = sorted(candidates[pid], key=lambda c: (-change_line_count(c[1]), c[0].source != "steam"))
            best_post, best_lines = copies[0]
            h = content_hash(best_lines)
            rec = self.patches.get(pid)
            if rec is None:
                rec = PatchRecord(
                    id=pid,
                    title=best_post.title,
                    posted_at=min(p.posted_at for p, _ in copies).isoformat(),
                    kind=self._kind_for(best_lines),
                    lines=best_lines,
                    content_hash=h,
                    revisions=[Revision(h, now.isoformat(), best_post.source, len(best_lines))],
                )
                self.patches[pid] = rec
                (res.new_patches if rec.kind == "patch" else res.new_hotfixes).append(pid)
            elif rec.content_hash != h:
                rec.lines, rec.content_hash, rec.title = best_lines, h, best_post.title
                rec.revisions.append(Revision(h, now.isoformat(), best_post.source, len(best_lines)))
                if not rec.kind_locked:
                    rec.kind = self._kind_for(best_lines)
                res.revised.append(pid)
            known = {(s.source, s.key) for s in rec.sources}
            for p, _ in copies:
                if (p.source, p.key) not in known:
                    rec.sources.append(SourceRef(p.source, p.key, p.url, p.posted_at.isoformat()))

        for pid, kind in self.kind_overrides.items():
            if pid in self.patches:
                self.set_kind(pid, kind)
        res.rolled_over = self._advance(now)
        # Report only what survived the no-backfill cut.
        res.new_patches = [p for p in res.new_patches if p in self.patches]
        res.new_hotfixes = [p for p in res.new_hotfixes if p in self.patches]
        return res

    def _advance(self, now: datetime) -> bool:
        majors = sorted((p for p in self.patches.values() if p.kind == "patch"), key=lambda p: p.posted_at)
        rolled = False
        if self.state.current is None:
            if majors:
                self.state.current = majors[-1].id
                self.state.baseline = majors[-2].id if len(majors) > 1 else None
                self.state.started_at = now.isoformat()
        else:
            cur = self.current
            for p in majors:
                if cur is not None and p.posted_at > cur.posted_at:
                    if self.state.baseline:
                        self.state.history.append(self.state.baseline)
                    self.state.baseline, self.state.current = cur.id, p.id
                    cur = p
                    rolled = True
        # Fold hotfixes into the patch that was current when they were posted.
        anchors = [p for p in majors if not self.state.baseline or p.id >= self.state.baseline]
        for h in (p for p in self.patches.values() if p.kind == "hotfix"):
            owner = [a for a in anchors if a.posted_at <= h.posted_at]
            h.folded_into = owner[-1].id if owner else None
        # Drop anything older than the first tracked baseline (e.g. a pre-tracking hotfix).
        floor = (self.state.history[0] if self.state.history else self.state.baseline) or self.state.current
        if floor:
            for pid in [k for k, p in self.patches.items() if p.id < floor]:
                del self.patches[pid]
        return rolled

    def _kind_for(self, lines: list[Line]) -> str:
        n = self.balance_counter(lines) if self.balance_counter else change_line_count(lines)
        return "patch" if n >= self.hotfix_max_lines else "hotfix"

    def set_kind(self, patch_id: str, kind: str) -> None:
        """Manual override (from overrides.yaml): force a post to be a patch or a hotfix."""
        if kind not in ("patch", "hotfix"):
            raise ValueError(kind)
        rec = self.patches[patch_id]
        rec.kind, rec.kind_locked = kind, True
