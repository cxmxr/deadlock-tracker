"""Notice when Steam finishes updating Deadlock, by watching two files Steam
already writes. Read-only: nothing in Steam or the game folder is changed.

  steamapps/appmanifest_1422450.acf   "buildid", "StateFlags" (4 = fully installed)
  steamapps/common/Deadlock/game/citadel/steam.inf   ClientVersion=6871
"""
from __future__ import annotations

import logging
import re
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)
APP_ID = 1422450
STATE_FULLY_INSTALLED = 4
_KV = re.compile(r'^\s*"([^"]+)"\s+"([^"]*)"', re.M)


@dataclass(frozen=True)
class InstallInfo:
    manifest: Path
    steam_inf: Path | None


@dataclass(frozen=True)
class BuildState:
    buildid: str | None
    state_flags: int | None
    client_version: int | None

    @property
    def installed(self) -> bool:
        # Bit 4 = fully installed. While updating, other bits are set (e.g. 1026, 1542).
        return self.state_flags == STATE_FULLY_INSTALLED


def steam_root() -> Path | None:
    if sys.platform != "win32":
        return None
    import winreg
    for hive, key, value in ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
                             (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath")):
        try:
            with winreg.OpenKey(hive, key) as k:
                p = Path(winreg.QueryValueEx(k, value)[0])
                if p.exists():
                    return p
        except OSError:
            continue
    return None


def find_install(root: Path | None = None) -> InstallInfo | None:
    root = root or steam_root()
    if not root:
        return None
    libs = [root]
    vdf = root / "steamapps" / "libraryfolders.vdf"
    if vdf.exists():
        libs += [Path(m.replace("\\\\", "\\")) for m in re.findall(r'"path"\s+"([^"]+)"', vdf.read_text(encoding="utf-8", errors="replace"))]
    for lib in libs:
        man = lib / "steamapps" / f"appmanifest_{APP_ID}.acf"
        if man.exists():
            kv = dict(_KV.findall(man.read_text(encoding="utf-8", errors="replace")))
            inf = lib / "steamapps" / "common" / kv.get("installdir", "Deadlock") / "game" / "citadel" / "steam.inf"
            return InstallInfo(man, inf if inf.exists() else None)
    return None


def read_state(info: InstallInfo) -> BuildState:
    try:
        kv = dict(_KV.findall(info.manifest.read_text(encoding="utf-8", errors="replace")))
    except OSError:
        kv = {}
    cv = None
    if info.steam_inf and info.steam_inf.exists():
        m = re.search(r"^ClientVersion=(\d+)", info.steam_inf.read_text(encoding="utf-8", errors="replace"), re.M)
        cv = int(m.group(1)) if m else None
    flags = kv.get("StateFlags")
    return BuildState(kv.get("buildid"), int(flags) if flags and flags.isdigit() else None, cv)


def _newer(build: str, last: str | None) -> bool:
    """Steam build ids grow; a stale manifest write must not count as an update."""
    if last is None:
        return True
    try:
        return int(build) > int(last)
    except ValueError:
        return build != last


class SteamWatcher:
    """Calls ``on_update(state)`` once per newly installed build.

    Uses watchdog (file-system events, no polling). Events are debounced:
    Steam writes the manifest many times while downloading.
    """

    def __init__(self, info: InstallInfo, last_build: str | None, on_update: Callable[[BuildState], None],
                 debounce_s: float = 20.0) -> None:
        self.info = info
        self.last_build = last_build
        self.on_update = on_update
        self.debounce_s = debounce_s
        self._timer: threading.Timer | None = None
        self._lock = threading.Lock()
        self._observer = None

    def check(self) -> BuildState | None:
        """Compare the files with the last build seen; fire if a new build is fully installed."""
        st = read_state(self.info)
        with self._lock:
            if st.installed and st.buildid and _newer(st.buildid, self.last_build):
                self.last_build = st.buildid
                fire = True
            else:
                fire = False
        if fire:
            log.info("Steam finished installing Deadlock build %s (client %s)", st.buildid, st.client_version)
            self.on_update(st)
            return st
        return None

    def _poke(self) -> None:
        with self._lock:
            if self._timer:
                self._timer.cancel()
            self._timer = threading.Timer(self.debounce_s, self.check)
            self._timer.daemon = True
            self._timer.start()

    def start(self) -> None:
        from watchdog.events import FileSystemEventHandler
        from watchdog.observers import Observer

        watched = {self.info.manifest.name}
        if self.info.steam_inf:
            watched.add(self.info.steam_inf.name)
        poke = self._poke

        class Handler(FileSystemEventHandler):
            def on_any_event(self, event):  # noqa: N802 - watchdog API
                names = {Path(getattr(event, "src_path", "")).name, Path(getattr(event, "dest_path", "") or "").name}
                if names & watched:
                    poke()

        self._observer = Observer()
        self._observer.schedule(Handler(), str(self.info.manifest.parent), recursive=False)
        if self.info.steam_inf:
            self._observer.schedule(Handler(), str(self.info.steam_inf.parent), recursive=False)
        self._observer.daemon = True
        self._observer.start()

    def stop(self) -> None:
        if self._observer:
            self._observer.stop()
        if self._timer:
            self._timer.cancel()
