"""Machine-local bot state in data/local/bot.json (git-ignored, never published).

Holds the Discord IDs, the bot-created webhook's token, and timers. The
webhook token is a secret: it is only ever written here and to
data/local/webhook_url.txt for the owner to copy into GitHub.
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path


@dataclass
class BotState:
    guild_id: int | None = None
    channel_id: int | None = None
    webhook_id: int | None = None
    webhook_token: str | None = None
    message_id: int | None = None
    paused: bool = False
    steam_build: str | None = None  # last Steam buildid seen for Deadlock
    last_refresh_at: float | None = None
    last_success_at: float | None = None

    @property
    def webhook_url(self) -> str | None:
        if self.webhook_id and self.webhook_token:
            return f"https://discord.com/api/webhooks/{self.webhook_id}/{self.webhook_token}"
        return None

    def __repr__(self) -> str:  # never print the token
        shown = {f.name: getattr(self, f.name) for f in fields(self) if f.name != "webhook_token"}
        return f"BotState({shown}, webhook_token={'set' if self.webhook_token else 'unset'})"


def load_state(local_dir: Path) -> BotState:
    p = local_dir / "bot.json"
    if not p.exists():
        return BotState()
    raw = json.loads(p.read_text(encoding="utf-8"))
    known = {f.name for f in fields(BotState)}
    return BotState(**{k: v for k, v in raw.items() if k in known})


def save_state(local_dir: Path, st: BotState) -> None:
    local_dir.mkdir(parents=True, exist_ok=True)
    p = local_dir / "bot.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(st), indent=1), encoding="utf-8")
    os.replace(tmp, p)
    if st.webhook_url:
        (local_dir / "webhook_url.txt").write_text(
            "# Secret. Paste into GitHub: Settings > Secrets and variables > Actions >\n"
            "# New repository secret, name DEADTRACK_WEBHOOK_URL.\n" + st.webhook_url + "\n",
            encoding="utf-8")
