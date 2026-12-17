import io
import re
import time
import traceback

import discord
from discord.ext import commands

from config import (
    CINEMA_CATEGORY_ID, PING_ROLE_ID, LOG_CHANNEL_ID,
    JOIN_GRACE_SECONDS, CREATE_COOLDOWN_SECONDS,
)
from control import CinemaPanelView, find_user_cinema, get_control, has_cinema_role, is_moderator
from embeds import (
    announce_view, build_announce_embeds, build_panel_embed, clean_text, clean_title, kind_emoji,
)
from images import fetch_image, SPACER_PNG, SPACER_NAME

# Пользователи, у которых кинотеатр создаётся прямо сейчас (защита от двойного клика)
_creating: set[int] = set()
# Когда пользователь последний раз создавал кинотеатр (защита от спама пингами)
_last_created: dict[int, float] = {}


# ---------- РАЗБОР ФОРМЫ ----------
def parse_year_rating(raw: str | None) -> tuple[str | None, str | None]:
    """«2011, 9.4», «2011 9,4», «9.4/10 2011», «2011» — порядок и разделители не важны."""
    if not raw:
        return None, None
    year = None
    m = re.search(r"(?<![\d.])(\d{4})(?!\d|\.\d)", raw)
    if m and 1888 <= int(m.group(1)) <= 2100:
        year = m.group(1)
        raw = raw[:m.start()] + " " + raw[m.end():]

    rating = None
    m = re.search(r"(?<!\d)(\d{1,2}(?:[.,]\d{1,2})?)(?!\d)", raw)
    if m:
        r = float(m.group(1).replace(",", "."))
        if 0.0 <= r <= 10.0:
            rating = f"{r:g}"
    return year, rating


_AGE_RE = re.compile(r"(?i)^(\d{1,2}\s*\+|\d{1,2}\s*лет|g|pg|pg-13|r|nc-17)$")
_DUR_RE = re.compile(
    r"(?i)^(\d{1,3}\s*(мин(ут[а-я]*)?\.?|min\.?|m|м)"
    r"|\d{1,2}\s*(ч\.?|час[а-я]*|h)(\s*\d{1,2}\s*(мин(ут[а-я]*)?\.?|min\.?|m|м)?)?"
    r"|\d{1,2}:\d{2})$"
)


def parse_meta(raw: str | None) -> tuple[str | None, str | None, str | None]:
    """«Драма, Комедия, 18+, 107 мин.» → жанры, возраст, длительность. Порядок не важен."""
    if not raw:
        return None, None, None
    genres, age, duration = [], None, None
    for part in (p.strip() for p in re.split(r"[,;|]", raw)):
        if not part:
            continue
        if age is None and _AGE_RE.match(part):
            age = re.sub(r"\s+", "", part).upper() if "+" in part or part.isalpha() or "-" in part else part
        elif duration is None and _DUR_RE.match(part):
            duration = part
        elif duration is None and part.isdigit() and 20 <= int(part) <= 999:
            duration = f"{int(part)} мин."
        elif not part.isdigit():
            genres.append(part)
    genres_text = clean_text(", ".join(genres), 200) if genres else None
    return genres_text, age, duration


def parse_slots(raw: str | None) -> int | None:
    """«5», «5 человек», «до 10» -> число мест в войсе (2–99). Пусто или мусор — без лимита."""
    if not raw:
        return None
    m = re.search(r"\d{1,3}", raw)
    if not m:
        return None
    n = int(m.group())
    return n if 2 <= n <= 99 else None


def cooldown_left(user) -> int:
    """Сколько секунд осталось до следующего создания (модераторам — 0)."""
    if is_moderator(user):
        return 0
    last = _last_created.get(user.id)
    if last is None:
        return 0
    return max(0, int(last + CREATE_COOLDOWN_SECONDS - time.time()))


