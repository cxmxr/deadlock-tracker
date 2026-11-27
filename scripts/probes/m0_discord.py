"""Milestone 0 Discord probes. Never prints the token.

Usage:
  python scripts/probes/m0_discord.py access
      Read-only: log in, confirm the app ID, find the server and channel,
      and report the bot's permissions there.
  python scripts/probes/m0_discord.py webhook [--wait SECONDS]
      In the test channel: create (or reuse) the bot's webhook, post one
      probe message through it with an interactive button and a link button,
      report the webhook type/application_id, then wait for clicks and
      answer each one privately.
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
import unicodedata
from pathlib import Path

import discord

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")
logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")

ROOT = Path(__file__).resolve().parents[2]
EXPECTED_APP_ID = 1575641644974342237
GUILD_NAME = os.environ.get("DEADTRACK_GUILD", "")  # optional; with one server the bot just uses it
CHANNEL_NAME = "deadlock-test"
WEBHOOK_NAME = "Deadlock Tracker"
PROBE_CUSTOM_ID = "deadtrack:probe:click"


def load_token() -> str:
    env = ROOT / ".env"
    for line in env.read_text(encoding="utf-8").splitlines():
        if line.startswith("DISCORD_TOKEN="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    sys.exit("DISCORD_TOKEN not found in .env")


class ProbeView(discord.ui.View):
    def __init__(self) -> None:
        super().__init__(timeout=None)
        self.add_item(
            discord.ui.Button(
                label="Browser ↗",
                style=discord.ButtonStyle.link,
                url="https://deadlock-api.com/",
            )
        )

    @discord.ui.button(label="Test click", style=discord.ButtonStyle.primary, custom_id=PROBE_CUSTOM_ID)
    async def click(self, interaction: discord.Interaction, _button: discord.ui.Button) -> None:
        print(f"CLICK received from user id {interaction.user.id}")
        await interaction.response.send_message(
            "Click reached the bot. Only you can see this reply.", ephemeral=True
        )


ACTIVITY_CUSTOM_ID = "deadtrack:probe:activity"
PAGES_URL = "https://cxmxr.github.io/deadlock-tracker/"


class ActivityView(discord.ui.View):
    def __init__(self) -> None:
        super().__init__(timeout=None)
        self.add_item(discord.ui.Button(label="Browser ↗", style=discord.ButtonStyle.link, url=PAGES_URL))

    @discord.ui.button(label="Open dashboard", style=discord.ButtonStyle.primary, custom_id=ACTIVITY_CUSTOM_ID)
    async def open(self, interaction: discord.Interaction, _button: discord.ui.Button) -> None:
        print(f"ACTIVITY click from user id {interaction.user.id}")
        try:
            await interaction.response.launch_activity()
            print("ACTIVITY launch response accepted")
        except discord.HTTPException as e:
            print(f"ACTIVITY launch FAILED: {e.status} {e.code} {e.text}")
            if not interaction.response.is_done():
                await interaction.response.send_message(f"Launch failed: {e.text}", ephemeral=True)


def _norm(s: str) -> str:
    # Server names may use stylised Unicode letters or curly apostrophes.
    s = unicodedata.normalize("NFKC", s).replace("’", "'")
    return "".join(ch for ch in s.casefold() if ch.isalnum() or ch in " '")


def find_target(client: discord.Client) -> tuple[discord.Guild | None, discord.TextChannel | None]:
    matches = [g for g in client.guilds if _norm(g.name).strip() == _norm(GUILD_NAME).strip()]
    guild = matches[0] if matches else (client.guilds[0] if len(client.guilds) == 1 else None)
    channel = discord.utils.get(guild.text_channels, name=CHANNEL_NAME) if guild else None
    return guild, channel


async def run(mode: str, wait_s: int, message_id: int | None = None) -> None:
    intents = discord.Intents.none()
    intents.guilds = True
    client = discord.Client(intents=intents)
    done = asyncio.Event()

    @client.event
    async def on_ready() -> None:
        try:
            app = await client.application_info()
            print(f"Logged in. App ID {app.id} matches expected: {app.id == EXPECTED_APP_ID}")
            print(f"Servers the bot is in: {[g.name for g in client.guilds]}")
            guild, channel = find_target(client)
            if not guild:
                print(f"NOT in server {GUILD_NAME!r} yet.")
                return
            if not channel:
                print(f"Server found, but no text channel named {CHANNEL_NAME!r} is visible to the bot.")
                return
            perms = channel.permissions_for(guild.me)
            wanted = ["view_channel", "send_messages", "embed_links", "attach_files", "manage_webhooks", "read_message_history"]
            print(f"Channel #{channel.name} found. Permissions: " + ", ".join(f"{p}={getattr(perms, p)}" for p in wanted))
            if mode == "access":
                return

            hooks = [h for h in await channel.webhooks() if h.user and h.user.id == client.user.id]
            if mode == "activity":
                cmds = await client.http.request(
                    discord.http.Route("GET", "/applications/{app_id}/commands", app_id=app.id)
                )
                print("Global commands:", [(c.get("name"), c.get("type"), c.get("handler")) for c in cmds])
                if not hooks:
                    print("No bot webhook in the channel; run the webhook mode first.")
                    return
                hook = hooks[0]
                view = ActivityView()
                client.add_view(view)
                await hook.edit_message(
                    message_id,
                    content="Milestone 0 probe: click **Open dashboard** to launch the Activity.",
                    view=view,
                )
                print(f"Edited probe message {message_id} with the Activity button. Waiting {wait_s}s...")
                await asyncio.sleep(wait_s)
                return
            hook = hooks[0] if hooks else await channel.create_webhook(name=WEBHOOK_NAME, reason="Deadlock tracker milestone 0 probe")
            raw = await client.http.request(discord.http.Route("GET", "/webhooks/{webhook_id}", webhook_id=hook.id))
            print(
                f"Webhook: id={hook.id} type={hook.type.name} raw_type={raw.get('type')} "
                f"application_id={raw.get('application_id')} created_now={not hooks}"
            )

            view = ProbeView()
            client.add_view(view)
            try:
                msg = await hook.send(
                    "Milestone 0 probe: webhook message with buttons. Click **Test click**.",
                    view=view,
                    wait=True,
                )
                print(f"Posted probe message {msg.id}; components accepted: {bool(msg.components)}")
            except (discord.HTTPException, ValueError) as e:
                print(f"Sending with an interactive button FAILED: {type(e).__name__}: {e}")
                return
            print(f"Waiting {wait_s}s for clicks...")
            await asyncio.sleep(wait_s)
        finally:
            done.set()

    async with client:
        task = asyncio.create_task(client.start(load_token()))
        await done.wait()
        await client.close()
        task.cancel()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["access", "webhook", "activity"])
    ap.add_argument("--wait", type=int, default=300)
    ap.add_argument("--message", type=int, help="probe message to edit (activity mode)")
    a = ap.parse_args()
    if a.mode == "activity" and not a.message:
        ap.error("activity mode needs --message")
    asyncio.run(run(a.mode, a.wait, a.message))


if __name__ == "__main__":
    main()
