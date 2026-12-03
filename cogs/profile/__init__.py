# cogs/profile/__init__.py
"""/profile [member] [private]"""
import asyncio
import time
from typing import Dict, List, Optional

import discord
from discord import app_commands, ui
from discord.ext import commands, tasks
from logger import log

from cogs.calendar.helpers import PUBLIC_COOLDOWN
from .format import stars
from .store import INACTIVE_DAYS, ProfileStore, ProfileUnavailable
from .remote import RemoteError

PER_PAGE = 20
ACCENT = 0x43D7D7
ACTIVITY_APP_ID = 1412586378168111135


def activity_profile_url(user_id: int) -> str:
    """Abre la Activity directamente en PROFILE del usuario indicado (``referrer_id``)."""
    return f"https://discord.com/activities/{ACTIVITY_APP_ID}?referrer_id={user_id}"

async def reply(interaction: discord.Interaction, **kwargs):
    """Responde, o continua con un followup si ya se hizo defer (Discord solo da 3 s para la 1.ª respuesta)."""
    if interaction.response.is_done():
        return await interaction.followup.send(**kwargs)
    return await interaction.response.send_message(**kwargs)


UNAVAILABLE = "The profile database isn't answering right now. Please try again in a minute."

def _line(icon: str, name: str, dupes: int) -> str:
    return f"{stars(dupes)} {icon} {name}"


