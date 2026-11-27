"""Settings shared by the live bot and the autonomous run."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import __version__

ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Bracket:
    name: str
    label: str
    params: dict[str, int | str]


DEFAULT_BRACKETS: tuple[Bracket, ...] = (
    Bracket("ranked", "All ranked", {"match_mode": "ranked"}),
    # Badge = tier * 10 + subtier; Phantom is tier 9, so 91 is Phantom 1.
    Bracket("phantom_plus", "Phantom+", {"match_mode": "ranked", "min_average_badge": 91}),
)


@dataclass(frozen=True)
class Settings:
    data_dir: Path = ROOT / "data"
    # Generic client name: no personal or project details go to outside services.
    user_agent: str = f"deadtrack/{__version__}"
    deadlock_api: str = "https://api.deadlock-api.com"
    steam_api: str = "https://api.steampowered.com"
    app_id: int = 1422450

    # Matches in the first minutes after notes go up can still be on the old build.
    window_buffer_s: int = 30 * 60
    # A post with fewer change lines than this is folded into the current patch.
    hotfix_max_lines: int = 10
    # A closed stats window is re-collected until this long after it ends (ingest lag).
    closed_window_settle_s: int = 48 * 3600
    # TTLs for data that can change.
    feed_ttl_s: int = 10 * 60
    versions_ttl_s: int = 30 * 60
    open_stats_ttl_s: int = 3 * 3600
    builds_ttl_s: int = 5 * 60
    # Below this many games for the least-played hero, a window is "provisional".
    provisional_min_hero_matches: int = 2000

    brackets: tuple[Bracket, ...] = field(default=DEFAULT_BRACKETS)

    # Publishing (public repository, so not secret).
    github_repo: str = "cxmxr/deadlock-tracker"
    pages_url: str = "https://cxmxr.github.io/deadlock-tracker/"
    workflow_file: str = "update.yml"

    # Live bot timing.
    lease_s: int = 2 * 3600  # how long a "live" claim on the dashboard lasts
    lease_renew_s: int = 3600
    daily_check_s: int = 24 * 3600
    stale_on_click_s: int = 12 * 3600
    steam_retry_s: tuple[int, ...] = (0, 5 * 60, 15 * 60, 30 * 60, 3600, 3 * 3600, 6 * 3600)

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache" / "http"

    @property
    def icon_cache_dir(self) -> Path:
        return self.data_dir / "cache" / "icons"

    @property
    def local_dir(self) -> Path:
        """Machine-local state (Discord IDs, webhook token, watchlists). Never published."""
        return self.data_dir / "local"


def read_env(path: Path | None = None) -> dict[str, str]:
    """KEY=value lines from .env (values are never logged)."""
    p = path or ROOT / ".env"
    out: dict[str, str] = {}
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    return out
