"""Polite, cached HTTP for JSON APIs.

- One request at a time across all hosts (deadlock-api asks clients not to
  send uncached queries in parallel).
- Honours ``Retry-After`` on 429/503. A 504 is not retried: deadlock-api fails
  the same query again for a few minutes, so the caller must narrow it.
- Responses are cached on disk. ``immutable`` entries never expire (versioned
  game data, closed stats windows); others expire after ``ttl`` seconds.
- If the network fails and a stale copy exists, the stale copy is returned and
  the failure is recorded in ``stale_hits``.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Mapping

import aiohttp

log = logging.getLogger(__name__)

Params = Mapping[str, int | str | bool | None]


class HttpError(Exception):
    def __init__(self, status: int, url: str, body: str = "") -> None:
        super().__init__(f"HTTP {status} for {url}: {body[:200]}")
        self.status = status
        self.url = url


class QueryTimeout(HttpError):
    """deadlock-api ran out of time on this query (504). Narrow the filters."""


@dataclass
class RawResponse:
    status: int
    headers: Mapping[str, str]
    text: str


Fetcher = Callable[[str, dict[str, str]], Awaitable[RawResponse]]


def _clean_params(params: Params | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for k, v in (params or {}).items():
        if v is None:
            continue
        out[k] = ("true" if v else "false") if isinstance(v, bool) else str(v)
    return dict(sorted(out.items()))


def cache_key(url: str, params: Params | None) -> str:
    p = _clean_params(params)
    raw = url + "?" + "&".join(f"{k}={v}" for k, v in p.items())
    return hashlib.sha256(raw.encode()).hexdigest()


@dataclass
class Http:
    cache_dir: Path
    user_agent: str
    fetcher: Fetcher | None = None
    max_attempts: int = 5
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
    clock: Callable[[], float] = time.time
    stale_hits: list[str] = field(default_factory=list)
    network_requests: int = 0

    def __post_init__(self) -> None:
        self._lock = asyncio.Lock()
        self._session: aiohttp.ClientSession | None = None

    async def __aenter__(self) -> "Http":
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None

    async def _default_fetch(self, url: str, params: dict[str, str]) -> RawResponse:
        if self._session is None:
            self._session = aiohttp.ClientSession(
                headers={"User-Agent": self.user_agent, "Accept": "application/json"},
                timeout=aiohttp.ClientTimeout(total=180),
            )
        async with self._session.get(url, params=params) as r:
            return RawResponse(r.status, dict(r.headers), await r.text())

    def _path(self, key: str) -> Path:
        return self.cache_dir / key[:2] / f"{key}.json"

    def _read_cache(self, key: str) -> dict[str, Any] | None:
        p = self._path(key)
        if not p.exists():
            return None
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None

    def _write_cache(self, key: str, entry: dict[str, Any]) -> None:
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(entry, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)

    async def get_json(
        self,
        url: str,
        params: Params | None = None,
        *,
        ttl: float | None = None,
        immutable: bool = False,
        allow_stale: bool = True,
    ) -> Any:
        key = cache_key(url, params)
        cached = self._read_cache(key)
        now = self.clock()
        if cached is not None:
            if cached.get("immutable"):
                return cached["data"]
            # A copy cached while the data could still change is refetched once
            # when the caller now says it is final, then frozen.
            if not immutable and ttl is not None and now - cached["fetched_at"] < ttl:
                return cached["data"]
        try:
            data = await self._fetch_json(url, _clean_params(params))
        except (HttpError, aiohttp.ClientError, asyncio.TimeoutError) as e:
            if cached is not None and allow_stale:
                log.warning("Using stale cache for %s (%s)", url, e)
                self.stale_hits.append(url)
                return cached["data"]
            raise
        self._write_cache(
            key,
            {"url": url, "params": _clean_params(params), "fetched_at": now, "immutable": immutable, "data": data},
        )
        return data

    async def _fetch_json(self, url: str, params: dict[str, str]) -> Any:
        fetch = self.fetcher or self._default_fetch
        async with self._lock:
            for attempt in range(1, self.max_attempts + 1):
                self.network_requests += 1
                r = await fetch(url, params)
                if r.status == 200:
                    return json.loads(r.text)
                if r.status == 504:
                    raise QueryTimeout(r.status, url, r.text)
                if r.status in (429, 503) and attempt < self.max_attempts:
                    wait = _retry_after(r.headers, default=2.0 * attempt)
                    log.info("HTTP %s from %s; retrying in %.0fs", r.status, url, wait)
                    await self.sleep(wait)
                    continue
                raise HttpError(r.status, url, r.text)
        raise AssertionError("unreachable")


def _retry_after(headers: Mapping[str, str], default: float) -> float:
    for k, v in headers.items():
        if k.lower() == "retry-after":
            try:
                return max(0.0, min(float(v), 600.0))
            except ValueError:
                return default
    return default
