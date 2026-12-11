"""Themes: palette, fonts and a generated background for both overlays.

Pick one with the LCD_THEME environment variable (classic, basalt, aurora, dusk). `classic` keeps the
original look and uses the background image given on the command line; the others draw their own
background at start, so no image file is needed.
"""

import math
import os
import random
from collections.abc import Callable
from dataclasses import dataclass

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

Rgb = tuple[int, int, int]
Font = ImageFont.FreeTypeFont | ImageFont.ImageFont

BG_W, BG_H = 1472, 720          # backgrounds are drawn landscape, like the overlays
DEJAVU = "/usr/share/fonts/truetype/dejavu"
FIRA = "/usr/share/fonts/opentype/fira"


@dataclass(frozen=True)
class Theme:
    name: str
    card: tuple[int, int, int, int]      # card fill (RGBA)
    card_edge: tuple[int, int, int, int]  # 1 px card outline (RGBA), alpha 0 for none
    fg: Rgb                              # values
    fg_2: Rgb                            # secondary text
    fg_3: Rgb                            # labels
    track: Rgb                           # empty bar / chart track
    title: Rgb                           # the big title word
    hot: Rgb                             # activity: CPU, decode
    cool: Rgb                            # second series: GPU, prefill, KV
    third: Rgb                           # third series: RAM, VRAM
    ok: Rgb
    warn: Rgb
    bad: Rgb
    sans: str                            # font files: labels and text
    sans_bold: str
    mono: str                            # numbers
    mono_bold: str
    background: Callable[[], Image.Image] | None  # None: use the image from the command line
    radius: int = 14


def font(path: str, size: int) -> Font:
    """Load a font file, falling back to DejaVu Sans Mono, then to PIL's default."""
    for candidate in (path, f"{DEJAVU}/DejaVuSansMono.ttf"):
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    return ImageFont.load_default()


