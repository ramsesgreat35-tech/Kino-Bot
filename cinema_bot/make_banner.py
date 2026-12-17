"""Рисует АНИМИРОВАННЫЙ чёрно-белый баннер (GIF) и сразу записывает его в banner_data.py.
Запуск (нужны Pillow и numpy, на хостинге не нужен): python make_banner.py"""
import base64
import io
import math
import random

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1600, 600            # рисуем крупно ради сглаживания...
OUT_W, OUT_H = 800, 300     # ...и уменьшаем: Discord всё равно показывает баннер шириной ~400–550 px
FRAMES, FRAME_MS = 30, 90   # 2.7 секунды, бесшовная петля
BOLD = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
BLACK = "/usr/share/fonts/opentype/noto/NotoSansCJK-Black.ttc"
GAMES = ["ФИЛЬМЫ", "CS2", "TF2", "DOTA 2", "ROBLOX", "MINECRAFT"]
SH = 60                     # высота киноплёнки
BOX = (70, SH + 34, W - 70, H - SH - 34)
REELS = (190, W - 190)
random.seed(11)


def layer():
    return Image.new("RGBA", (W, H), (0, 0, 0, 0))


# ================= СТАТИЧНАЯ ЧАСТЬ (рисуется один раз) =================
yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
dx, dy = (xx - W / 2) / (W / 2), (yy - H / 2) / (H / 2)
k = (1 - np.minimum(1.0, np.sqrt(dx * dx * 0.8 + dy * dy * 1.2))) ** 1.6
base = (8 + 52 * k).astype(np.uint8)
static = Image.fromarray(np.dstack([base, base, base, np.full_like(base, 255)]), "RGBA")


def add(img, lay):
    return Image.alpha_composite(img, lay)


beam = layer()
ImageDraw.Draw(beam).polygon(
    [(W / 2 - 40, 0), (W / 2 + 40, 0), (W / 2 + 560, H), (W / 2 - 560, H)], fill=(255, 255, 255, 26))
static = add(static, beam.filter(ImageFilter.GaussianBlur(40)))

dust = layer()
dd = ImageDraw.Draw(dust)
for _ in range(26):
    r = random.randint(8, 40)
    x, y = random.randint(0, W), random.randint(0, H)
    dd.ellipse((x - r, y - r, x + r, y + r), fill=(255, 255, 255, random.randint(8, 22)))
static = add(static, dust.filter(ImageFilter.GaussianBlur(7)))

frame = layer()
ImageDraw.Draw(frame).rounded_rectangle(BOX, 34, outline=(255, 255, 255, 200), width=6)
static = add(static, frame.filter(ImageFilter.GaussianBlur(14)))
frame = layer()
ImageDraw.Draw(frame).rounded_rectangle(BOX, 34, outline=(255, 255, 255, 255), width=2)
static = add(static, frame)


def spaced_width(text, font, sp):
    return sum(font.getlength(c) for c in text) + sp * (len(text) - 1)


def draw_spaced(draw, x, y, text, font, sp, **kw):
    for c in text:
        draw.text((x, y), c, font=font, **kw)
        x += font.getlength(c) + sp


def glow_text(img, text, font, sp, cy, stroke=0, halo=(150, 170, 160)):
    x = (W - spaced_width(text, font, sp)) / 2
    bb = font.getbbox("Ж")
    y = cy - (bb[1] + bb[3]) / 2
    for blur, alpha in zip((38, 16, 6), halo):
        L = layer()
        draw_spaced(ImageDraw.Draw(L), x, y, text, font, sp, fill=(255, 255, 255, alpha),
                    stroke_width=stroke + 3, stroke_fill=(255, 255, 255, alpha))
        img = add(img, L.filter(ImageFilter.GaussianBlur(blur)))
    L = layer()
    draw_spaced(ImageDraw.Draw(L), x, y, text, font, sp, fill=(255, 255, 255, 255),
                stroke_width=stroke, stroke_fill=(255, 255, 255, 255))
    return add(img, L)


