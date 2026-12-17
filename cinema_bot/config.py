import os
from dotenv import load_dotenv

load_dotenv()


def _env_id(name: str, default: int | None = 0, required: bool = False) -> int | None:
    """Читает ID из переменной окружения. Пробелы и мусор не роняют бота с непонятной ошибкой."""
    raw = (os.getenv(name) or "").strip()
    if raw.isdigit():
        return int(raw)
    if required:
        raise ValueError(f"❌ Переменная {name} не найдена или не число! Добавь её в панели Bothost.")
    if raw:
        print(f"⚠️ Переменная {name}='{raw}' не число — игнорирую.")
    return default


TOKEN = (os.getenv("TOKEN") or os.getenv("DISCORD_BOT_TOKEN") or "").strip()
if not TOKEN:
    raise ValueError("❌ Переменная TOKEN не найдена! Добавь её в панели Bothost.")

GUILD_ID = _env_id("GUILD_ID", required=True)
INSTRUCTION_CHANNEL_ID = _env_id("INSTRUCTION_CHANNEL_ID")
CINEMA_CATEGORY_ID = _env_id("CINEMA_CATEGORY_ID")
PING_ROLE_ID = _env_id("PING_ROLE_ID", default=None)

# Канал анонсов кинотеатров (можно переопределить переменной LOG_CHANNEL_ID)
LOG_CHANNEL_ID = _env_id("LOG_CHANNEL_ID", default=1563166854359425045)

CINEMA_DATA_FILE = os.getenv("CINEMA_DATA_FILE", "/app/data/cinemas.json")

# Сколько секунд ждём возвращения хоста, прежде чем закрыть кинотеатр
GRACE_SECONDS = 60
# Сколько секунд даём хосту, чтобы впервые зайти в только что созданный кинотеатр
JOIN_GRACE_SECONDS = 180
# Пауза между созданием кинотеатров одним человеком (защита от спама пингами роли)
CREATE_COOLDOWN_SECONDS = 300

# ---------- Единый чёрно-белый стиль ----------
# Белая полоска эмбеда на тёмной теме Discord. Чистый 0x000000 Discord считает «нет цвета».
COLOR = 0xFFFFFF