def precheck(interaction: discord.Interaction) -> str | None:
    """Общие проверки для кнопки и формы. Возвращает текст ошибки или None."""
    user = interaction.user
    if not has_cinema_role(user):
        return "✖️ У тебя нет роли для создания кинотеатра."
    existing = find_user_cinema(interaction.client, interaction.guild, user.id)
    if existing:
        return f"✖️ У тебя уже есть открытый сеанс: {existing.mention}\nЗакрой его, чтобы создать новый."
    if user.id in _creating:
        return "⌛ Твой сеанс уже создаётся, подожди секунду."
    left = cooldown_left(user)
    if left:
        return f"⌛ Новый сеанс можно создать <t:{int(time.time()) + left}:R>."
    return None


# ---------- СОЗДАНИЕ ----------
async def process_cinema_creation(
    interaction: discord.Interaction,
    *,
    title: str, year_rating: str | None = None, meta: str | None = None,
    description: str | None, avatar_url: str | None,
    kind: str = "movie", slots: str | None = None,
):
    user = interaction.user
    kind = "game" if kind == "game" else "movie"

    error = precheck(interaction)
    if error:
        return await interaction.response.send_message(error, ephemeral=True)

    title = clean_title(title)
    if not title:
        return await interaction.response.send_message("✖️ Название не может быть пустым.", ephemeral=True)

    _creating.add(user.id)
    try:
        await interaction.response.defer(ephemeral=True, thinking=True)

        # Скачиваем постер и проверяем, что это действительно картинка
        poster, poster_error = None, None
        if avatar_url:
            if re.match(r"^https?://\S+$", avatar_url):
                poster, poster_error = await fetch_image(avatar_url)
            else:
                poster_error = "некорректная ссылка"

        voice_channel, warnings = await create_cinema_voice(
            interaction, title, year_rating, meta, description, poster,
            kind=kind, slots=parse_slots(slots),
        )
        _last_created[user.id] = time.time()

        view = discord.ui.View()
        view.add_item(discord.ui.Button(
            label="Зайти в войс", emoji="🔊", style=discord.ButtonStyle.link,
            url=f"https://discord.com/channels/{interaction.guild.id}/{voice_channel.id}",
        ))
        what = "Игровой сеанс создан" if kind == "game" else "Кинотеатр создан"
        text = (
            f"✔️ {what}! Нажми на кнопку ниже, чтобы зайти в канал.\n"
            f"▪️ Зайди в течение {JOIN_GRACE_SECONDS // 60} мин., иначе он закроется."
        )
        if poster_error:
            warnings.insert(0, f"картинку не добавил: {poster_error}")
        for w in warnings:
            text += f"\n⚠️ {w[:1].upper()}{w[1:]}."
        await interaction.followup.send(text, view=view, ephemeral=True)
    except Exception as e:
        traceback.print_exc()
        try:
            await interaction.followup.send(f"✖️ Не удалось создать сеанс: `{e}`"[:1900], ephemeral=True)
        except discord.HTTPException:
            pass
    finally:
        _creating.discard(user.id)


def _allowed(bot_perms: discord.Permissions, **wanted) -> discord.PermissionOverwrite:
    """Выдаём только те права, которые есть у самого бота — иначе Discord откажет в создании канала."""
    if bot_perms.administrator:
        return discord.PermissionOverwrite(**wanted)
    return discord.PermissionOverwrite(**{k: v for k, v in wanted.items() if getattr(bot_perms, k, False)})


