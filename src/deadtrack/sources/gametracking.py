"""Every Deadlock build, from SteamTracking/GameTracking-Deadlock on GitHub.

That repository commits the game's extracted files on every Steam update,
one commit per client version (message "6875 | 6 files | M ..."). It sees
builds within minutes, including ones Valve ships without patch notes, and
before deadlock-api has their data.

For each new build this module records:
- which kinds of files changed (gameplay data, engine/code, UI, text ...);
- for gameplay data files (scripts/*.vdata), each changed value, tied to
  the hero, ability or item block it sits in, so it reads as
  "Zipline Mastery · behaviour flags: + non combat".
"""
from __future__ import annotations

import logging
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import aiohttp

from ..http import Http

log = logging.getLogger(__name__)
REPO = "SteamTracking/GameTracking-Deadlock"
API = f"https://api.github.com/repos/{REPO}"
RAW = f"https://raw.githubusercontent.com/{REPO}"
_MSG = re.compile(r"^(\d{4,6})\b")
_TOP = re.compile(r"^([A-Za-z_][\w.]*)\s*=")
_KEYVAL = re.compile(r'^(\s*)"?([A-Za-z_][\w.]*)"?\s*(?:=\s*)?(.*)$')
_BLOCK = re.compile(r'^(\s*)"?([A-Za-z_][\w.]*)"?\s*(?:=\s*)?(\{)?\s*$')

# Path prefix -> human category. First match wins.
CATEGORIES: list[tuple[str, str]] = [
    ("game/citadel/pak01_dir/scripts/", "gameplay data"),
    ("game/citadel/pak01_dir/resource/localization", "text"),
    ("game/citadel/pak01_dir/panorama", "interface"),
    ("game/citadel/pak01_dir/soundevents", "sounds"),
    ("game/citadel/pak01_dir/particles", "effects"),
    ("game/citadel/pak01_dir/maps", "map"),
    ("game/citadel/pak01_dir/", "game files"),
    ("DumpSource2/", "engine/code"),
    ("Protobufs/", "network/protocol"),
    ("game/citadel/bin", "engine/code"),
]
IGNORED = ("game/citadel/steam.inf", "manifests/", "game/citadel/pak01_dir.txt", "files.json")
GAMEPLAY_FILES = re.compile(r"scripts/[\w/]+\.vdata$")
MAX_VALUE_CHARS = 2000  # stored; descriptions shorten further
SHOW_CHARS = 60


@dataclass
class ValueEdit:
    path: list[str]  # enclosing blocks, outermost first, e.g. ["upgrade_x", "m_mapAbilityProperties", "AbilityCooldown"]
    key: str
    old: str | None
    new: str | None


@dataclass
class EntityEdits:
    file: str
    block: str  # top-level class name in the file, e.g. "ability_zipline_mastery"
    name: str | None = None  # display name if known ("Zipline Mastery")
    hero: str | None = None
    kind: str | None = None  # "ability", "item", "hero" ...
    edits: list[ValueEdit] = field(default_factory=list)


@dataclass
class BuildUpdate:
    client_version: int
    sha: str
    committed_at: str  # ISO UTC
    url: str
    categories: dict[str, int] = field(default_factory=dict)
    entities: list[EntityEdits] = field(default_factory=list)
    other_files: list[str] = field(default_factory=list)  # gameplay-relevant non-vdata, e.g. regions.txt
    summary: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "BuildUpdate":
        d = dict(d)
        d["entities"] = [EntityEdits(**{**e, "edits": [ValueEdit(**v) for v in e["edits"]]}) for e in d["entities"]]
        return cls(**d)


def category(path: str) -> str | None:
    if path.startswith(IGNORED) or path in IGNORED:
        return None
    for prefix, cat in CATEGORIES:
        if path.startswith(prefix):
            return cat
    return "other"


def _clip(s: str | None) -> str | None:
    if s is None:
        return None
    s = s.strip().rstrip(",").strip()
    return s if len(s) <= MAX_VALUE_CHARS else s[: MAX_VALUE_CHARS - 1] + "…"


def enclosing_path(lines: list[str], idx: int) -> list[str]:
    """Names of the blocks around line ``idx`` (0-based), outermost first."""
    path: list[str] = []
    want_indent = len(lines[idx]) - len(lines[idx].lstrip()) if idx < len(lines) else 99
    i = idx - 1
    while i >= 0 and want_indent > 0:
        ln = lines[i]
        stripped = ln.strip()
        indent = len(ln) - len(ln.lstrip())
        if stripped and indent < want_indent:
            m = _BLOCK.match(ln)
            name = None
            if m:
                name = m.group(2)
            elif stripped == "{" and i > 0:
                m2 = _BLOCK.match(lines[i - 1])
                name = m2.group(2) if m2 else None
                i -= 1
            if name:
                path.append(name)
                want_indent = indent
        i -= 1
    if want_indent > 0 or not path:
        # Reached the top: find the top-level "name =" line above.
        j = idx
        while j >= 0:
            m = _TOP.match(lines[j])
            if m:
                if not path or path[-1] != m.group(1):
                    path.append(m.group(1))
                break
            j -= 1
    return list(reversed(path))


