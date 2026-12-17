import traceback

import discord
from discord.ext import commands
from discord import app_commands

from banner_data import BANNER_NAME, banner_file
from config import INSTRUCTION_CHANNEL_ID
from embeds import build_instruction_embed


class CreateCinemaModal(discord.ui.Modal, title="🎬 Создание кинотеатра"):
    title_input = discord.ui.TextInput(
        label="Название", placeholder="1+1", min_length=1, max_length=80, required=True
    )
    year_rating_input = discord.ui.TextInput(
        label="Год, Рейтинг", placeholder="2011, 9.4", max_length=20, required=False
    )
    meta_input = discord.ui.TextInput(
        label="Жанр, Возраст, Длительность",
        placeholder="Драма, Комедия, 18+, 107 мин.",
        max_length=100, required=False,
    )
    description_input = discord.ui.TextInput(
        label="Описание", style=discord.TextStyle.paragraph,
        placeholder="Пара строк о фильме (можно пропустить)",
        max_length=1000, required=False,
    )
    avatar_input = discord.ui.TextInput(
        label="Ссылка на картинку (постер)", placeholder="https://...",
        max_length=1000, required=False,
    )

    async def on_submit(self, interaction: discord.Interaction):
        from create import process_cinema_creation
        await process_cinema_creation(
            interaction,
            title=self.title_input.value,
            year_rating=self.year_rating_input.value.strip() or None,
            meta=self.meta_input.value.strip() or None,
            description=self.description_input.value.strip() or None,
            avatar_url=self.avatar_input.value.strip() or None,
        )

    async def on_error(self, interaction: discord.Interaction, error: Exception):
        traceback.print_exception(error)
        await _reply(interaction, "✖️ Что-то пошло не так. Попробуй ещё раз.")


class CreateGameModal(discord.ui.Modal, title="🎮 Игровой сеанс"):
    title_input = discord.ui.TextInput(
        label="Игра", placeholder="CS2, Dota 2, Minecraft...", min_length=1, max_length=80, required=True
    )
    slots_input = discord.ui.TextInput(
        label="Сколько мест в войсе", placeholder="5 (пусто — без лимита)", max_length=3, required=False
    )
    description_input = discord.ui.TextInput(
        label="Описание", style=discord.TextStyle.paragraph,
        placeholder="Режим, ранг, кого ищешь (можно пропустить)",
        max_length=1000, required=False,
    )
    avatar_input = discord.ui.TextInput(
        label="Ссылка на картинку", placeholder="https://...", max_length=1000, required=False,
    )

    async def on_submit(self, interaction: discord.Interaction):
        from create import process_cinema_creation
        await process_cinema_creation(
            interaction,
            kind="game",
            title=self.title_input.value,
            slots=self.slots_input.value.strip() or None,
            description=self.description_input.value.strip() or None,
            avatar_url=self.avatar_input.value.strip() or None,
        )

    async def on_error(self, interaction: discord.Interaction, error: Exception):
        traceback.print_exception(error)
        await _reply(interaction, "✖️ Что-то пошло не так. Попробуй ещё раз.")


class CreateButton(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    # custom_id старой кнопки не меняем — панели, отправленные раньше, продолжат работать
    @discord.ui.button(
        label="Кинотеатр", emoji="🎬",
        style=discord.ButtonStyle.secondary, custom_id="create_cinema_btn",
    )
    async def create_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._open(interaction, CreateCinemaModal())

    @discord.ui.button(
        label="Игровой сеанс", emoji="🎮",
        style=discord.ButtonStyle.secondary, custom_id="create_game_btn",
    )
    async def game_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._open(interaction, CreateGameModal())

    @staticmethod
    async def _open(interaction: discord.Interaction, modal: discord.ui.Modal):
        from create import precheck
        error = precheck(interaction)
        if error:
            return await interaction.response.send_message(error, ephemeral=True)
        await interaction.response.send_modal(modal)


async def _reply(interaction: discord.Interaction, text: str):
    try:
        if interaction.response.is_done():
            await interaction.followup.send(text, ephemeral=True)
        else:
            await interaction.response.send_message(text, ephemeral=True)
    except discord.HTTPException:
        pass


class InstructionCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self):
        # Чтобы кнопка работала и после перезапуска бота
        self.bot.add_view(CreateButton())

    @app_commands.command(name="setup", description="Отправить панель создания кинотеатра")
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def setup(self, interaction: discord.Interaction):
        # Если канал не задан в настройках — отправляем туда, где вызвали команду
        channel = self.bot.get_channel(INSTRUCTION_CHANNEL_ID) or interaction.channel
        if not isinstance(channel, discord.abc.Messageable):
            return await interaction.response.send_message("✖️ Канал не найден.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        try:
            await send_instruction(channel)
        except discord.HTTPException as e:
            return await interaction.followup.send(f"✖️ Не удалось отправить панель: `{e}`", ephemeral=True)
        await interaction.followup.send(f"✔️ Панель отправлена в {channel.mention}.", ephemeral=True)

    async def cog_app_command_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        if isinstance(error, app_commands.MissingPermissions):
            return await _reply(interaction, "✖️ Эта команда только для администраторов.")
        traceback.print_exception(error)
        await _reply(interaction, "✖️ Что-то пошло не так.")


async def send_instruction(channel: discord.abc.Messageable):
    await channel.send(embed=build_instruction_embed(), file=banner_file(BANNER_NAME), view=CreateButton())


async def setup(bot: commands.Bot):
    await bot.add_cog(InstructionCog(bot))