static = glow_text(static, "СОЗДАТЬ", ImageFont.truetype(BOLD, 52, index=0), 30, 168)
static = glow_text(static, "КИНОТЕАТР", ImageFont.truetype(BLACK, 136, index=0), 12, 285, stroke=2)

# ---------- метки игр: считаем раскладку один раз ----------
CHIP_FONT = ImageFont.truetype(BOLD, 26, index=0)
CHIP_H, CHIP_PAD, CHIP_GAP, CHIP_CY = 50, 22, 16, 425
chip_w = [CHIP_FONT.getlength(g) + CHIP_PAD * 2 for g in GAMES]
cx0 = (W - (sum(chip_w) + CHIP_GAP * (len(GAMES) - 1))) / 2
CHIPS = []
for g, w in zip(GAMES, chip_w):
    CHIPS.append((g, (cx0, CHIP_CY - CHIP_H / 2, cx0 + w, CHIP_CY + CHIP_H / 2)))
    cx0 += w + CHIP_GAP
assert CHIPS[0][1][0] > REELS[0] + 80 and CHIPS[-1][1][2] < REELS[1] - 80, "метки налезают на бобины"

# Искры: (x, y, размер, фаза мерцания) — подальше от текста и меток
SPARKS = [(300, 150, 22, 0.0), (W - 300, 150, 22, 0.5), (330, 470, 14, 0.25), (W - 330, 470, 14, 0.75)]
while len(SPARKS) < 24:
    x, y = random.randint(110, W - 110), random.randint(SH + 50, H - SH - 50)
    if 250 < x < 1350 and 120 < y < 460:
        continue
    SPARKS.append((x, y, random.randint(5, 11), random.random()))


# ================= ДИНАМИЧНАЯ ЧАСТЬ (каждый кадр) =================
def reel(draw, cx, cy, r, angle, color):
    draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=color)
    hole = (14, 14, 14, 255)
    for i in range(5):
        a = math.radians(i * 72 - 90 + angle)
        hx, hy, hr = cx + math.cos(a) * r * 0.55, cy + math.sin(a) * r * 0.55, r * 0.22
        draw.ellipse((hx - hr, hy - hr, hx + hr, hy + hr), fill=hole)
    draw.ellipse((cx - r * .12, cy - r * .12, cx + r * .12, cy + r * .12), fill=hole)


def sparkle(draw, x, y, s, fill):
    draw.polygon([(x, y - s), (x + s * .2, y - s * .2), (x + s, y), (x + s * .2, y + s * .2),
                  (x, y + s), (x - s * .2, y + s * .2), (x - s, y), (x - s * .2, y - s * .2)], fill=fill)


def render(t: float) -> Image.Image:
    """t от 0 до 1 — позиция в петле."""
    img = static.copy()
    d = ImageDraw.Draw(img)

    # Плёнка едет вправо ровно на одно окошко за петлю -> шов не виден
    off = 54 * t
    for y0 in (0, H - SH):
        d.rectangle((0, y0, W, y0 + SH), fill=(4, 4, 4, 255))
        for x in range(-54 + 14, W + 54, 54):
            d.rounded_rectangle((x + off, y0 + 19, x + off + 28, y0 + 41), 6, fill=(70, 70, 70, 255))
    d.line((0, SH, W, SH), fill=(235, 235, 235, 255), width=3)
    d.line((0, H - SH, W, H - SH), fill=(235, 235, 235, 255), width=3)

    # Бобины и искры со свечением
    deco = layer()
    dc = ImageDraw.Draw(deco)
    for i, cx in enumerate(REELS):
        reel(dc, cx, 300, 62, (72 * t) * (1 if i == 0 else -1), (245, 245, 245, 255))
    for x, y, s, ph in SPARKS:
        a = 0.25 + 0.75 * (0.5 + 0.5 * math.sin(2 * math.pi * (t + ph)))
        sparkle(dc, x, y, s * (0.8 + 0.25 * a), (255, 255, 255, int(255 * a)))

    # Метки игр: подсветка бежит по очереди
    chips = layer()
    cd = ImageDraw.Draw(chips)
    glow = layer()
    gd = ImageDraw.Draw(glow)
    pos = t * len(GAMES)
    for j, (name, (x0, y0, x1, y1)) in enumerate(CHIPS):
        dist = min(abs(pos - j), len(GAMES) - abs(pos - j))
        w = max(0.0, 1 - dist) ** 2                     # 0 — обычная, 1 — подсвечена
        fill = int(255 * w)
        cd.rounded_rectangle((x0, y0, x1, y1), 25, fill=(255, 255, 255, fill),
                             outline=(255, 255, 255, 150 + int(105 * w)), width=2)
        tc = int(230 - 220 * w)
        tx = x0 + (x1 - x0 - CHIP_FONT.getlength(name)) / 2
        bb = CHIP_FONT.getbbox(name)
        cd.text((tx, CHIP_CY - (bb[1] + bb[3]) / 2), name, font=CHIP_FONT, fill=(tc, tc, tc, 255))
        if w > 0.05:
            gd.rounded_rectangle((x0, y0, x1, y1), 25, fill=(255, 255, 255, int(160 * w)))

    img = add(img, glow.filter(ImageFilter.GaussianBlur(16)))
    img = add(img, chips)
    img = add(img, deco.filter(ImageFilter.GaussianBlur(10)))
    img = add(img, deco)
    return img.convert("L").resize((OUT_W, OUT_H), Image.LANCZOS)


