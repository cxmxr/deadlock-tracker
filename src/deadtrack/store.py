"""Saved state as plain JSON files under ``data/``.

data/
  state.json                     baseline, current, history
  patches/<patch_id>.json        one patch or hotfix, with lines and revisions
  gamedata/fingerprints.json     client_version -> gameplay fingerprint
  gamedata/<version>/summary.json
  gamedata/<version>/catalog.json  hero, ability and item names
  changes/<patch_id>.json        labelled lines, verdicts, game-data check
  stats/<patch_id>/<bracket>.json
  cache/http/...                 raw responses (see http.py)
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .patches.registry import PatchRecord, Registry, TrackingState


def _write(p: Path, data: Any) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    os.replace(tmp, p)


def _read(p: Path, default: Any = None) -> Any:
    if not p.exists():
        return default
    return json.loads(p.read_text(encoding="utf-8"))


class Store:
    def __init__(self, root: Path) -> None:
        self.root = root

    # registry
    def load_registry(self, hotfix_max_lines: int, **kw: Any) -> Registry:
        state = TrackingState(**_read(self.root / "state.json", {}))
        patches = {}
        pdir = self.root / "patches"
        if pdir.exists():
            for f in sorted(pdir.glob("*.json")):
                rec = PatchRecord.from_dict(_read(f))
                patches[rec.id] = rec
        return Registry(patches, state, hotfix_max_lines=hotfix_max_lines, **kw)

    def save_registry(self, reg: Registry) -> None:
        _write(self.root / "state.json", asdict(reg.state))
        pdir = self.root / "patches"
        keep = set(reg.patches)
        for rec in reg.patches.values():
            _write(pdir / f"{rec.id}.json", rec.to_dict())
        if pdir.exists():
            for f in pdir.glob("*.json"):
                if f.stem not in keep:
                    f.unlink()

    # game data
    def fingerprints(self) -> dict[str, str]:
        return _read(self.root / "gamedata" / "fingerprints.json", {})

    def save_fingerprints(self, fps: dict[str, str]) -> None:
        _write(self.root / "gamedata" / "fingerprints.json", dict(sorted(fps.items())))

    def save_gamedata(self, version: int, summary: dict) -> None:
        _write(self.root / "gamedata" / str(version) / "summary.json", summary)

    def gamedata_summary(self, version: int) -> dict | None:
        return _read(self.root / "gamedata" / str(version) / "summary.json")

    def save_catalog(self, version: int, catalog: dict) -> None:
        _write(self.root / "gamedata" / str(version) / "catalog.json", catalog)
        _write(self.root / "gamedata" / "latest_catalog.json", {"client_version": version})

    def latest_catalog(self) -> dict | None:
        ptr = _read(self.root / "gamedata" / "latest_catalog.json")
        return _read(self.root / "gamedata" / str(ptr["client_version"]) / "catalog.json") if ptr else None

    # game builds (from GameTracking-Deadlock)
    def load_builds(self) -> list[dict]:
        return _read(self.root / "builds.json", [])

    def save_builds(self, builds: list[dict]) -> None:
        _write(self.root / "builds.json", sorted(builds, key=lambda b: b["client_version"]))

    # meta snapshot (what the bot and web page show)
    def save_meta(self, meta: dict) -> None:
        _write(self.root / "meta.json", meta)

    def load_meta(self) -> dict | None:
        return _read(self.root / "meta.json")

    # change reports
    def save_changes(self, patch_id: str, report: dict) -> None:
        _write(self.root / "changes" / f"{patch_id}.json", report)

    def load_changes(self, patch_id: str) -> dict | None:
        return _read(self.root / "changes" / f"{patch_id}.json")

    # stats
    def stats_path(self, patch_id: str, bracket: str) -> Path:
        return self.root / "stats" / patch_id / f"{bracket}.json"

    def load_stats(self, patch_id: str, bracket: str) -> dict | None:
        return _read(self.stats_path(patch_id, bracket))

    def save_stats(self, patch_id: str, bracket: str, data: dict) -> None:
        _write(self.stats_path(patch_id, bracket), data)
