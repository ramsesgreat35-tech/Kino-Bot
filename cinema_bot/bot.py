import json
import os
import shutil

import discord
from discord.ext import commands

from config import TOKEN, CINEMA_DATA_FILE, GUILD_ID


class CinemaBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.members = True        # нужны для списка людей в войсе
        intents.voice_states = True   # нужны, чтобы знать, что хост вышел
        # message_content не нужен: текстовых команд нет, только кнопки и /setup
        super().__init__(command_prefix=commands.when_mentioned, intents=intents)
        self.cinemas: dict[int, dict] = self._load_cinemas()

    def _load_cinemas(self) -> dict:
        if not os.path.exists(CINEMA_DATA_FILE):
            return {}
        try:
            with open(CINEMA_DATA_FILE, "r", encoding="utf-8") as f:
                return {int(k): v for k, v in json.load(f).items()}
        except Exception as e:
            # Не затираем испорченный файл молча — сохраняем копию для разбора
            print(f"⚠️ Не удалось прочитать {CINEMA_DATA_FILE}: {e}")
            try:
                shutil.copy(CINEMA_DATA_FILE, CINEMA_DATA_FILE + ".broken")
            except OSError:
                pass
            return {}

    def save_cinemas(self):
        """Пишем во временный файл и подменяем — при падении посреди записи файл не испортится."""
        tmp = CINEMA_DATA_FILE + ".tmp"
        try:
            os.makedirs(os.path.dirname(CINEMA_DATA_FILE) or ".", exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({str(k): v for k, v in self.cinemas.items()}, f, ensure_ascii=False, indent=2)
            os.replace(tmp, CINEMA_DATA_FILE)
        except OSError as e:
            print(f"⚠️ Ошибка сохранения: {e}")

    async def setup_hook(self):
        # control первым: create и instruction опираются на него
        for ext in ["control", "create", "instruction"]:
            await self.load_extension(ext)  # если модуль сломан — лучше упасть сразу, чем работать наполовину
            print(f"✔️ Модуль {ext} загружен")

        guild = discord.Object(id=GUILD_ID)
        self.tree.copy_global_to(guild=guild)
        await self.tree.sync(guild=guild)
        print("✔️ Команды синхронизированы")

    async def on_ready(self):
        print(f"✔️ Бот запущен как {self.user}")


bot = CinemaBot()

if __name__ == "__main__":
    bot.run(TOKEN)