frames = [render(i / FRAMES) for i in range(FRAMES)]
frames[0].resize((OUT_W, OUT_H)).save("banner_preview.png")
frames[FRAMES // 2].save("banner_preview2.png")

# Сжатие: всё, что не изменилось с прошлого кадра, делаем прозрачным -> GIF в разы легче
GRAYS = 255                         # индексы 0..254 — серые, 255 — «прозрачно, оставь как было»
palette = []
for i in range(GRAYS):
    v = round(i * 255 / (GRAYS - 1))
    palette += [v, v, v]
palette += [0, 0, 0]


def to_index(img: Image.Image) -> np.ndarray:
    return np.round(np.asarray(img, dtype=np.float32) * (GRAYS - 1) / 255).astype(np.uint8)


idx = [to_index(f) for f in frames]
gif_frames = []
for i, a in enumerate(idx):
    a = a.copy()
    if i > 0:
        a[a == idx[i - 1]] = 255
    p = Image.fromarray(a, "P")
    p.putpalette(palette)
    gif_frames.append(p)

buf = io.BytesIO()
gif_frames[0].save(
    buf, "GIF", save_all=True, append_images=gif_frames[1:], duration=FRAME_MS, loop=0,
    transparency=255, disposal=1, optimize=False,
)
gif = buf.getvalue()

# Проверка: склеенная анимация совпадает с исходными кадрами
chk = Image.open(io.BytesIO(gif))
assert chk.n_frames == FRAMES, chk.n_frames
for i in (0, FRAMES - 1):
    chk.seek(i)
    got = np.asarray(chk.convert("L"), dtype=np.int16)
    assert np.abs(got - np.asarray(frames[i], dtype=np.int16)).max() <= 1, f"кадр {i} собрался неверно"

with open("banner.gif", "wb") as f:
    f.write(gif)

b64 = base64.b64encode(gif).decode()
lines = "\n".join(f'    "{b64[i:i + 110]}"' for i in range(0, len(b64), 110))
with open("banner_data.py", "w", encoding="utf-8") as f:
    f.write(
        '"""Анимированный баннер панели создания (встроен в код, чтобы не зависеть от папок на хостинге).\n'
        'Сгенерирован скриптом make_banner.py — руками не править."""\n'
        "import base64\nimport io\n\n"
        'BANNER_NAME = "banner.gif"\n\n'
        "_B64 = (\n" + lines + "\n)\n\n\n"
        "def banner_bytes() -> bytes:\n    return base64.b64decode(_B64)\n\n\n"
        "def banner_file(filename: str = BANNER_NAME):\n"
        "    import discord\n    return discord.File(io.BytesIO(banner_bytes()), filename=filename)\n"
    )
print(f"ok: {FRAMES} кадров, {len(gif) // 1024} KB")
