"""The live bot.

- Owns the one dashboard message (through the bot-created webhook) while it
  runs, and renews a 2-hour lease in it every hour. On a clean exit it
  releases the lease, so the autonomous run takes over.
- Refreshes when Steam finishes installing a new Deadlock build (retrying
  as notes and data appear), once a day, at startup, and when someone opens
  data older than 12 hours.
- Answers the dashboard buttons and slash commands with private views.
- DMs people who /watch a hero or item when a patch touches it.
"""
from __future__ import annotations

import asyncio
import logging
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiohttp
import discord
from discord import app_commands

from ..config import ROOT, Settings, read_env
from ..ingest import RefreshReport, refresh
from ..render import dashboard as dash
from ..render import text
from ..render.image import render_dashboard
from ..render.publish import publish_dashboard
from ..site import build_site
from ..store import Store
from . import steam as steamwatch
from .state import BotState, load_state, save_state
from .views import ChangesView, HeroesView, ItemsView, embed
from .watchlist import ANY_PATCH, Watchlist

log = logging.getLogger(__name__)
WEBHOOK_NAME = "Deadlock Tracker"


class LiveBot(discord.Client):
    def __init__(self, s: Settings, channel_hint: str | None = None) -> None:
        intents = discord.Intents.none()
        intents.guilds = True
        super().__init__(intents=intents)
        self.s = s
        self.env = read_env()
        self.channel_hint = channel_hint
        self.store = Store(s.data_dir)
        self.state: BotState = load_state(s.local_dir)
        self.watch = Watchlist(s.local_dir / "watch.db")
        self.tree = app_commands.CommandTree(self)
        self.refresh_lock = asyncio.Lock()
        self.meta: dict[str, Any] = {}
        self.changes: dict[str, dict | None] = {}
        self.catalog: dict[str, Any] = {}
        self.watcher: steamwatch.SteamWatcher | None = None
        self._tasks: list[asyncio.Task] = []
        self._ready_once = False
        self.reload_data()
        _register_commands(self)

    # -- data ----------------------------------------------------------------
    def reload_data(self) -> None:
        self.meta = self.store.load_meta() or {}
        self.catalog = self.store.latest_catalog() or {}
        self.changes = {}
        for role in ("current", "baseline"):
            pid = (self.meta.get("patches", {}).get(role) or {}).get("id")
            self.changes[role] = self.store.load_changes(pid) if pid else None

    def data_age_s(self) -> float:
        gen = self.meta.get("generated_at")
        return (datetime.now(timezone.utc) - datetime.fromisoformat(gen)).total_seconds() if gen else 1e9

    # -- startup -------------------------------------------------------------
    async def on_ready(self) -> None:
        if self._ready_once:
            return
        self._ready_once = True
        log.info("Connected as %s", self.user)
        channel = await self._resolve_channel()
        if channel is None:
            log.error("No dashboard channel. Start with --channel <name or id>, or use /admin setup.")
        else:
            await self._ensure_dashboard(channel)
        guild = channel.guild if channel else None
        if guild:
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
            log.info("Slash commands synced to %s", guild.name)
        self._start_steam_watcher()
        self._tasks += [asyncio.create_task(self._lease_loop()), asyncio.create_task(self._daily_loop()),
                        asyncio.create_task(self.run_refresh("startup catch-up"))]

    async def _resolve_channel(self) -> discord.TextChannel | None:
        if self.state.channel_id:
            ch = self.get_channel(self.state.channel_id)
            if isinstance(ch, discord.TextChannel):
                return ch
        hint = self.channel_hint
        if not hint:
            return None
        for g in self.guilds:
            for ch in g.text_channels:
                if str(ch.id) == hint or ch.name == hint.lstrip("#"):
                    return ch
        return None

    async def _ensure_dashboard(self, channel: discord.TextChannel) -> None:
        """Reuse the bot's webhook and its last message in the channel, or create them."""
        st = self.state
        if st.channel_id != channel.id:
            st.channel_id, st.guild_id, st.message_id = channel.id, channel.guild.id, None
        hooks = [h for h in await channel.webhooks() if h.user and h.user.id == self.user.id]
        hook = hooks[0] if hooks else await channel.create_webhook(name=WEBHOOK_NAME, reason="Deadlock tracker dashboard")
        st.webhook_id, st.webhook_token = hook.id, hook.token
        if not st.message_id:
            async for m in channel.history(limit=50):
                if m.webhook_id == hook.id:
                    st.message_id = m.id
                    break
        if not st.message_id:
            m = await hook.send("Setting up the Deadlock dashboard…", wait=True)
            st.message_id = m.id
        save_state(self.s.local_dir, st)
        log.info("Dashboard: channel %s, message %s", channel.id, st.message_id)

    def _start_steam_watcher(self) -> None:
        info = steamwatch.find_install()
        if not info:
            log.warning("Deadlock install not found; Steam-triggered refreshes are off (daily check still runs)")
            return
        current = steamwatch.read_state(info)
        if self.state.steam_build is None:
            self.state.steam_build = current.buildid  # first run: this build is already known
            save_state(self.s.local_dir, self.state)
        loop = asyncio.get_running_loop()

        def on_update(bs: steamwatch.BuildState) -> None:
            loop.call_soon_threadsafe(lambda: asyncio.ensure_future(self._steam_update_flow(bs)))

        self.watcher = steamwatch.SteamWatcher(info, self.state.steam_build, on_update)
        self.watcher.start()
        self.watcher.check()  # catch an update installed while the bot was off
        log.info("Watching %s (build %s, client %s)", info.manifest, current.buildid, current.client_version)

    # -- refresh pipeline ------------------------------------------------------
    async def _steam_update_flow(self, bs: steamwatch.BuildState) -> None:
        self.state.steam_build = bs.buildid
        save_state(self.s.local_dir, self.state)
        # Notes and stats can lag the download: retry on a schedule until a new
        # post appears (or give up and leave it to the daily check).
        start = time.monotonic()
        for delay in self.s.steam_retry_s:
            wait = delay - (time.monotonic() - start)
            if wait > 0:
                await asyncio.sleep(wait)
            rep = await self.run_refresh(f"Steam installed build {bs.buildid} (client {bs.client_version})")
            if rep is not None and rep.found_new:
                log.info("Steam update picked up: %s", rep.update)
                return
        log.info("No new notes after the Steam update; the daily check will keep looking")

    async def run_refresh(self, reason: str) -> RefreshReport | None:
        if self.state.paused:
            log.info("Paused; skipping refresh (%s)", reason)
            return None
        async with self.refresh_lock:
            log.info("Refresh: %s", reason)
            self.state.last_refresh_at = time.time()
            try:
                rep = await asyncio.to_thread(lambda: asyncio.run(refresh(self.s)))
                await asyncio.to_thread(build_site, self.s, ROOT / "site")
            except Exception:  # noqa: BLE001
                log.exception("Refresh failed")
                save_state(self.s.local_dir, self.state)
                return None
            for e in rep.source_errors:
                log.warning("refresh: %s", e)
            log.info("Refresh done: new patches %s, hotfixes %s, revised %s, rolled over %s, latest build %s",
                     rep.update.new_patches, rep.update.new_hotfixes, rep.update.revised, rep.update.rolled_over,
                     rep.latest_build)
            self.state.last_success_at = time.time()
            save_state(self.s.local_dir, self.state)
            self.reload_data()
            await self.update_dashboard(with_image=True)
            if rep.found_new:
                await self._notify_watchers(rep)
                await self._dispatch_pages_rebuild()
            return rep

    # -- dashboard ---------------------------------------------------------------
    async def update_dashboard(self, *, with_image: bool, mode: str = "live") -> None:
        st = self.state
        if not (st.webhook_url and st.message_id and self.meta.get("heroes")):
            return
        png = None
        if with_image:
            png = await asyncio.to_thread(render_dashboard, self.meta, self.catalog, self.s.icon_cache_dir)
        until = int(time.time() + self.s.lease_s) if mode == "live" else None
        try:
            await publish_dashboard(st.webhook_url, st.message_id, self.meta, self.changes.get("current"), mode=mode,
                                    until=until, pages_url=self.s.pages_url, png=png, respect_live_lease=False,
                                    user_agent=self.s.user_agent)
        except Exception:  # noqa: BLE001
            log.exception("Dashboard edit failed")

    async def _lease_loop(self) -> None:
        while True:
            await asyncio.sleep(self.s.lease_renew_s)
            await self.update_dashboard(with_image=False)

    async def _daily_loop(self) -> None:
        while True:
            await asyncio.sleep(1800)
            last = self.state.last_refresh_at or 0
            if time.time() - last >= self.s.daily_check_s:
                await self.run_refresh("daily check")

    async def release(self) -> None:
        """Clean exit: hand the dashboard to the autonomous run."""
        await self.update_dashboard(with_image=False, mode="offline")

    async def close(self) -> None:
        for t in self._tasks:
            t.cancel()
        if self.watcher:
            self.watcher.stop()
        try:
            await asyncio.wait_for(self.release(), timeout=15)
        except Exception:  # noqa: BLE001
            log.warning("Could not release the dashboard lease")
        self.watch.close()
        await super().close()

    # -- outside services ------------------------------------------------------------
    async def _dispatch_pages_rebuild(self) -> None:
        token = self.env.get("GITHUB_TOKEN")
        if not token:
            return
        url = f"https://api.github.com/repos/{self.s.github_repo}/actions/workflows/{self.s.workflow_file}/dispatches"
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                   "User-Agent": self.s.user_agent}
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as s:
                async with s.post(url, json={"ref": "main"}, headers=headers) as r:
                    if r.status != 204:
                        log.warning("Pages rebuild request: HTTP %s", r.status)
                    else:
                        log.info("Asked GitHub to rebuild the web page")
        except aiohttp.ClientError as e:
            log.warning("Pages rebuild request failed: %s", e)

    async def _notify_watchers(self, rep: RefreshReport) -> None:
        cur = self.changes.get("current")
        if not cur:
            return
        verdicts = cur.get("verdicts", {})
        recips = self.watch.recipients(set(verdicts))
        ch = f"<#{self.state.channel_id}>" if self.state.channel_id else "the dashboard"
        for uid, subjects in recips.items():
            lines = [f"**{cur['title']}** is out. Details in {ch}."]
            for subj in sorted(s for s in subjects if s != ANY_PATCH):
                v = verdicts.get(subj)
                if v:
                    lines.append(f"{text.VERDICT.get(v['verdict'], '')} **{subj}**: {v['verdict']}")
            try:
                user = await self.fetch_user(uid)
                await user.send("\n".join(lines)[:1900])
            except discord.HTTPException as e:
                log.info("DM to %s failed: %s", uid, e)

    # -- dashboard buttons --------------------------------------------------------------
    async def on_interaction(self, interaction: discord.Interaction) -> None:
        if interaction.type != discord.InteractionType.component:
            return
        cid = (interaction.data or {}).get("custom_id", "")
        if not cid.startswith("dt:"):
            return
        if not self.meta.get("heroes"):
            await interaction.response.send_message("No data yet; the first refresh is still running.", ephemeral=True)
            return
        if self.data_age_s() > self.s.stale_on_click_s and not self.refresh_lock.locked():
            asyncio.create_task(self.run_refresh("someone opened stale data"))
        uid = interaction.user.id
        if cid == dash.BTN_HEROES:
            v = HeroesView(self, uid)
            await interaction.response.send_message(embed=v.current_embed(), view=v, ephemeral=True)
        elif cid == dash.BTN_ITEMS:
            v = ItemsView(self, uid)
            await interaction.response.send_message(embed=v.current_embed(), view=v, ephemeral=True)
        elif cid == dash.BTN_CHANGES:
            v = ChangesView(self, uid)
            await interaction.response.send_message(embed=v.current_embed(), view=v, ephemeral=True)
        elif cid == dash.BTN_ACTIVITY:
            try:
                await interaction.response.launch_activity()
            except discord.HTTPException as e:
                log.warning("Activity launch failed: %s", e)
                if not interaction.response.is_done():
                    await interaction.response.send_message(
                        f"Couldn't open it inside Discord. Use the browser version: {self.s.pages_url}", ephemeral=True)