async def create_cinema_voice(
    interaction: discord.Interaction,
    title: str, year_rating: str | None, meta: str | None,
    description: str | None, poster: tuple[bytes, str] | None,
    kind: str = "movie", slots: int | None = None,
) -> tuple[discord.VoiceChannel, list[str]]:
    guild = interaction.guild
    owner = interaction.user
    bot: commands.Bot = interaction.client
    warnings: list[str] = []

    category_ch = discord.utils.get(guild.categories, id=CINEMA_CATEGORY_ID)
    role = guild.get_role(PING_ROLE_ID) if PING_ROLE_ID else None
    bot_perms = guild.me.guild_permissions

    # --- Войс-канал ---
    viewer = dict(view_channel=True, connect=True, speak=True, send_messages=True, read_message_history=True)
    overwrites = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False, connect=False),
        # Хост: демонстрация экрана + может выгнать мешающего зрителя.
        # Без «Управлять каналом» — иначе хост мог бы переименовать канал во что угодно или удалить его.
        owner: _allowed(bot_perms, **viewer, stream=True, priority_speaker=True, move_members=True),
        # Сам бот должен видеть канал, чтобы отправить панель и уведомления
        guild.me: _allowed(
            bot_perms, view_channel=True, connect=True, send_messages=True, embed_links=True,
            attach_files=True, read_message_history=True, manage_channels=True,
        ),
    }
    if role:
        overwrites[role] = discord.PermissionOverwrite(**viewer)
    else:
        overwrites[guild.default_role] = discord.PermissionOverwrite(**viewer)

    voice_channel = await guild.create_voice_channel(
        name=f"{kind_emoji(kind)} {title}"[:100], category=category_ch, overwrites=overwrites, position=0,
        user_limit=slots or 0, reason=f"Сеанс от {owner}",
    )

    # Сразу сохраняем — даже если дальше что-то упадёт, канал останется под контролем
    data = {"voice_id": voice_channel.id, "owner_id": owner.id, "title": title, "kind": kind, "peak": 0}
    bot.cinemas[voice_channel.id] = data
    bot.save_cinemas()

    # --- Разбор данных формы ---
    year, rating = parse_year_rating(year_rating) if kind == "movie" else (None, None)
    genres, age, duration = parse_meta(meta) if kind == "movie" else (None, None, None)
    description = clean_text(description, 1000)
    timestamp = int(time.time())
    poster_filename = f"poster.{poster[1]}" if poster else None

    def poster_file():
        # discord.File можно отправить только один раз, поэтому делаем новый под каждую отправку
        return discord.File(io.BytesIO(poster[0]), filename=poster_filename)

    # --- 1. Анонс (ошибка здесь не ломает сам кинотеатр) ---
    log_channel = guild.get_channel(LOG_CHANNEL_ID)
    if log_channel is None:
        warnings.append("канал анонсов не найден — анонс не отправлен")
    else:
        fields = dict(
            year=year, rating=rating, genres=genres, age=age, duration=duration,
            description=description, poster_filename=poster_filename, timestamp=timestamp,
            kind=kind, slots=slots,
        )
        files = [discord.File(io.BytesIO(SPACER_PNG), filename=SPACER_NAME)]
        if poster:
            files.insert(0, poster_file())
        try:
            msg = await log_channel.send(
                content=f"|| <@&{PING_ROLE_ID}> ||" if PING_ROLE_ID else None,
                embeds=build_announce_embeds(
                    owner_id=owner.id, voice_id=voice_channel.id, title=title, **fields
                ),
                files=files,
                view=announce_view(guild.id, voice_channel.id, kind),
                # Пингуем только роль кинотеатра — никаких @everyone из чужого текста
                allowed_mentions=discord.AllowedMentions(
                    everyone=False, users=False,
                    roles=[discord.Object(PING_ROLE_ID)] if PING_ROLE_ID else False,
                ),
            )
            data["announce"] = {"channel_id": log_channel.id, "message_id": msg.id, **fields}
            bot.save_cinemas()
        except discord.HTTPException as e:
            print(f"⚠️ Анонс не отправлен: {e}")
            warnings.append("анонс не отправлен — проверь права бота в канале анонсов")

    # --- 2. Панель в чат войса ---
    panel_kwargs = dict(
        embed=build_panel_embed(owner, title, timestamp, poster_filename, kind=kind, slots=slots),
        view=CinemaPanelView(voice_id=voice_channel.id),
    )
    if poster:
        panel_kwargs["file"] = poster_file()
    try:
        await voice_channel.send(**panel_kwargs)
    except discord.HTTPException as e:
        print(f"⚠️ Панель не отправлена: {e}")
        warnings.append("панель управления не отправлена — проверь права бота")

    # --- 3. Если хост так и не зайдёт — кинотеатр закроется сам ---
    cog = get_control(bot)
    if cog and not any(m.id == owner.id for m in voice_channel.members):
        cog.start_timer(voice_channel, JOIN_GRACE_SECONDS, first_join=True)

    return voice_channel, warnings


class CreateCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot


async def setup(bot: commands.Bot):
    await bot.add_cog(CreateCog(bot))