def parse_patch(patch: str, new_lines: list[str] | None) -> list[tuple[list[str], ValueEdit]]:
    """Pair removed/added lines in a unified diff into value edits, each with its block path."""
    out: list[tuple[list[str], ValueEdit]] = []
    removed: dict[str, tuple[str, int]] = {}
    new_no = 0

    def flush() -> None:
        for key, (val, pos) in removed.items():
            path = enclosing_path(new_lines, pos) if new_lines else []
            out.append((path, ValueEdit(path[1:], key, _clip(val), None)))
        removed.clear()

    for raw in patch.splitlines():
        if raw.startswith("@@"):
            flush()
            m = re.search(r"\+(\d+)", raw)
            new_no = int(m.group(1)) - 1 if m else 0
            continue
        tag, body = (raw[:1], raw[1:]) if raw else (" ", "")
        if tag == "-":
            kv = _KEYVAL.match(body)
            if kv and kv.group(3):
                removed[kv.group(2)] = (kv.group(3), new_no)
            continue
        if tag == "+":
            kv = _KEYVAL.match(body)
            if kv and kv.group(3):
                key = kv.group(2)
                old = removed.pop(key, (None, new_no))[0]
                path = enclosing_path(new_lines, new_no) if new_lines else []
                out.append((path, ValueEdit(path[1:], key, _clip(old), _clip(kv.group(3)))))
            new_no += 1
            continue
        flush()
        new_no += 1
    flush()
    return out


def describe_edit(e: ValueEdit) -> str:
    """'behaviour flags: + NON_COMBAT' / 'AbilityCooldown: "20" -> "22"'."""
    label = e.path[-1] if e.path and e.key in ("m_strValue", "m_value", "value") else e.key
    label = re.sub(r"^m_(?:str|fl|n|i|b|e|vec|map|bits?)?", "", label) or label
    label = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", label).replace("Bits", "flags").lower()
    if e.old and e.new and "|" in (e.old + e.new):
        a = {t.strip().strip('"') for t in e.old.strip('"').split("|")}
        b = {t.strip().strip('"') for t in e.new.strip('"').split("|")}
        short = lambda t: re.sub(r"^[A-Z_]*?(BEHAVIOR|STATE|FLAG)_", "", t).replace("_", " ").lower()  # noqa: E731
        parts = [f"+ {short(t)}" for t in sorted(b - a)] + [f"− {short(t)}" for t in sorted(a - b)]
        return f"{label}: {', '.join(parts)}"
    sh = lambda v: v if len(v) <= SHOW_CHARS else v[: SHOW_CHARS - 1] + "…"  # noqa: E731
    if e.old is None:
        return f"{label}: added {sh(e.new)}"
    if e.new is None:
        return f"{label}: removed (was {sh(e.old)})"
    return f"{label}: {sh(e.old)} → {sh(e.new)}"


def display_name(ent: "EntityEdits") -> str:
    name = ent.name if ent.name and ent.name != ent.block else humanize_block(ent.block)
    return f"{ent.hero}: {name}" if ent.hero else name


def humanize_block(block: str) -> str:
    b = re.sub(r"^(citadel_ability_|citadel_|ability_|upgrade_|hero_|npc_)", "", block)
    return b.replace("_", " ").strip().title() or block


def summarize(b: BuildUpdate) -> str:
    if b.entities:
        # The same edit on many entries (e.g. one setting added to every hero) reads as one line.
        seen: dict[str, list[str]] = {}
        for ent in b.entities:
            for e in ent.edits:
                seen.setdefault(describe_edit(e), []).append(display_name(ent))
        parts = []
        for desc, who in sorted(seen.items(), key=lambda kv: -len(kv[1])):
            if len(who) >= 5:
                parts.append(f"{len(who)} entries ({desc})")
        singles = [(desc, who) for desc, who in seen.items() if len(who) < 5]
        by_who: dict[str, list[str]] = {}
        for desc, who in singles:
            for w in who:
                by_who.setdefault(w, []).append(desc)
        parts += [f"{w} ({'; '.join(d[:2])}{' …' if len(d) > 2 else ''})" for w, d in by_who.items()]
        more = f" +{len(parts) - 4} more" if len(parts) > 4 else ""
        return "Game data: " + "; ".join(parts[:4]) + more
    if b.other_files:
        return "Game config: " + ", ".join(Path(f).name for f in b.other_files)
    cats = [c for c in b.categories if c != "gameplay data"]
    if cats:
        return "No gameplay data changed (" + ", ".join(cats) + ")"
    return "Version bump only, no files changed"


