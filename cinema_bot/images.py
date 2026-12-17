import asyncio
import ipaddress
import socket
import struct
import zlib
from urllib.parse import urlparse, urljoin

import aiohttp
from aiohttp.resolver import ThreadedResolver

MAX_IMAGE_BYTES = 8 * 1024 * 1024  # безопасно для серверов без буста
MAX_URL_LENGTH = 1000
ALLOWED_PORTS = {None, 80, 443, 8080, 8443}
_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; CinemaBot/1.0)"}
_REDIRECTS = (301, 302, 303, 307, 308)


def sniff_ext(head: bytes) -> str | None:
    """Определяем реальный формат по первым байтам, а не по ссылке."""
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head[:3] == b"\xff\xd8\xff":
        return "jpg"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    return None


def is_public_ip(raw: str) -> bool:
    try:
        ip = ipaddress.ip_address(raw.split("%")[0])
    except ValueError:
        return False
    # ::ffff:127.0.0.1 и подобные — проверяем вложенный IPv4
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


async def _is_public_host(host: str) -> bool:
    """Предварительная проверка — чтобы дать понятную ошибку."""
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        return False
    return bool(infos) and all(is_public_ip(info[4][0]) for info in infos)


class PublicOnlyResolver(ThreadedResolver):
    """Настоящая защита: aiohttp подключается ТОЛЬКО к публичным адресам.
    Закрывает лазейку «DNS rebinding», когда домен при проверке отвечает публичным IP,
    а при подключении — внутренним."""

    async def resolve(self, host, port=0, family=socket.AF_INET):
        results = await super().resolve(host, port, family)
        safe = [r for r in results if is_public_ip(r["host"])]
        if not safe:
            raise OSError(f"{host}: внутренний адрес запрещён")
        return safe


async def fetch_image(url: str) -> tuple[tuple[bytes, str] | None, str | None]:
    """
    Скачивает картинку по ссылке.
    Возвращает ((байты, расширение), None) при успехе или (None, причина) при ошибке.
    """
    if len(url) > MAX_URL_LENGTH:
        return None, "слишком длинная ссылка"
    try:
        timeout = aiohttp.ClientTimeout(total=15)
        connector = aiohttp.TCPConnector(resolver=PublicOnlyResolver(), limit=4)
        async with aiohttp.ClientSession(
            timeout=timeout, headers=_HEADERS, connector=connector, trust_env=False
        ) as session:
            for _ in range(4):
                parsed = urlparse(url)
                if parsed.scheme not in ("http", "https") or not parsed.hostname:
                    return None, "некорректная ссылка"
                if parsed.port not in ALLOWED_PORTS:
                    return None, "ссылка недоступна"
                if not await _is_public_host(parsed.hostname):
                    return None, "ссылка недоступна"

                async with session.get(url, allow_redirects=False) as resp:
                    if resp.status in _REDIRECTS and resp.headers.get("Location"):
                        url = urljoin(url, resp.headers["Location"])
                        continue
                    if resp.status != 200:
                        return None, f"сервер ответил кодом {resp.status}"
                    if resp.content_length and resp.content_length > MAX_IMAGE_BYTES:
                        return None, "файл больше 8 МБ"

                    data = bytearray()
                    async for chunk in resp.content.iter_chunked(65536):
                        data += chunk
                        if len(data) > MAX_IMAGE_BYTES:
                            return None, "файл больше 8 МБ"

                    ext = sniff_ext(bytes(data[:16]))
                    if not ext:
                        return None, "ссылка ведёт не на картинку (нужна прямая ссылка на png/jpg/webp/gif)"
                    return (bytes(data), ext), None
            return None, "слишком много перенаправлений"
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
        return None, "не удалось скачать картинку"
    except Exception as e:  # кривой адрес, IDNA и т.п. — не роняем создание кинотеатра
        print(f"⚠️ fetch_image: {type(e).__name__}: {e}")
        return None, "некорректная ссылка"


# ---------- Невидимая «распорка» для выравнивания ширины эмбедов ----------
def _png_chunk(kind: bytes, data: bytes) -> bytes:
    body = kind + data
    return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)


def make_spacer_png(width: int = 800, height: int = 2) -> bytes:
    """Полностью прозрачный PNG. Discord растягивает эмбед с картинкой до максимальной
    ширины (400 px), поэтому текстовые эмбеды становятся такими же широкими, как с постером."""
    row = b"\x00" + b"\x00\x00\x00\x00" * width
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + _png_chunk(b"IDAT", zlib.compress(row * height))
        + _png_chunk(b"IEND", b"")
    )


SPACER_PNG = make_spacer_png()
SPACER_NAME = "spacer.png"
