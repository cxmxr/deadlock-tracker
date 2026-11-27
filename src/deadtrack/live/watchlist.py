"""Who wants a DM when something changes (data/local/watch.db, never published)."""
from __future__ import annotations

import sqlite3
from pathlib import Path

ANY_PATCH = "*"  # watch every patch


class Watchlist:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.execute("CREATE TABLE IF NOT EXISTS watch (user_id INTEGER, subject TEXT, "
                        "PRIMARY KEY (user_id, subject))")
        self.db.commit()

    def add(self, user_id: int, subject: str) -> bool:
        cur = self.db.execute("INSERT OR IGNORE INTO watch VALUES (?, ?)", (user_id, subject))
        self.db.commit()
        return cur.rowcount > 0

    def remove(self, user_id: int, subject: str) -> bool:
        cur = self.db.execute("DELETE FROM watch WHERE user_id = ? AND subject = ?", (user_id, subject))
        self.db.commit()
        return cur.rowcount > 0

    def of(self, user_id: int) -> list[str]:
        return [r[0] for r in self.db.execute("SELECT subject FROM watch WHERE user_id = ? ORDER BY subject", (user_id,))]

    def recipients(self, subjects: set[str]) -> dict[int, list[str]]:
        """user_id -> the watched subjects that changed (ANY_PATCH users always included)."""
        out: dict[int, list[str]] = {}
        for uid, subj in self.db.execute("SELECT user_id, subject FROM watch"):
            if subj == ANY_PATCH or subj in subjects:
                out.setdefault(uid, []).append(subj)
        return out

    def close(self) -> None:
        self.db.close()