# ─────────────────────────────────────────────
#  BACKGROUNDS
# ─────────────────────────────────────────────
def vertical_gradient(top: Rgb, bottom: Rgb) -> Image.Image:
    img = Image.new("RGB", (BG_W, BG_H))
    draw = ImageDraw.Draw(img)
    for y in range(BG_H):
        t = y / (BG_H - 1)
        draw.line([(0, y), (BG_W, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(top, bottom)))
    return img


def _add(a: Image.Image, b: Image.Image) -> Image.Image:
    """Additive blend (light on top of an image)."""
    return ImageChops.add(a, b)


def basalt_background() -> Image.Image:
    """Hexagonal basalt columns seen from above, lit from the top, with an ember glow."""
    rng = random.Random(207)
    img = vertical_gradient((20, 24, 29), (9, 11, 13))
    draw = ImageDraw.Draw(img)
    size = 46                                   # hexagon radius
    w, h = math.sqrt(3) * size, 1.5 * size
    for row in range(-1, int(BG_H / h) + 2):
        for col in range(-1, int(BG_W / w) + 2):
            cx = col * w + (w / 2 if row % 2 else 0)
            cy = row * h
            light = 1.0 - cy / BG_H * 0.55
            shade = int((22 + rng.randint(-6, 9)) * light)
            pts = [(cx + (size - 3) * math.cos(math.radians(60 * k + 30)),
                    cy + (size - 3) * math.sin(math.radians(60 * k + 30))) for k in range(6)]
            draw.polygon(pts, fill=(shade, shade + 3, shade + 6), outline=(8, 10, 12))
            draw.line(pts[3:6], fill=(shade + 14, shade + 17, shade + 21), width=2)  # top-lit rim
    img = _add(img, _blob((180, 760), 420, (150, 52, 18)))
    img = _add(img, _blob((1380, 820), 300, (110, 40, 14)))
    return img


def aurora_background() -> Image.Image:
    """Deep night sky with soft teal and violet aurora ribbons and a few stars."""
    rng = random.Random(42)
    img = vertical_gradient((6, 10, 26), (4, 18, 30))
    draw = ImageDraw.Draw(img)
    for _ in range(140):
        x, y = rng.randrange(BG_W), rng.randrange(int(BG_H * 0.7))
        v = rng.randint(90, 200)
        draw.point((x, y), fill=(v, v, v + 20))
    ribbons = Image.new("RGB", (BG_W, BG_H), (0, 0, 0))
    rdraw = ImageDraw.Draw(ribbons)
    for color, phase, base in (((14, 120, 105), 0.0, 250), ((80, 50, 150), 1.7, 330),
                               ((20, 85, 145), 3.1, 200)):
        pts = [(x, base + 70 * math.sin(x / 210 + phase) + 30 * math.sin(x / 67 + phase * 2))
               for x in range(-40, BG_W + 40, 16)]
        rdraw.line(pts, fill=color, width=70)
    ribbons = ribbons.filter(ImageFilter.GaussianBlur(38))
    return _add(img, ribbons)


def dusk_background() -> Image.Image:
    """Synthwave dusk: purple-to-coral sky, a striped sun and a perspective grid floor."""
    img = vertical_gradient((24, 10, 48), (120, 40, 90))
    draw = ImageDraw.Draw(img)
    horizon = int(BG_H * 0.62)
    sun_r, sun_x, sun_y = 170, BG_W // 2, horizon - 40
    sun = Image.new("L", (BG_W, BG_H), 0)
    sun_draw = ImageDraw.Draw(sun)
    sun_draw.ellipse([sun_x - sun_r, sun_y - sun_r, sun_x + sun_r, sun_y + sun_r], fill=255)
    for i, gap in enumerate(range(sun_y + 10, sun_y + sun_r, 22)):   # stripes cut out of the sun
        sun_draw.rectangle([sun_x - sun_r, gap, sun_x + sun_r, gap + 4 + i], fill=0)
    sun_color = vertical_gradient((255, 214, 102), (255, 84, 120))
    img.paste(sun_color, (0, 0), sun)
    draw.rectangle([0, horizon, BG_W, BG_H], fill=(18, 6, 36))
    for k in range(1, 14):                       # horizontal grid lines, closer near the horizon
        y = horizon + int((BG_H - horizon) * (k / 13) ** 2)
        draw.line([(0, y), (BG_W, y)], fill=(230, 60, 170), width=2)
    for k in range(-18, 19):                     # lines converging on the vanishing point
        draw.line([(sun_x, horizon), (sun_x + k * 140, BG_H)], fill=(230, 60, 170), width=2)
    img = _add(img, _blob((sun_x, horizon), 380, (90, 20, 60)))
    return img


def _blob(center: tuple[int, int], radius: int, color: Rgb) -> Image.Image:
    layer = Image.new("RGB", (BG_W, BG_H), (0, 0, 0))
    cx, cy = center
    ImageDraw.Draw(layer).ellipse([cx - radius, cy - radius, cx + radius, cy + radius], fill=color)
    return layer.filter(ImageFilter.GaussianBlur(radius // 2))


# ─────────────────────────────────────────────
#  THEMES
# ─────────────────────────────────────────────
CLASSIC = Theme(
    name="classic", card=(10, 10, 10, 150), card_edge=(0, 0, 0, 0),
    fg=(255, 255, 255), fg_2=(180, 180, 180), fg_3=(150, 150, 150), track=(40, 40, 40),
    title=(255, 255, 255), hot=(0, 180, 255), cool=(255, 140, 0), third=(160, 80, 255),
    ok=(0, 210, 110), warn=(255, 200, 0), bad=(255, 70, 70),
    sans=f"{DEJAVU}/DejaVuSansMono.ttf", sans_bold=f"{DEJAVU}/DejaVuSansMono-Bold.ttf",
    mono=f"{DEJAVU}/DejaVuSansMono.ttf", mono_bold=f"{DEJAVU}/DejaVuSansMono-Bold.ttf",
    background=None,
)

BASALT = Theme(
    name="basalt", card=(9, 11, 13, 190), card_edge=(255, 255, 255, 22),
    fg=(233, 236, 238), fg_2=(167, 176, 184), fg_3=(126, 137, 147), track=(30, 37, 43),
    title=(255, 181, 71), hot=(242, 102, 43), cool=(110, 156, 201), third=(163, 184, 75),
    ok=(163, 184, 75), warn=(233, 195, 65), bad=(217, 58, 91),
    sans=f"{FIRA}/FiraSans-Medium.otf", sans_bold=f"{FIRA}/FiraSans-SemiBold.otf",
    mono=f"{FIRA}/FiraMono-Regular.otf", mono_bold=f"{FIRA}/FiraMono-Bold.otf",
    background=basalt_background, radius=18,
)

AURORA = Theme(
    name="aurora", card=(6, 12, 24, 175), card_edge=(140, 220, 255, 30),
    fg=(232, 244, 250), fg_2=(160, 190, 205), fg_3=(110, 145, 165), track=(22, 36, 52),
    title=(94, 234, 212), hot=(45, 212, 191), cool=(139, 92, 246), third=(96, 165, 250),
    ok=(52, 211, 153), warn=(251, 191, 36), bad=(248, 113, 113),
    sans=f"{FIRA}/FiraSans-Medium.otf", sans_bold=f"{FIRA}/FiraSans-SemiBold.otf",
    mono=f"{FIRA}/FiraMono-Regular.otf", mono_bold=f"{FIRA}/FiraMono-Bold.otf",
    background=aurora_background, radius=18,
)

DUSK = Theme(
    name="dusk", card=(20, 8, 34, 185), card_edge=(255, 120, 200, 40),
    fg=(255, 240, 248), fg_2=(220, 180, 210), fg_3=(170, 130, 170), track=(50, 22, 66),
    title=(255, 214, 102), hot=(255, 92, 170), cool=(56, 220, 250), third=(255, 170, 70),
    ok=(110, 240, 170), warn=(255, 214, 102), bad=(255, 84, 112),
    sans=f"{FIRA}/FiraSans-Medium.otf", sans_bold=f"{FIRA}/FiraSans-SemiBold.otf",
    mono=f"{FIRA}/FiraMono-Regular.otf", mono_bold=f"{FIRA}/FiraMono-Bold.otf",
    background=dusk_background, radius=18,
)

THEMES: dict[str, Theme] = {t.name: t for t in (CLASSIC, BASALT, AURORA, DUSK)}


def current() -> Theme:
    """The theme LCD_THEME names; classic when unset or unknown."""
    return THEMES.get(os.environ.get("LCD_THEME", "classic").strip().lower(), CLASSIC)
