"""Рисует иконку GenStudio (диафрагма в кадре + искра) программно через Pillow.

Использование: python3 make_icon.py <выходная_папка>
Создаёт GenStudio.ico (16..256), GenStudio.png (512), а также
installer-header.bmp / installer-welcome.bmp для страниц NSIS.
"""
import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

S = 1024  # рабочее разрешение, потом уменьшаем


def lerp(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(len(a)))


def gradient(size, c1, c2):
    """Диагональный градиент c1 (верх-лево) -> c2 (низ-право)."""
    w, h = size
    small = Image.new("RGBA", (256, 256))
    px = small.load()
    for y in range(256):
        for x in range(256):
            t = (x + y) / 510.0
            px[x, y] = lerp(c1, c2, t)
    return small.resize((w, h), Image.BICUBIC)


def rounded_mask(size, radius):
    m = Image.new("L", (size, size), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, size - 1, size - 1), radius=radius, fill=255)
    return m


def spark(draw, cx, cy, r, fill):
    """Четырёхлучевая искра (вогнутая звезда)."""
    pts = []
    n = 64
    for i in range(n):
        a = 2 * math.pi * i / n
        # астроида: |cos|^3, |sin|^3 даёт острые лучи
        c, s = math.cos(a), math.sin(a)
        x = math.copysign(abs(c) ** 3, c)
        y = math.copysign(abs(s) ** 3, s)
        pts.append((cx + r * x, cy + r * y))
    draw.polygon(pts, fill=fill)


def draw_icon(detail=True):
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    # фон: скруглённый квадрат, глубокий индиго -> бирюза
    bg = gradient((S, S), (34, 24, 74, 255), (8, 120, 140, 255))
    img.paste(bg, (0, 0), rounded_mask(S, int(S * 0.22)))

    d = ImageDraw.Draw(img)
    cx, cy = S * 0.47, S * 0.53
    R = S * 0.33

    # рамка кадра (угловые скобки видоискателя)
    if detail:
        m = S * 0.12
        L = S * 0.16
        wline = int(S * 0.028)
        col = (255, 255, 255, 120)
        # правый верхний угол занят искрой — скобку там не рисуем
        for (x, y, dx, dy) in [(m, m, 1, 1), (m, S - m, 1, -1), (S - m, S - m, -1, -1)]:
            d.line([(x, y), (x + dx * L, y)], fill=col, width=wline)
            d.line([(x, y), (x, y + dy * L)], fill=col, width=wline)

    # кольцо объектива
    ring = int(S * 0.045)
    d.ellipse((cx - R, cy - R, cx + R, cy + R), outline=(255, 255, 255, 255), width=ring)

    # лепестки диафрагмы: 6 смещённых треугольников вокруг центрального отверстия
    blades = 6
    inner = R * 0.36
    outer = R - ring * 0.9
    shades = [(255, 196, 92, 255), (255, 150, 80, 255), (240, 98, 120, 255),
              (170, 92, 220, 255), (90, 140, 255, 255), (60, 200, 210, 255)]
    for i in range(blades):
        a0 = 2 * math.pi * i / blades - math.pi / 2
        a1 = a0 + 2 * math.pi / blades
        p_in0 = (cx + inner * math.cos(a0 + 0.55), cy + inner * math.sin(a0 + 0.55))
        p_out0 = (cx + outer * math.cos(a0), cy + outer * math.sin(a0))
        p_out1 = (cx + outer * math.cos(a1), cy + outer * math.sin(a1))
        p_in1 = (cx + inner * math.cos(a1 + 0.55), cy + inner * math.sin(a1 + 0.55))
        # дуга по внешнему краю для гладкости
        arc = [(cx + outer * math.cos(a0 + (a1 - a0) * k / 12), cy + outer * math.sin(a0 + (a1 - a0) * k / 12))
               for k in range(13)]
        d.polygon([p_in0] + arc + [p_in1], fill=shades[i])
        if detail:
            d.line([p_in0, p_out0], fill=(20, 16, 50, 160), width=int(S * 0.008))

    # центральное отверстие
    hole = inner * 0.98
    d.ellipse((cx - hole, cy - hole, cx + hole, cy + hole), fill=(18, 14, 44, 255))

    # искра: свечение + сама искра
    sx, sy, sr = S * 0.77, S * 0.24, S * 0.17
    glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((sx - sr * 0.8, sy - sr * 0.8, sx + sr * 0.8, sy + sr * 0.8), fill=(255, 240, 200, 150))
    glow = glow.filter(ImageFilter.GaussianBlur(S * 0.04))
    img = Image.alpha_composite(img, glow)
    d = ImageDraw.Draw(img)
    spark(d, sx, sy, sr, (255, 252, 240, 255))
    if detail:
        spark(d, S * 0.88, S * 0.40, S * 0.055, (255, 255, 255, 230))
    return img


def main():
    out = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
    out.mkdir(parents=True, exist_ok=True)
    big = draw_icon(detail=True)
    simple = draw_icon(detail=False)  # для 16..32 px — без мелких деталей

    sizes = [256, 128, 64, 48, 40, 32, 24, 20, 16]
    frames = []
    for s in sizes:
        src = big if s >= 40 else simple
        frames.append(src.resize((s, s), Image.LANCZOS))
    # bitmap_format="bmp": классические несжатые кадры — их понимают и NSIS, и rc-компиляторы,
    # и старые оболочки; 256 px тоже BMP (≈260 КБ) ради максимальной совместимости
    frames[0].save(out / "GenStudio.ico", format="ICO", sizes=[(s, s) for s in sizes],
                   append_images=frames[1:], bitmap_format="bmp")
    big.resize((512, 512), Image.LANCZOS).save(out / "GenStudio.png")

    # картинки для мастера NSIS (BMP 24 бит)
    # header 150x57, welcome/finish 164x314
    hdr = Image.new("RGB", (150, 57), (255, 255, 255))
    ic = big.resize((48, 48), Image.LANCZOS)
    hdr.paste(ic, (150 - 48 - 6, 4), ic)
    hdr.save(out / "installer-header.bmp")

    wel = gradient((164, 314), (34, 24, 74, 255), (8, 120, 140, 255)).convert("RGB")
    ic = big.resize((120, 120), Image.LANCZOS)
    wel.paste(ic, (22, 60), ic)
    wel.save(out / "installer-welcome.bmp")
    print("icon written to", out)


if __name__ == "__main__":
    main()