class GameTracking:
    """Fetches and caches build commits. Commit details are immutable (keyed by sha)."""

    def __init__(self, cache_dir: Path, user_agent: str, token: str | None = None) -> None:
        self.user_agent = user_agent
        self.token = token
        self._session: aiohttp.ClientSession | None = None
        # Own cached client, so GitHub headers never mix with other APIs.
        self.http = Http(cache_dir, user_agent, fetcher=self._fetch)

    def _headers(self) -> dict[str, str]:
        h = {"User-Agent": self.user_agent, "Accept": "application/vnd.github+json"}
        if self.token:
            h["Authorization"] = f"Bearer {self.token}"
        return h

    async def _json(self, url: str, params: dict | None = None, *, ttl: float | None = None, immutable=False):
        return await self.http.get_json(url, params, ttl=ttl, immutable=immutable)

    async def _fetch(self, url: str, params: dict[str, str]):
        from ..http import RawResponse
        if self._session is None:
            self._session = aiohttp.ClientSession(headers=self._headers(), timeout=aiohttp.ClientTimeout(total=120))
        async with self._session.get(url, params=params) as r:
            return RawResponse(r.status, dict(r.headers), await r.text())

    async def close(self) -> None:
        if self._session:
            await self._session.close()

    async def recent_commits(self, ttl: float, per_page: int = 30) -> list[dict]:
        return await self._json(f"{API}/commits", {"sha": "master", "per_page": per_page}, ttl=ttl)

    async def commit(self, sha: str) -> dict:
        return await self._json(f"{API}/commits/{sha}", immutable=True)

    async def file_lines(self, sha: str, path: str, cache_dir: Path) -> list[str] | None:
        p = cache_dir / f"{sha[:12]}-{path.replace('/', '_')}"
        if p.exists():
            return p.read_text(encoding="utf-8", errors="replace").splitlines()
        if self._session is None:
            self._session = aiohttp.ClientSession(headers=self._headers(), timeout=aiohttp.ClientTimeout(total=120))
        try:
            async with self._session.get(f"{RAW}/{sha}/{path}") as r:
                if r.status != 200:
                    return None
                text = await r.text(errors="replace")
        except aiohttp.ClientError as e:
            log.warning("raw %s failed: %s", path, e)
            return None
        cache_dir.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return text.splitlines()


async def build_updates(gt: GameTracking, known: dict[int, BuildUpdate], since_version: int, names: dict[str, dict],
                        cache_dir: Path, ttl: float) -> list[BuildUpdate]:
    """New BuildUpdates for commits with client version > since_version not already known.

    ``names`` maps a block/class name to {"name", "hero", "kind"}.
    """
    new: list[BuildUpdate] = []
    for c in await gt.recent_commits(ttl):
        m = _MSG.match(c["commit"]["message"])
        if not m:
            continue
        v = int(m.group(1))
        if v <= since_version or v in known:
            continue
        detail = await gt.commit(c["sha"])
        b = BuildUpdate(v, c["sha"], detail["commit"]["committer"]["date"], detail.get("html_url", ""))
        by_block: dict[tuple[str, str], EntityEdits] = {}
        for f in detail.get("files") or []:
            path = f["filename"]
            cat = category(path)
            if cat is None:
                continue
            b.categories[cat] = b.categories.get(cat, 0) + 1
            if cat != "gameplay data":
                continue
            if not GAMEPLAY_FILES.search(path):
                b.other_files.append(path)
                continue
            patch = f.get("patch")
            if not patch:  # GitHub omits patches for very large diffs
                b.other_files.append(path)
                continue
            lines = await gt.file_lines(c["sha"], path, cache_dir)
            for block_path, edit in parse_patch(patch, lines):
                block = block_path[0] if block_path else "?"
                ent = by_block.get((path, block))
                if ent is None:
                    info = names.get(block, {})
                    ent = EntityEdits(Path(path).name, block, info.get("name"), info.get("hero"), info.get("kind"))
                    by_block[(path, block)] = ent
                ent.edits.append(edit)
        b.entities = list(by_block.values())
        b.summary = summarize(b)
        new.append(b)
    return sorted(new, key=lambda x: x.client_version)


def block_names(heroes: list[dict], items: list[dict]) -> dict[str, dict]:
    """class_name -> display info, from deadlock-api assets."""
    hero_by_id = {h["id"]: h["name"] for h in heroes}
    uses: dict[str, int] = {}
    for h in heroes:
        for cls in (h.get("items") or {}).values():
            uses[cls] = uses.get(cls, 0) + 1
    out: dict[str, dict] = {}
    for h in heroes:
        out[h["class_name"]] = {"name": h["name"], "hero": None, "kind": "hero"}
    for i in items:
        if i.get("name"):
            kind = {"upgrade": "item", "ability": "ability", "weapon": "weapon"}.get(i.get("type"), i.get("type"))
            shared = uses.get(i["class_name"], 0) > 1  # jump, zipline boost ...: every hero has it
            out[i["class_name"]] = {"name": i["name"], "hero": None if shared else hero_by_id.get(i.get("hero")),
                                    "kind": kind}
    return out


def parse_time(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))
