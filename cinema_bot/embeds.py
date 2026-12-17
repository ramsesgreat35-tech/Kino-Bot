"""Весь внешний вид бота в одном месте: единый чёрно-белый стиль."""
import re

import discord

from config import COLOR, GRACE_SECONDS
from banner_data import BANNER_NAME
from images import SPACER_NAME

# Серый для «погасших» (завершённых) анонсов
COLOR_ENDED = 0x4E5058

# Тип сеанса: фильм или игра
KIND_EMOJI = {"movie": "🎬", "game": "🎮"}


def kind_emoji(kind: str | None) -> str:
    return KIND_EMOJI.get(kind or "movie", "🎬")


def plural(n: int, one: str, few: str, many: str) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many

# Приглашения на другие сервера в анонсах не нужны
_INVITE_RE = re.compile(
    r"(?:https?://)?(?:www\.)?(?:discord(?:app)?\.(?:gg|io|me|li|com/invite)|dsc\.gg)/\S+",
    re.IGNORECASE,
)


def clean_text(text: str | None, limit: int) -> str | None:
    """Убирает инвайты, огромные заголовки (#) и лишние пустые строки."""
    if not text:
        return None
    text = _INVITE_RE.sub("[ссылка удалена]", text)
    lines = []
    for line in text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith(("#", "-#", ">")):
            line = "\\" + stripped  # не даём превратить описание в гигантский заголовок
        lines.append(line.rstrip())
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return text[:limit] or None


def clean_title(text: str | None) -> str:
    text = _INVITE_RE.sub("", text or "")
    text = re.sub(r"\s+", " ", text).strip().lstrip("#>-").strip()
    return text[:80]


def quote(text: str) -> str:
    """Каждая строка — цитата '> ', чтобы блок не растягивался на всё сообщение."""
    return "\n".join(f"> {line}" if line.strip() else ">" for line in text.splitlines())


def format_length(seconds: int) -> str:
    minutes = max(1, seconds // 60)
    h, m = divmod(minutes, 60)
    return f"{h} ч {m} мин" if h else f"{m} мин"


# ---------- АНОНС (до 3 эмбедов) ----------
def build_announce_embeds(
    *, owner_id: int, voice_id: int, title: str, year: str | None, rating: str | None,
    genres: str | None, age: str | None, duration: str | None, description: str | None,
    poster_filename: str | None, timestamp: int, ended_at: int | None = None,
    kind: str = "movie", slots: int | None = None, peak: int | None = None,
) -> list[discord.Embed]:
    color = COLOR_ENDED if ended_at else COLOR
    embeds: list[discord.Embed] = []

    # 1. Постер — только если он реально загрузился
    if poster_filename:
        embeds.append(discord.Embed(color=color).set_image(url=f"attachment://{poster_filename}"))

    # 2. Название, описание, жанры, характеристики
    head = f"# {kind_emoji(kind)} {title}"
    if year:
        head += f" ({year})"
    blocks = [head]
    if description:
        blocks.append(quote(description))

    info = []
    if genres:
        info.append(f"> **Жанры** ▸ {genres}")
    stats = []
    if rating:
        stats.append(f"★ **{rating}**/10")
    if age:
        stats.append(f"**{age}**")
    if duration:
        stats.append(f"**{duration}**")
    if slots:
        stats.append(f"👥 **{slots}** {plural(slots, 'место', 'места', 'мест')}")
    if stats:
        info.append("> " + "  ┃  ".join(stats))
    if info:
        blocks.append("\n".join(info))

    embeds.append(
        discord.Embed(color=color, description="\n\n".join(blocks)[:4096])
        .set_image(url=f"attachment://{SPACER_NAME}")
    )

    # 3. Кто, где и когда
    if ended_at:
        where = (
            f"### 🖤 Проводил: <@{owner_id}>\n"
            f"### 🔇 Сеанс завершён <t:{ended_at}:R>\n"
            f"### 🕒 Длился: {format_length(ended_at - timestamp)}"
        )
        if peak:
            where += f"\n### 👥 Пик в войсе: {peak} {plural(peak, 'человек', 'человека', 'человек')}"
    else:
        where = (
            f"### 🤍 Проводит: <@{owner_id}>\n"
            f"### 🔊 Место: <#{voice_id}>\n"
            f"### 🕒 Начало: <t:{timestamp}:f>"
        )
    embeds.append(
        discord.Embed(color=color, description=where).set_image(url=f"attachment://{SPACER_NAME}")
    )
    return embeds


def announce_view(guild_id: int, voice_id: int, kind: str = "movie") -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(discord.ui.Button(
        label="Зайти в кинотеатр" if kind != "game" else "Зайти в игру",
        emoji=kind_emoji(kind), style=discord.ButtonStyle.link,
        url=f"https://discord.com/channels/{guild_id}/{voice_id}",
    ))
    return view


# ---------- ПАНЕЛЬ В ЧАТЕ ВОЙСА ----------
def build_panel_embed(owner: discord.abc.User, title: str, timestamp: int,
                      poster_filename: str | None = None, kind: str = "movie",
                      slots: int | None = None) -> discord.Embed:
    if kind == "game":
        tips = (
            "> ▪️ Зови друзей — ссылка на войс есть в анонсе\n"
            "> ▪️ Можно стримить игру через **демонстрацию экрана**\n"
            f"> ▪️ Если хост выйдет и не вернётся за {GRACE_SECONDS} сек., сеанс закроется\n"
            "> ▪️ Когда наиграетесь — нажми кнопку ниже"
        )
    else:
        tips = (
            "> ▪️ Включи **демонстрацию экрана** в войсе\n"
            "> ▪️ Во время фильма соблюдайте тишину\n"
            f"> ▪️ Если хост выйдет и не вернётся за {GRACE_SECONDS} сек., кинотеатр закроется\n"
            "> ▪️ Когда досмотрите — нажми кнопку ниже"
        )
    head = f"### 🤍 Хост: {owner.mention}\n> 🕒 Начало: <t:{timestamp}:t>"
    if slots:
        head += f"\n> 👥 Мест: {slots}"
    embed = discord.Embed(
        color=COLOR,
        title=f"{kind_emoji(kind)} {title}",
        description=f"{head}\n\n**Подсказки**\n{tips}",
    )
    embed.set_thumbnail(url=owner.display_avatar.url)
    if poster_filename:
        embed.set_image(url=f"attachment://{poster_filename}")
    embed.set_footer(text="Панель управления сеансом")
    return embed


# ---------- ПАНЕЛЬ «СОЗДАТЬ КИНОТЕАТР» ----------
def build_instruction_embed() -> discord.Embed:
    embed = discord.Embed(
        color=COLOR,
        description=(
            "Собери друзей на фильм или игру за пару секунд 🎞️\n\n"
            "### Как это работает\n"
            "> `01` Нажми **«Кинотеатр»** или **«Игровой сеанс»** ниже\n"
            "> `02` Заполни форму — почти всё можно пропустить\n"
            "> `03` Бот создаст голосовой канал и анонсирует сеанс\n"
            "> `04` Заходи в войс и включай демонстрацию экрана 🍿\n\n"
            "### Правила\n"
            "> ▪️ Создатель управляет своим сеансом\n"
            "> ▪️ Один открытый сеанс на человека\n"
            "> ▪️ Во время фильма соблюдай тишину\n"
            "> ▪️ Уважай других зрителей"
        ),
    )
    embed.set_image(url=f"attachment://{BANNER_NAME}")
    embed.set_footer(text="Создавать сеансы могут только участники с ролью кинотеатра")
    return embed
