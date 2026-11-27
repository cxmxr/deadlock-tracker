"""Private views opened from the dashboard buttons (only the clicker sees them).

Each view keeps its own choices (bracket, patch, sort, cost ...) and re-renders
its embed in place when a menu changes. Views expire after 15 minutes; the
dashboard buttons themselves never expire.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

import discord

from ..render import text

if TYPE_CHECKING:
    from .bot import LiveBot

VIEW_TIMEOUT = 15 * 60


def embed(d: dict[str, Any]) -> discord.Embed:
    return discord.Embed.from_dict(d)


def view_options(meta: dict, bracket: str, window: str) -> list[discord.SelectOption]:
    out = []
    for b in meta["brackets"]:
        for w, wl in (("current", "this patch"), ("baseline", "previous patch")):
            if meta["patches"].get(w):
                out.append(discord.SelectOption(label=f"{b['label']} · {wl}", value=f"{b['name']}|{w}",
                                                default=(b["name"] == bracket and w == window)))
    return out


def _chunks(names: list[tuple[str, str]], size: int = 25) -> list[list[tuple[str, str]]]:
    return [names[i:i + size] for i in range(0, len(names), size)]


class _Base(discord.ui.View):
    def __init__(self, bot: "LiveBot", owner_id: int) -> None:
        super().__init__(timeout=VIEW_TIMEOUT)
        self.bot = bot
        self.owner_id = owner_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.owner_id


class HeroesView(_Base):
    def __init__(self, bot: "LiveBot", owner_id: int, bracket: str = "ranked", window: str = "current",
                 sort: str = "tier") -> None:
        super().__init__(bot, owner_id)
        self.bracket, self.window, self.sort = bracket, window, sort
        meta = bot.meta
        vs = discord.ui.Select(placeholder="Bracket and patch", options=view_options(meta, bracket, window), row=0)
        vs.callback = self._on_view
        so = discord.ui.Select(placeholder="Sort", row=1, options=[
            discord.SelectOption(label=f"Sort: {l}", value=k, default=(k == sort)) for k, l in text.HERO_SORTS.items()])
        so.callback = self._on_sort
        self.add_item(vs)
        self.add_item(so)
        names = sorted(((h["name"], h["id"]) for h in meta["heroes"].values()), key=lambda x: x[0])
        for i, chunk in enumerate(_chunks([(n, str(i_)) for n, i_ in names])[:3]):
            sel = discord.ui.Select(placeholder=f"Hero details: {chunk[0][0]} – {chunk[-1][0]}", row=2 + i,
                                    options=[discord.SelectOption(label=n, value=v) for n, v in chunk])
            sel.callback = self._make_detail(sel)
            self.add_item(sel)

    def current_embed(self) -> discord.Embed:
        return embed(text.hero_list(self.bot.meta, self.bracket, self.window, self.sort))

    async def _rerender(self, interaction: discord.Interaction) -> None:
        v = HeroesView(self.bot, self.owner_id, self.bracket, self.window, self.sort)
        await interaction.response.edit_message(embed=v.current_embed(), view=v)

    async def _on_view(self, interaction: discord.Interaction) -> None:
        self.bracket, self.window = interaction.data["values"][0].split("|")
        await self._rerender(interaction)

    async def _on_sort(self, interaction: discord.Interaction) -> None:
        self.sort = interaction.data["values"][0]
        await self._rerender(interaction)

    def _make_detail(self, sel: discord.ui.Select):
        async def cb(interaction: discord.Interaction) -> None:
            d = text.hero_detail(self.bot.meta, self.bot.changes, sel.values[0], self.bracket)
            await interaction.response.edit_message(embed=embed(d) if d else self.current_embed(), view=self)
        return cb


class ItemsView(_Base):
    def __init__(self, bot: "LiveBot", owner_id: int, bracket: str = "ranked", window: str = "current",
                 cost: int = 6400, slot: str | None = None, sort: str = "tier") -> None:
        super().__init__(bot, owner_id)
        self.bracket, self.window, self.cost, self.slot, self.sort = bracket, window, cost, slot, sort
        meta = bot.meta
        costs = sorted({i["cost"] for i in meta["items"].values()})
        selects = [
            ("view", discord.ui.Select(placeholder="Bracket and patch", options=view_options(meta, bracket, window))),
            ("cost", discord.ui.Select(placeholder="Cost", options=[
                discord.SelectOption(label=f"{c:,} souls", value=str(c), default=(c == cost)) for c in costs])),
            ("slot", discord.ui.Select(placeholder="Slot", options=[
                discord.SelectOption(label=l, value=v, default=(v == (slot or "all")))
                for v, l in (("all", "All slots"), ("weapon", "Weapon"), ("vitality", "Vitality"), ("spirit", "Spirit"))])),
            ("sort", discord.ui.Select(placeholder="Sort", options=[
                discord.SelectOption(label=f"Sort: {l}", value=k, default=(k == sort)) for k, l in text.ITEM_SORTS.items()])),
        ]
        for row, (kind, sel) in enumerate(selects):
            sel.row = row
            sel.callback = self._make_change(kind)
            self.add_item(sel)
        rows = text.item_rows(meta, bracket, window, cost, slot)
        rows.sort(key=lambda x: x[0]["name"])
        if rows:
            pick = discord.ui.Select(placeholder="Item details", row=4, options=[
                discord.SelectOption(label=it["name"], value=str(it["id"])) for it, _, _ in rows[:25]])
            pick.callback = self._make_detail(pick)
            self.add_item(pick)

    def current_embed(self) -> discord.Embed:
        return embed(text.item_list(self.bot.meta, self.bracket, self.window, self.cost, self.slot, self.sort))

    def _make_change(self, kind: str):
        async def cb(interaction: discord.Interaction) -> None:
            val = interaction.data["values"][0]
            if kind == "view":
                self.bracket, self.window = val.split("|")
            elif kind == "cost":
                self.cost = int(val)
            elif kind == "slot":
                self.slot = None if val == "all" else val
            else:
                self.sort = val
            v = ItemsView(self.bot, self.owner_id, self.bracket, self.window, self.cost, self.slot, self.sort)
            await interaction.response.edit_message(embed=v.current_embed(), view=v)
        return cb

    def _make_detail(self, sel: discord.ui.Select):
        async def cb(interaction: discord.Interaction) -> None:
            d = text.item_detail(self.bot.meta, self.bot.changes, sel.values[0])
            await interaction.response.edit_message(embed=embed(d) if d else self.current_embed(), view=self)
        return cb


class ChangesView(_Base):
    def __init__(self, bot: "LiveBot", owner_id: int, role: str = "current") -> None:
        super().__init__(bot, owner_id)
        self.role = role
        rep = bot.changes.get(role)
        roles = [r for r in ("current", "baseline") if bot.changes.get(r)]
        if len(roles) > 1:
            ps = discord.ui.Select(placeholder="Patch", row=0, options=[
                discord.SelectOption(label=bot.changes[r]["title"], value=r, default=(r == role)) for r in roles])
            ps.callback = self._on_patch
            self.add_item(ps)
        if rep:
            verdicts = rep.get("verdicts", {})
            for row, kind in ((1, "hero"), (2, "item")):
                names = sorted((n for n, v in verdicts.items() if v["subject_kind"] == kind),
                               key=lambda n: -sum(verdicts[n]["counts"].values()))[:25]
                if names:
                    sel = discord.ui.Select(placeholder=f"{kind.title()} lines", row=row, options=[
                        discord.SelectOption(label=n, value=n, description=verdicts[n]["verdict"]) for n in sorted(names)])
                    sel.callback = self._make_lines(sel)
                    self.add_item(sel)

    def current_embed(self) -> discord.Embed:
        return embed(text.changes_summary(self.bot.meta, self.bot.changes.get(self.role)))

    async def _on_patch(self, interaction: discord.Interaction) -> None:
        v = ChangesView(self.bot, self.owner_id, interaction.data["values"][0])
        await interaction.response.edit_message(embed=v.current_embed(), view=v)

    def _make_lines(self, sel: discord.ui.Select):
        async def cb(interaction: discord.Interaction) -> None:
            d = text.subject_lines(self.bot.changes.get(self.role), sel.values[0])
            await interaction.response.edit_message(embed=embed(d), view=self)
        return cb