# -- slash commands -------------------------------------------------------------------
def _register_commands(bot: LiveBot) -> None:
    tree = bot.tree

    async def names(kind: str, current: str) -> list[app_commands.Choice[str]]:
        pool = (bot.meta.get("heroes" if kind == "hero" else "items") or {}).values()
        cur = current.lower()
        hits = sorted((x["name"] for x in pool if cur in x["name"].lower()), key=lambda n: (not n.lower().startswith(cur), n))
        return [app_commands.Choice(name=n, value=n) for n in hits[:25]]

    @tree.command(name="hero", description="A hero's tier, win/pick/ban rates, trend and patch changes")
    @app_commands.describe(name="Hero name")
    async def hero(interaction: discord.Interaction, name: str) -> None:
        d = text.hero_detail(bot.meta, bot.changes, name) if bot.meta else None
        await _reply(interaction, d, f"No hero called {name!r}.")

    @hero.autocomplete("name")
    async def _hero_ac(interaction: discord.Interaction, current: str):
        return await names("hero", current)

    @tree.command(name="item", description="An item's tier, win rate vs same-cost items, and patch changes")
    @app_commands.describe(name="Item name")
    async def item(interaction: discord.Interaction, name: str) -> None:
        d = text.item_detail(bot.meta, bot.changes, name) if bot.meta else None
        await _reply(interaction, d, f"No item called {name!r}.")

    @item.autocomplete("name")
    async def _item_ac(interaction: discord.Interaction, current: str):
        return await names("item", current)

    @tree.command(name="patch", description="What the latest (or previous) patch changed")
    @app_commands.choices(which=[app_commands.Choice(name="This patch", value="current"),
                                 app_commands.Choice(name="Previous patch", value="baseline")])
    async def patch(interaction: discord.Interaction, which: app_commands.Choice[str] | None = None) -> None:
        v = ChangesView(bot, interaction.user.id, which.value if which else "current")
        await interaction.response.send_message(embed=v.current_embed(), view=v, ephemeral=True)

    @tree.command(name="status", description="How fresh the data is and what the bot is doing")
    async def status(interaction: discord.Interaction) -> None:
        st = bot.state
        age = bot.data_age_s()
        lines = [f"Stats updated {age / 3600:.1f} h ago" if age < 1e8 else "No data yet",
                 f"Last refresh attempt: <t:{int(st.last_refresh_at)}:R>" if st.last_refresh_at else "No refresh yet",
                 f"Steam watcher: {'on' if bot.watcher else 'off'} · build {st.steam_build or '?'}",
                 f"Paused: {'yes' if st.paused else 'no'}",
                 f"Tracking: {bot.meta.get('patches', {}).get('current', {}).get('title', '?')} vs "
                 f"{(bot.meta.get('patches', {}).get('baseline') or {}).get('title', '?')}",
                 f"Web page: {bot.s.pages_url}"]
        await interaction.response.send_message("\n".join(lines), ephemeral=True)

    @tree.command(name="help", description="How the tracker works")
    async def help_(interaction: discord.Interaction) -> None:
        await interaction.response.send_message(embed=discord.Embed(title="Deadlock tracker", description=text.HELP,
                                                                    color=text.COLOR), ephemeral=True)

    watch = app_commands.Group(name="watch", description="Get a DM when a patch touches what you follow")

    @watch.command(name="add", description="Follow a hero or item (or 'Any patch')")
    async def watch_add(interaction: discord.Interaction, name: str) -> None:
        subj = ANY_PATCH if name.lower() in ("any", "any patch", "*") else _canonical(bot, name)
        if not subj:
            await interaction.response.send_message(f"No hero or item called {name!r}.", ephemeral=True)
            return
        bot.watch.add(interaction.user.id, subj)
        label = "every patch" if subj == ANY_PATCH else subj
        await interaction.response.send_message(f"Following {label}. You'll get a DM when it changes "
                                                "(while the live bot is running).", ephemeral=True)

    @watch.command(name="remove", description="Stop following")
    async def watch_remove(interaction: discord.Interaction, name: str) -> None:
        subj = ANY_PATCH if name.lower() in ("any", "any patch", "*") else (_canonical(bot, name) or name)
        ok = bot.watch.remove(interaction.user.id, subj)
        await interaction.response.send_message("Removed." if ok else "You weren't following that.", ephemeral=True)

    @watch.command(name="list", description="What you follow")
    async def watch_list(interaction: discord.Interaction) -> None:
        subs = ["every patch" if s == ANY_PATCH else s for s in bot.watch.of(interaction.user.id)]
        await interaction.response.send_message(("Following: " + ", ".join(subs)) if subs else "Not following anything.",
                                                ephemeral=True)

    @watch_add.autocomplete("name")
    @watch_remove.autocomplete("name")
    async def _watch_ac(interaction: discord.Interaction, current: str):
        out = [app_commands.Choice(name="Any patch", value="any")] if "any".startswith(current.lower()) else []
        return (out + await names("hero", current) + await names("item", current))[:25]

    tree.add_command(watch)

    admin = app_commands.Group(name="admin", description="Tracker settings (Manage Server only)",
                               default_permissions=discord.Permissions(manage_guild=True))

    @admin.command(name="refresh", description="Fetch new notes and stats now")
    async def admin_refresh(interaction: discord.Interaction) -> None:
        await interaction.response.send_message("Refreshing… the dashboard updates when done.", ephemeral=True)
        asyncio.create_task(bot.run_refresh(f"/admin refresh by {interaction.user.id}"))

    @admin.command(name="pause", description="Pause or resume automatic refreshes")
    async def admin_pause(interaction: discord.Interaction, paused: bool) -> None:
        bot.state.paused = paused
        save_state(bot.s.local_dir, bot.state)
        await interaction.response.send_message(f"Automatic refreshes {'paused' if paused else 'resumed'}.", ephemeral=True)

    @admin.command(name="setup", description="Move the dashboard to a channel")
    async def admin_setup(interaction: discord.Interaction, channel: discord.TextChannel) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        if bot.state.channel_id != channel.id:
            bot.state.message_id = None
        await bot._ensure_dashboard(channel)
        await bot.update_dashboard(with_image=True)
        await interaction.followup.send(f"Dashboard is now in {channel.mention}. Remember to update the "
                                        "GitHub secret if the webhook changed (data/local/webhook_url.txt).",
                                        ephemeral=True)

    tree.add_command(admin)