class ProfileView(ui.LayoutView):
    """Una pagina del perfil. Los botones (solo para quien ejecuto el comando) cambian de pagina."""

    def __init__(self, owner_id: int, target: discord.abc.User, entries: List[tuple],
                 total: int, updated_at: Optional[int] = None, page: int = 0):
        """``entries``: [(personaje, dupes)] ya ordenado."""
        super().__init__(timeout=300)
        self.owner_id, self.target, self.entries, self.total = owner_id, target, entries, total
        self.updated_at = updated_at
        pages = max(1, -(-len(entries) // PER_PAGE))
        self.page = min(max(page, 0), pages - 1)

        dupes = sum(d for _, d in entries)
        head = (
            f"## 🪪 __PROFILE__ · {target.display_name.upper()}\n"
            f"`{len(entries)}/{total}` characters unlocked"
        )
        if updated_at:
            head += f"\n\n-# 🗑️ Profiles are removed after 1 year of inactivity.\n-#  `⤷` ⌛ Scheduled for removed <t:{updated_at + 31536000 }:R>."
        self.entries = entries = sorted(entries, key=lambda e: (e[0]["full_name"].lower(), e[0]["prev_name"].lower()))
        chunk = entries[self.page * PER_PAGE:(self.page + 1) * PER_PAGE]
        body = "\n".join(_line(c["icon"], c["name"], d) for c, d in chunk) or "*No characters claimed yet. Use `/profile edit`.*"

        box = ui.Container(accent_colour=ACCENT)
        box.add_item(ui.TextDisplay(head))
        box.add_item(ui.Separator())
        box.add_item(ui.TextDisplay(body))
        if pages > 1:
            box.add_item(ui.Separator())
            row = ui.ActionRow()
            prev = ui.Button(label="◀", style=discord.ButtonStyle.secondary, disabled=self.page == 0)
            nxt = ui.Button(label="▶", style=discord.ButtonStyle.secondary, disabled=self.page >= pages - 1)
            prev.callback = lambda i: self._go(i, -1)
            nxt.callback = lambda i: self._go(i, +1)
            row.add_item(prev)
            row.add_item(ui.Button(label=f"{self.page + 1}/{pages}", style=discord.ButtonStyle.primary, disabled=True))
            row.add_item(nxt)
            box.add_item(row)
        # Activity: tu propio perfil -> EDIT MY PROFILE; el de otra persona -> VIEW PROFILE (mismo enlace en ambos)
        box.add_item(ui.Separator())
        link = ui.ActionRow()
        label = "EDIT MY PROFILE" if target.id == owner_id else "VIEW PROFILE"
        link.add_item(ui.Button(label=label, style=discord.ButtonStyle.link, url=activity_profile_url(target.id)))
        box.add_item(link)
        self.add_item(box)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.owner_id:
            return True
        await interaction.response.send_message("Run `/profile` yourself to browse a profile.", ephemeral=True)
        return False

    async def _go(self, interaction: discord.Interaction, step: int):
        view = ProfileView(self.owner_id, self.target, self.entries, self.total, self.updated_at, self.page + step)
        await interaction.response.edit_message(view=view)


class Profile(commands.Cog, name="Profile"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.store = ProfileStore()
        self._public_cooldowns: Dict[int, float] = {}

    async def cog_load(self):
        asyncio.create_task(asyncio.to_thread(self.store.warm))
        self.manifest_loop.start()
        self.prune_loop.start()
        self.flush_loop.start()

    async def cog_unload(self):
        self.manifest_loop.cancel()
        self.prune_loop.cancel()
        self.flush_loop.cancel()
        try:                                   # lo pendiente se envia antes de apagar
            await asyncio.to_thread(self.store.flush, True)
        except RemoteError as err:
            log(f"[PROFILE]: final flush failed, {self.store.pending()} profile(s) stay pending locally: {err}",
                "profile", level="CRIT", show=False)

    @tasks.loop(hours=1)
    async def manifest_loop(self):
        """Baja el manifiesto de personajes del repo de datos (al arrancar y cada hora); sin red queda la copia local."""
        try:
            if await asyncio.to_thread(self.store.roster.sync_remote):
                log(f"[PROFILE]: character manifest updated ({len(self.store.roster.items)} characters)", "profile", show=False)
        except Exception as err:
            log(f"[PROFILE]: manifest download failed: {err}", "profile", level="WARN", show=False)

    @tasks.loop(seconds=30)
    async def flush_loop(self):
        """Envia a la nube los perfiles que ya llevan un rato sin cambios (ver ProfileStore)."""
        try:
            written = await asyncio.to_thread(self.store.flush)
        except RemoteError as err:
            log(f"[PROFILE]: cloud unavailable, {self.store.pending()} profile(s) pending: {err}",
                "profile", level="WARN", show=False)
            return
        if written:
            log(f"[PROFILE]: {written} profile(s) saved to the cloud", "profile", show=False)

    @flush_loop.before_loop
    async def _before_flush(self):
        await self.bot.wait_until_ready()

    @tasks.loop(hours=24)
    async def prune_loop(self):
        try:
            removed = await asyncio.to_thread(self.store.prune)
        except RemoteError as err:
            log(f"[PROFILE]: prune skipped, cloud unavailable: {err}", "profile", level="WARN", show=False)
            return
        if removed:
            log(f"[PROFILE]: {removed} inactive profile(s) deleted", "profile", show=False)

    # ---------------- /profile ----------------
    @app_commands.command(name="profile", description="See the characters (and dupes) you or another member have unlocked.")
    @app_commands.describe(member="Whose profile to see (default: yours)", private="Reply privately (default: True)")
    async def profile(self, interaction: discord.Interaction, member: Optional[discord.User] = None, private: bool = True):
        self.store.note_username(interaction.user.id, interaction.user.name)   # para que la Activity pueda buscarte
        if not private:
            now, channel = time.time(), interaction.channel_id
            if self._public_cooldowns.get(channel, 0) > now:
                await interaction.response.send_message(
                    "# OOPS!\nGlobal features have a cooldown system to avoid spam...", ephemeral=True)
                return
            self._public_cooldowns[channel] = now + PUBLIC_COOLDOWN

        target = member or interaction.user
        if target.bot:
            await interaction.response.send_message("Bots don't play the game... yet.", ephemeral=True)
            return
        if not self.store.cached(target.id):      # primera vez: hay que ir a la nube, puede tardar mas de 3 s
            await interaction.response.defer(ephemeral=private)
        try:
            await self.store.load(target.id)
        except ProfileUnavailable:
            await reply(interaction, content=UNAVAILABLE, ephemeral=True)
            return
        entries, updated_at = self.store.get(target.id)
        view = ProfileView(interaction.user.id, target, entries, len(self.store.roster.items), updated_at)
        await reply(interaction, view=view, ephemeral=private)


async def setup(bot: commands.Bot):
    await bot.add_cog(Profile(bot))
    log("[COMMAND BUILDER]: /profile", "slash", show=False)
