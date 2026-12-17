import asyncio
import time

import discord
from discord.ext import commands

from config import GRACE_SECONDS, PING_ROLE_ID
from embeds import build_announce_embeds


# ---------- ОБЩИЕ ПРОВЕРКИ ----------
def has_cinema_role(member) -> bool:
    """Создавать кинотеатр могут только люди с ролью кинотеатра."""
    if not PING_ROLE_ID:
        return True
    return any(r.id == PING_ROLE_ID for r in getattr(member, "roles", []))


def is_moderator(member) -> bool:
    """Модераторы (право «Управлять каналами») могут закрыть любой кинотеатр."""
    perms = getattr(member, "guild_permissions", None)
    return bool(perms and (perms.manage_channels or perms.administrator))


def find_user_cinema(bot: commands.Bot, guild: discord.Guild, user_id: int):
    """Возвращает открытый кинотеатр пользователя (канал) или None.
    Заодно чистит записи о каналах, которых уже не существует."""
    changed = False
    found = None
    for voice_id, data in list(bot.cinemas.items()):
        if data.get("owner_id") != user_id:
            continue
        channel = guild.get_channel(voice_id)
        if channel:
            found = channel
        else:
            bot.cinemas.pop(voice_id, None)
            changed = True
    if changed:
        bot.save_cinemas()
    return found


def get_control(bot: commands.Bot) -> "ControlCog | None":
    return bot.get_cog("ControlCog")