async def _reply(interaction: discord.Interaction, d: dict | None, missing: str) -> None:
    if d:
        await interaction.response.send_message(embed=embed(d), ephemeral=True)
    else:
        await interaction.response.send_message(missing, ephemeral=True)


def _canonical(bot: LiveBot, name: str) -> str | None:
    for kind in ("hero", "item"):
        x = text.find(bot.meta, kind, name) if bot.meta else None
        if x:
            return x["name"]
    return None


def run(s: Settings, channel_hint: str | None) -> int:
    from logging.handlers import RotatingFileHandler

    from .lock import AlreadyRunning, InstanceLock

    logs = ROOT / "logs"
    logs.mkdir(exist_ok=True)
    handler = RotatingFileHandler(logs / "live.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    handlers: list[logging.Handler] = [handler]
    if sys.stderr is not None:  # no console under pythonw.exe
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        handlers=handlers, force=True)
    logging.getLogger("discord").setLevel(logging.WARNING)
    token = read_env().get("DISCORD_TOKEN")
    if not token:
        log.error("DISCORD_TOKEN missing from .env")
        return 2
    try:
        with InstanceLock(s.local_dir / "live.lock"):
            bot = LiveBot(s, channel_hint)
            bot.run(token, log_handler=None)
    except AlreadyRunning as e:
        log.error("%s", e)
        return 3
    return 0
