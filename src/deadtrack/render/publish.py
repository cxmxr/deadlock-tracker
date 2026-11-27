"""Read and edit the dashboard message through the bot-created webhook.

Plain HTTP so the autonomous run needs no bot connection. The webhook was
created by the bot, so Discord treats it as the app's own: interactive
buttons on it are allowed and their clicks go to the bot (tested in
milestone 0).
"""
from __future__ import annotations

import json
import logging
from typing import Any

import aiohttp

from .dashboard import IMAGE_NAME, build_components, build_embed, live_lease_valid

log = logging.getLogger(__name__)


class WebhookError(Exception):
    pass


def _redact(url: str) -> str:
    return url.rsplit("/", 1)[0] + "/<token>" if "/webhooks/" in url else url


async def get_message(session: aiohttp.ClientSession, webhook_url: str, message_id: int) -> dict[str, Any]:
    async with session.get(f"{webhook_url}/messages/{message_id}") as r:
        if r.status != 200:
            raise WebhookError(f"GET message {message_id} via {_redact(webhook_url)}: HTTP {r.status}")
        return await r.json()


async def edit_message(session: aiohttp.ClientSession, webhook_url: str, message_id: int, *,
                       embed: dict[str, Any], components: list[dict[str, Any]], png: bytes | None) -> dict[str, Any]:
    payload: dict[str, Any] = {"content": "", "embeds": [embed], "components": components,
                               "allowed_mentions": {"parse": []}}
    url = f"{webhook_url}/messages/{message_id}?with_components=true"
    if png is None:
        async with session.patch(url, json=payload) as r:
            if r.status != 200:
                raise WebhookError(f"edit: HTTP {r.status} {(await r.text())[:300]}")
            return await r.json()
    payload["attachments"] = [{"id": 0, "filename": IMAGE_NAME}]  # replaces the old picture
    form = aiohttp.FormData()
    form.add_field("payload_json", json.dumps(payload), content_type="application/json")
    form.add_field("files[0]", png, filename=IMAGE_NAME, content_type="image/png")
    async with session.patch(url, data=form) as r:
        if r.status != 200:
            raise WebhookError(f"edit with image: HTTP {r.status} {(await r.text())[:300]}")
        return await r.json()


async def publish_dashboard(webhook_url: str, message_id: int, meta: dict, changes: dict | None, *, mode: str,
                            until: int | None, pages_url: str, png: bytes | None,
                            respect_live_lease: bool, user_agent: str) -> str:
    """Edit the dashboard. Returns "edited" or "skipped: live lease"."""
    async with aiohttp.ClientSession(headers={"User-Agent": user_agent},
                                     timeout=aiohttp.ClientTimeout(total=60)) as s:
        if respect_live_lease:
            current = await get_message(s, webhook_url, message_id)
            if live_lease_valid(current):
                return "skipped: live lease"
        await edit_message(s, webhook_url, message_id, embed=build_embed(meta, changes, mode, until),
                           components=build_components(mode, pages_url), png=png)
        return "edited"