# ---------- КНОПКИ ----------
class ConfirmCloseView(discord.ui.View):
    def __init__(self, voice_id: int):
        super().__init__(timeout=30)
        self.voice_id = voice_id
        self.origin: discord.Interaction | None = None

    async def on_timeout(self):
        if self.origin:
            try:
                await self.origin.edit_original_response(content="▪️ Время вышло, отменено.", view=None)
            except discord.HTTPException:
                pass

    @discord.ui.button(label="Да, закрыть", emoji="🗑️", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stop()
        await interaction.response.edit_message(content="▪️ Сеанс закрывается...", view=None)
        cog = get_control(interaction.client)
        ok = await cog.close_cinema(self.voice_id, "Кинотеатр закрыт кнопкой") if cog else False
        if not ok:
            try:
                await interaction.edit_original_response(
                    content="✖️ Не удалось удалить канал — проверь права бота «Управлять каналами»."
                )
            except discord.HTTPException:
                pass

    @discord.ui.button(label="Отмена", emoji="↩️", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stop()
        await interaction.response.edit_message(content="▪️ Отменено.", view=None)


class CinemaPanelView(discord.ui.View):
    def __init__(self, voice_id: int):
        super().__init__(timeout=None)
        self.voice_id = voice_id
        self.close_cinema.custom_id = f"close_cinema:{voice_id}"

    @discord.ui.button(label="Закрыть сеанс", emoji="🗑️", style=discord.ButtonStyle.secondary)
    async def close_cinema(self, interaction: discord.Interaction, button: discord.ui.Button):
        data = interaction.client.cinemas.get(self.voice_id)
        if not data:
            return await interaction.response.send_message("▪️ Этот сеанс уже закрыт.", ephemeral=True)
        if interaction.user.id != data["owner_id"] and not is_moderator(interaction.user):
            return await interaction.response.send_message(
                "✖️ Закрыть сеанс может только хост или модератор.", ephemeral=True
            )
        view = ConfirmCloseView(self.voice_id)
        await interaction.response.send_message(
            "⚠️ Точно закрыть сеанс? Канал будет удалён.", view=view, ephemeral=True
        )
        view.origin = interaction


# ---------- ЛОГИКА ----------
class ControlCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.timers: dict[int, asyncio.Task] = {}
        self.notices: dict[int, discord.Message] = {}

    async def cog_load(self):
        # Кнопки «Закрыть» продолжают работать после перезапуска
        for voice_id in self.bot.cinemas:
            self.bot.add_view(CinemaPanelView(voice_id=voice_id))

    async def cog_unload(self):
        for task in self.timers.values():
            task.cancel()
        self.timers.clear()

    # ---------- после перезапуска: наводим порядок ----------
    @commands.Cog.listener()
    async def on_ready(self):
        for voice_id, data in list(self.bot.cinemas.items()):
            channel = self.bot.get_channel(voice_id)
            if channel is None:
                # Канал удалили, пока бот был выключен
                self.bot.cinemas.pop(voice_id, None)
                self.bot.save_cinemas()
                await self.finish_announcement(data)
            elif not any(m.id == data["owner_id"] for m in channel.members):
                # Хост ушёл, пока бот был выключен — даём ему минуту, как обычно
                self.start_timer(channel, GRACE_SECONDS)

    # ---------- хост вышел / вернулся ----------
    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        if before.channel == after.channel:
            return  # мут/размут/стрим — не интересует

        if before.channel and before.channel.id in self.bot.cinemas:
            if member.id == self.bot.cinemas[before.channel.id]["owner_id"]:
                self.start_timer(before.channel, GRACE_SECONDS)

        if after.channel and after.channel.id in self.bot.cinemas:
            data = self.bot.cinemas[after.channel.id]
            # Пик людей в войсе (без ботов) — покажем в анонсе после окончания
            people = sum(1 for m in after.channel.members if not getattr(m, "bot", False))
            if people > data.get("peak", 0):
                data["peak"] = people
                self.bot.save_cinemas()
            if member.id == data["owner_id"]:
                await self.cancel_timer(after.channel.id)

    def start_timer(self, channel: discord.VoiceChannel, seconds: int, first_join: bool = False):
        if channel.id in self.timers:
            return
        self.timers[channel.id] = asyncio.create_task(self._countdown(channel, seconds, first_join))

    def _drop_timer(self, voice_id: int) -> "discord.Message | None":
        task = self.timers.pop(voice_id, None)
        if task and task is not asyncio.current_task():
            task.cancel()
        return self.notices.pop(voice_id, None)

    async def cancel_timer(self, voice_id: int):
        notice = self._drop_timer(voice_id)
        if notice:
            try:
                await notice.delete()
            except discord.HTTPException:
                pass

    async def _countdown(self, channel: discord.VoiceChannel, seconds: int, first_join: bool):
        voice_id = channel.id
        deadline = int(time.time()) + seconds
        text = (
            f"⌛ Хост ещё не зашёл в канал. Если он не зайдёт <t:{deadline}:R>, сеанс будет закрыт."
            if first_join else
            f"⌛ Хост вышел из канала. Если он не вернётся <t:{deadline}:R>, сеанс будет закрыт."
        )
        try:
            try:
                self.notices[voice_id] = await channel.send(text)
            except discord.HTTPException:
                pass

            await asyncio.sleep(seconds)

            # Убираем себя заранее, чтобы удаление канала не отменило эту задачу
            if self.timers.get(voice_id) is asyncio.current_task():
                self.timers.pop(voice_id, None)

            data = self.bot.cinemas.get(voice_id)
            voice = self.bot.get_channel(voice_id)
            if data is None:
                return
            if voice and any(m.id == data["owner_id"] for m in voice.members):
                await self.cancel_timer(voice_id)  # хост уже в канале — просто убираем уведомление
                return
            reason = "Хост не зашёл в кинотеатр" if first_join else "Хост не вернулся в течение минуты"
            await self.close_cinema(voice_id, reason)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            print(f"⚠️ Таймер {voice_id}: {type(e).__name__}: {e}")
        finally:
            if self.timers.get(voice_id) is asyncio.current_task():
                self.timers.pop(voice_id, None)
            if voice_id not in self.timers:
                self.notices.pop(voice_id, None)

    # ---------- закрытие ----------
    async def close_cinema(self, voice_id: int, reason: str) -> bool:
        """Удаляет канал, запись и «гасит» анонс. False — если канал удалить не получилось."""
        data = self.bot.cinemas.pop(voice_id, None)
        voice = self.bot.get_channel(voice_id)
        if voice:
            try:
                await voice.delete(reason=reason)
            except discord.NotFound:
                pass
            except discord.HTTPException as e:
                print(f"⚠️ Не удалось удалить канал {voice_id}: {e}")
                if data is not None:
                    self.bot.cinemas[voice_id] = data  # канал жив — продолжаем его отслеживать
                return False

        self._drop_timer(voice_id)  # канал удалён — уведомление исчезло вместе с ним
        if data is not None:
            self.bot.save_cinemas()
            await self.finish_announcement(data)
        return True

    async def finish_announcement(self, data: dict):
        """Меняет анонс на «Сеанс завершён» и убирает кнопку входа."""
        a = data.get("announce")
        if not a:
            return
        channel = self.bot.get_channel(a.get("channel_id", 0))
        if channel is None:
            return
        try:
            embeds = build_announce_embeds(
                owner_id=data["owner_id"], voice_id=data.get("voice_id", 0), title=data["title"],
                year=a.get("year"), rating=a.get("rating"), genres=a.get("genres"),
                age=a.get("age"), duration=a.get("duration"), description=a.get("description"),
                poster_filename=a.get("poster_filename"), timestamp=a["timestamp"],
                ended_at=max(int(time.time()), a["timestamp"] + 60),
                kind=data.get("kind", "movie"), slots=a.get("slots"), peak=data.get("peak"),
            )
            await channel.get_partial_message(a["message_id"]).edit(embeds=embeds, view=None)
        except (discord.HTTPException, KeyError) as e:
            print(f"⚠️ Не удалось обновить анонс: {e}")

    # ---------- канал удалён вручную ----------
    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel):
        data = self.bot.cinemas.pop(channel.id, None)
        self._drop_timer(channel.id)
        if data is not None:
            self.bot.save_cinemas()
            await self.finish_announcement(data)


async def setup(bot: commands.Bot):
    await bot.add_cog(ControlCog(bot))
