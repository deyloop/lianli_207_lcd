"""Basalt mode: renders a Basalt server's live state (see lcd_driver.basalt) as the LCD overlay.

The layout follows Basalt's own web page: decode and prefill rates with 60 s charts, the expert map,
the running or last request, the card and RAM split, and the running totals. Colours are the web
page's palette (basalt greys, ember for activity, glass for KV, olivine for idle).
"""

import io
import logging
import math
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from lcd_driver import theme as themes
from lcd_driver.basalt import Snapshot

log = logging.getLogger("lcd_driver")

CANVAS_W, CANVAS_H = 1472, 720   # drawn landscape, rotated to the panel's portrait at the end
PAD = 28
GUTTER = 14
MAX_PNG_BYTES = 512000           # the panel's limit for one image payload

Rgb = tuple[int, int, int]
T_VRAM: Rgb = (194, 202, 208)   # expert tiers keep Basalt's own colours in every theme
T_PEER: Rgb = (154, 134, 224)
T_CPU: Rgb = (94, 106, 117)


@dataclass
class Palette:
    """The theme-dependent colours; apply_palette() fills it from the current theme."""
    fg: Rgb = (233, 236, 238)
    fg_2: Rgb = (167, 176, 184)
    fg_3: Rgb = (126, 137, 147)
    track: Rgb = (30, 37, 43)
    ember: Rgb = (242, 102, 43)       # activity: decode, live values
    ember_hot: Rgb = (255, 181, 71)   # the title word
    glass: Rgb = (110, 156, 201)      # prefill, KV
    olivine: Rgb = (163, 184, 75)     # idle
    sulfur: Rgb = (233, 195, 65)      # loading, SSD
    garnet: Rgb = (217, 58, 91)
    states: dict[str, Rgb] = field(default_factory=dict[str, Rgb])

    def tier(self, tier: int) -> Rgb:
        return {0: T_VRAM, 1: T_PEER, 2: T_CPU, 3: self.sulfur}.get(tier, T_CPU)


C = Palette()


# ─────────────────────────────────────────────
#  SNAPSHOT ACCESS (the snapshot is untyped JSON)
# ─────────────────────────────────────────────
def dig(obj: Any, *path: str | int) -> Any:
    """Follow keys/indexes into nested JSON, returning None where any step is missing."""
    cur: Any = obj
    for step in path:
        if isinstance(step, int):
            if not isinstance(cur, list) or not -len(cur) <= step < len(cur):  # pyright: ignore[reportUnknownArgumentType]
                return None
            cur = cur[step]
        else:
            if not isinstance(cur, dict):
                return None
            cur = cur.get(step)  # pyright: ignore[reportUnknownMemberType]
    return cur


def num(obj: Any, *path: str | int) -> float | None:
    value = dig(obj, *path)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def text(obj: Any, *path: str | int) -> str | None:
    value = dig(obj, *path)
    return value if isinstance(value, str) else None


def model_ids(snap: Snapshot) -> list[str]:
    models = dig(snap, "models")
    if not isinstance(models, list):
        return []
    return [mid for m in models if isinstance(mid := dig(m, "id"), str)]  # pyright: ignore[reportUnknownVariableType]


def series(obj: Any, *path: str | int) -> list[float]:
    value = dig(obj, *path)
    if not isinstance(value, list):
        return []
    return [float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0
            for v in value]  # pyright: ignore[reportUnknownVariableType]


# ─────────────────────────────────────────────
#  FORMATTING
# ─────────────────────────────────────────────
def fmt_tokens(n: float | None) -> str:
    if n is None:
        return "-"
    if n >= 1e9:
        return f"{n / 1e9:.2f}B"
    if n >= 1e6:
        return f"{n / 1e6:.1f}M"
    if n >= 1e4:
        return f"{n / 1e3:.0f}K"
    if n >= 1e3:
        return f"{n / 1e3:.1f}K"
    return f"{n:.0f}"


def fmt_rate(n: float | None) -> str:
    if n is None or n <= 0:
        return "-"
    return f"{n:,.0f}" if n >= 100 else f"{n:.1f}"


def fmt_gib(n_bytes: float | None) -> str:
    return "-" if n_bytes is None else f"{n_bytes / 2**30:.1f}"


# ─────────────────────────────────────────────
#  DRAWING
# ─────────────────────────────────────────────
def apply_palette(t: themes.Theme) -> None:
    """Fill the palette from a theme (classic keeps Basalt's own web palette)."""
    src = themes.BASALT if t.name == "classic" else t
    C.fg, C.fg_2, C.fg_3, C.track = src.fg, src.fg_2, src.fg_3, src.track
    C.ember, C.ember_hot, C.glass = src.hot, src.title, src.cool
    C.olivine, C.sulfur, C.garnet = src.ok, src.warn, src.bad
    C.states = {"generating": C.ember, "reading": C.glass, "idle": C.olivine,
                "loading": C.sulfur, "unloaded": C.fg_3, "swapping": C.sulfur}


class Painter:
    """Small drawing helpers sharing one canvas, theme and font set."""

    def __init__(self, img: Image.Image, t: themes.Theme) -> None:
        self.draw: ImageDraw.ImageDraw = ImageDraw.Draw(img)
        self.theme: themes.Theme = t
        classic = t.name == "classic"
        self.huge = themes.font(t.mono_bold, 66 if classic else 72)
        self.large = themes.font(t.sans_bold, 44 if classic else 48)
        self.medium = themes.font(t.sans, 28)
        self.medium_bold = themes.font(t.mono_bold, 28)
        self.small = themes.font(t.sans, 22 if classic else 24)
        self.tiny = themes.font(t.sans, 18 if classic else 19)

    def card(self, x: int, y: int, w: int, h: int, alpha: int = 165) -> None:
        t = self.theme
        if t.name == "classic":
            self.draw.rounded_rectangle([x, y, x + w, y + h], radius=14, fill=(9, 11, 13, alpha))
            return
        self.draw.rounded_rectangle([x, y, x + w, y + h], radius=t.radius, fill=t.card,
                                    outline=t.card_edge if t.card_edge[3] else None, width=1)

    def width(self, s: str, font: ImageFont.FreeTypeFont | ImageFont.ImageFont) -> int:
        box = self.draw.textbbox((0, 0), s, font=font)
        return int(box[2] - box[0])

    def label(self, x: int, y: int, s: str, color: Rgb = C.fg_3) -> None:
        self.draw.text((x, y), s.upper(), font=self.tiny, fill=(*color, 230))

    def write(self, x: int, y: int, s: str, font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
              color: Rgb = C.fg, alpha: int = 245) -> None:
        self.draw.text((x, y), s, font=font, fill=(*color, alpha))

    def write_right(self, right: int, y: int, s: str,
                    font: ImageFont.FreeTypeFont | ImageFont.ImageFont, color: Rgb = C.fg) -> None:
        self.write(right - self.width(s, font), y, s, font, color)

    def pill(self, x: int, y: int, s: str, color: Rgb) -> int:
        w = self.width(s, self.small) + 28
        self.draw.rounded_rectangle([x, y, x + w, y + 36], radius=18, fill=(*color, 60),
                                    outline=(*color, 230), width=2)
        self.write(x + 14, y + 5, s, self.small, color)
        return x + w

    def sparkline(self, x: int, y: int, w: int, h: int, values: list[float], color: Rgb) -> None:
        self.draw.rounded_rectangle([x, y, x + w, y + h], radius=8, fill=(*C.track, 140))
        top = max(values) if values else 0.0
        if top <= 0 or len(values) < 2:
            return
        step = w / (len(values) - 1)
        pts = [(x + i * step, y + h - 4 - (v / top) * (h - 10)) for i, v in enumerate(values)]
        self.draw.polygon([(x, y + h), *pts, (x + w, y + h)], fill=(*color, 55))
        self.draw.line(pts, fill=(*color, 235), width=3)

    def stacked_bar(self, x: int, y: int, w: int, h: int, total: float,
                    parts: list[tuple[float, Rgb]]) -> None:
        self.draw.rounded_rectangle([x, y, x + w, y + h], radius=8, fill=(*C.track, 200))
        if total <= 0:
            return
        cx = float(x)
        for value, color in parts:
            seg = w * max(value, 0.0) / total
            if seg >= 1:
                self.draw.rectangle([cx, y, min(cx + seg, x + w), y + h], fill=(*color, 225))
            cx += seg

    def swatch_legend(self, x: int, y: int, items: list[tuple[str, Rgb]]) -> None:
        for name, color in items:
            self.draw.rectangle([x, y + 4, x + 12, y + 16], fill=(*color, 230))
            self.write(x + 18, y, name, self.tiny, C.fg_2)
            x += 18 + self.width(name, self.tiny) + 22


# ─────────────────────────────────────────────
#  SECTIONS
# ─────────────────────────────────────────────
def draw_title(p: Painter, snap: Snapshot, y: int, h: int) -> None:
    p.card(PAD, y, CANVAS_W - 2 * PAD, h, alpha=190)
    p.write(PAD + 18, y + 8, "basalt", p.large, C.ember_hot)
    state = text(snap, "live", "state") or "unknown"
    model = "no model" if state == "unloaded" else (text(snap, "engine", "model") or "-")
    x = PAD + 18 + p.width("basalt", p.large) + 24
    p.write(x, y + 20, model, p.medium_bold, C.fg_3 if state == "unloaded" else C.fg)
    load_pct = num(snap, "live", "load", "percent")
    shown = f"{state} {load_pct:.0f}%" if state == "loading" and load_pct is not None else state
    x += p.width(model, p.medium_bold) + 22
    p.pill(x, y + 17, shown, C.states.get(state, C.fg_2))
    clock = datetime.now().strftime("%H:%M:%S")
    p.write_right(CANVAS_W - PAD - 18, y + 20, clock, p.medium, C.fg_2)


def draw_rate_card(p: Painter, x: int, y: int, w: int, h: int, title: str, live: float | None,
                   last: float | None, best: float | None, hist: list[float], color: Rgb) -> None:
    p.card(x, y, w, h)
    p.label(x + 18, y + 12, title)
    value, tag = (live, "live") if live else (last, "last")
    p.write(x + 18, y + 36, fmt_rate(value), p.huge, color if live else C.fg)
    p.write_right(x + w - 18, y + 14, tag, p.tiny, color if live else C.fg_3)
    p.write(x + 18, y + 112, f"tok/s   best {fmt_rate(best)}", p.small, C.fg_2)
    p.sparkline(x + 18, y + 148, w - 36, h - 166, hist, color)


def draw_rates(p: Painter, snap: Snapshot, x: int, y: int, w: int, h: int) -> None:
    half = (w - GUTTER) // 2
    last_req: Any = dig(snap, "requests", 0)
    draw_rate_card(p, x, y, half, h, "decode",
                   live=num(snap, "live", "tok_s"),
                   last=num(last_req, "decode_tok_s"),
                   best=num(snap, "best", "decode", "tok_s"),
                   hist=series(snap, "history", "tok_s"), color=C.ember)
    read_tokens = num(last_req, "prompt_tokens") or 0.0
    reused = num(last_req, "reused") or 0.0
    prompt_ms = num(last_req, "prompt_ms") or 0.0
    last_prefill = (read_tokens - reused) / (prompt_ms / 1000) if prompt_ms > 0 else None
    live_prefill = (num(snap, "live", "prefill_tok_s_mean")
                    if text(snap, "live", "state") == "reading" else None)
    draw_rate_card(p, x + half + GUTTER, y, w - half - GUTTER, h, "prefill",
                   live=live_prefill, last=last_prefill,
                   best=num(snap, "best", "prefill", "tok_s"),
                   hist=series(snap, "history", "prefill_tok_s_mean"), color=C.glass)


def draw_experts(p: Painter, snap: Snapshot, x: int, y: int, w: int, h: int) -> None:
    p.card(x, y, w, h)
    p.label(x + 18, y + 12, "experts")
    total = num(snap, "experts_map", "total") or num(snap, "engine", "expert_total")
    on_card = num(snap, "engine", "expert_slots")
    if total and on_card is not None:
        share = min(on_card / total, 1.0) * 100
        p.write_right(x + w - 18, y + 10, f"{fmt_tokens(on_card)} of {fmt_tokens(total)} on card"
                      f"  ({share:.0f}%)", p.small, C.fg_2)
    tiers = series(snap, "experts_map", "tier")
    recent = series(snap, "experts_map", "recent")
    routed = series(snap, "experts_map", "routed")
    area_x, area_y, area_w, area_h = x + 18, y + 44, w - 36, h - 84
    if not tiers:
        unloaded = text(snap, "live", "state") == "unloaded"
        p.write(area_x, area_y + 12, "no model loaded" if unloaded else "no expert map",
                p.medium, C.fg_3)
        if unloaded:
            p.write(area_x, area_y + 60, "the next request loads one of:", p.small, C.fg_3)
            my = area_y + 94
            for model_id in model_ids(snap)[:4]:
                p.write(area_x + 24, my, f"· {model_id}", p.small, C.fg_2)
                my += 28
        return
    draw_expert_grid(p, area_x, area_y, area_w, area_h, tiers, recent, routed)
    p.swatch_legend(x + 18, y + h - 30, [("VRAM", T_VRAM), ("peer", T_PEER), ("CPU/RAM", T_CPU),
                                         ("SSD", C.sulfur), ("off-GPU now", C.ember)])


def draw_expert_grid(p: Painter, x: int, y: int, w: int, h: int, tiers: list[float],
                     recent: list[float], routed: list[float]) -> None:
    n = len(tiers)
    cols = max(1, round(math.sqrt(n * w / h)))
    rows = math.ceil(n / cols)
    cell_w, cell_h = w / cols, h / rows
    peak = max(recent) if recent else 0.0
    for i, tier in enumerate(tiers):
        cx = x + (i % cols) * cell_w
        cy = y + (i // cols) * cell_h
        heat = (recent[i] / peak) if peak > 0 and i < len(recent) else 0.0
        alpha = int(70 + 185 * min(heat, 1.0) ** 0.5)
        color = C.tier(int(tier))
        box = [cx + 1, cy + 1, cx + cell_w - 2, cy + cell_h - 2]
        p.draw.rectangle(box, fill=(*color, alpha))
        if int(tier) != 0 and i < len(routed) and routed[i] > 0:
            p.draw.rectangle(box, outline=(*C.ember, 255), width=2)


def draw_request(p: Painter, snap: Snapshot, x: int, y: int, w: int, h: int) -> None:
    p.card(x, y, w, h)
    state = text(snap, "live", "state")
    running = state in ("reading", "generating")
    last: Any = dig(snap, "requests", 0)
    p.label(x + 18, y + 12, "this request" if running else "last request")
    if running:
        phase = text(snap, "live", "phase") or state or ""
        elapsed = num(snap, "live", "elapsed_s")
        p.write_right(x + w - 18, y + 10,
                      f"{phase}  {elapsed:.0f}s" if elapsed is not None else phase, p.small, C.ember)
        rows = [("prompt", fmt_tokens(num(snap, "live", "prompt_tokens"))),
                ("generated", fmt_tokens(num(snap, "live", "generated"))),
                ("decode", f"{fmt_rate(num(snap, 'live', 'tok_s'))} tok/s")]
    elif last is not None:
        prompt = num(last, "prompt_tokens") or 0.0
        reused = num(last, "reused") or 0.0
        cached = f"{reused / prompt * 100:.0f}%" if prompt > 0 else "-"
        offered = num(last, "drafts_offered") or 0.0
        accepted = num(last, "drafts_accepted") or 0.0
        drafts = f"{accepted / offered * 100:.0f}%" if offered > 0 else "-"
        hit = num(last, "hit_rate")
        ttft = num(last, "ttft_s")
        rows = [("prompt", f"{fmt_tokens(prompt)}  ({cached} cached)"),
                ("output", fmt_tokens(num(last, "output_tokens"))),
                ("first token", f"{ttft:.1f} s" if ttft is not None else "-"),
                ("experts", (f"{hit * 100:.1f}% on card" if hit is not None else "-")
                 + f"  ·  drafts kept {drafts}")]
    else:
        rows = [("", "no requests yet")]
    ry = y + 40
    for name, value in rows[:4]:
        p.write(x + 18, ry, name, p.small, C.fg_3)
        p.write(x + 210, ry, value, p.small)
        ry += 28
    ctx_used = num(snap, "slots", 0, "ctx_used")
    n_ctx = num(snap, "slots", 0, "n_ctx") or num(snap, "engine", "max_context")
    if ctx_used is not None and n_ctx:
        bar_y = y + h - 30
        p.write(x + 18, bar_y - 4, "context", p.tiny, C.fg_3)
        p.stacked_bar(x + 120, bar_y, w - 138 - 150, 16, n_ctx, [(ctx_used, C.glass)])
        p.write_right(x + w - 18, bar_y - 4, f"{fmt_tokens(ctx_used)} / {fmt_tokens(n_ctx)}",
                      p.tiny, C.fg_2)


def draw_hardware(p: Painter, snap: Snapshot, x: int, y: int, w: int, h: int) -> None:
    p.card(x, y, w, h)
    util = num(snap, "hardware", "gpus", 0, "util") or 0.0
    power = num(snap, "hardware", "gpus", 0, "power") or 0.0
    temp = num(snap, "hardware", "gpus", 0, "temp") or 0.0
    cpu = num(snap, "hardware", "cpu") or 0.0
    p.label(x + 18, y + 12, "hardware")
    p.write_right(x + w - 18, y + 10,
                  f"GPU {util:.0f}%  {power:.0f} W  {temp:.0f} °C    CPU {cpu:.0f}%", p.small, C.fg_2)
    bar_x, bar_w = x + 18, w - 36
    vram_total = num(snap, "hardware", "gpus", 0, "mem_total") or 0.0
    vram_used = num(snap, "hardware", "gpus", 0, "mem_used") or 0.0
    vram: list[tuple[float, Rgb]] = [
        (num(snap, "hardware", "gpus", 0, "vram_parts", "experts") or 0.0, T_VRAM),
        (num(snap, "hardware", "gpus", 0, "vram_parts", "kv") or 0.0, C.glass),
        (num(snap, "hardware", "gpus", 0, "vram_parts", "other") or 0.0, C.fg_3),
    ]
    if sum(v for v, _ in vram) <= 0:
        vram = [(vram_used, C.fg_3)]
    p.write(bar_x, y + 46, "VRAM", p.small, C.fg_2)
    p.write_right(x + w - 18, y + 46, f"{fmt_gib(vram_used)} / {fmt_gib(vram_total)} GiB",
                  p.small, C.fg_2)
    p.stacked_bar(bar_x, y + 76, bar_w, 22, vram_total, vram)
    ram_total = num(snap, "hardware", "ram_total") or 0.0
    ram: list[tuple[float, Rgb]] = [
        (num(snap, "hardware", "ram_parts", "experts") or 0.0, T_CPU),
        (num(snap, "hardware", "ram_parts", "other") or 0.0, C.fg_3),
        (num(snap, "hardware", "ram_parts", "page_cache") or 0.0, C.track),
    ]
    p.write(bar_x, y + 108, "RAM", p.small, C.fg_2)
    p.write_right(x + w - 18, y + 108, f"{fmt_gib(num(snap, 'hardware', 'ram_used'))} / "
                  f"{fmt_gib(ram_total)} GiB", p.small, C.fg_2)
    p.stacked_bar(bar_x, y + 138, bar_w, 22, ram_total, ram)
    p.swatch_legend(bar_x, y + h - 26, [("experts", T_VRAM), ("KV", C.glass), ("RAM experts", T_CPU),
                                        ("other", C.fg_3)])


def draw_totals(p: Painter, snap: Snapshot, y: int, h: int) -> None:
    p.card(PAD, y, CANVAS_W - 2 * PAD, h)
    prompt = num(snap, "totals", "prompt") or 0.0
    reused = num(snap, "totals", "reused") or 0.0
    cost = num(snap, "totals", "cost_usd")
    disk_files = num(snap, "conversation", "disk_files")
    disk_bytes = num(snap, "conversation", "disk_bytes")
    cells = [
        ("requests", fmt_tokens(num(snap, "totals", "requests"))),
        ("prompt", f"{fmt_tokens(prompt)} ({reused / prompt * 100:.0f}% cached)" if prompt else "-"),
        ("output", fmt_tokens(num(snap, "totals", "written"))),
        ("energy cost", f"${cost:.4f}" if cost is not None else "-"),
        ("saved chats", f"{disk_files:.0f} · {fmt_gib(disk_bytes)} GiB"
         if disk_files is not None else "-"),
    ]
    widths = [160, 370, 160, 220, 0]
    cx = PAD + 18
    for (name, value), cw in zip(cells, widths):
        p.label(cx, y + 14, name)
        p.write(cx, y + 42, value, p.medium_bold)
        cx += cw
    # Basalt keeps totals per model: say whose these are.
    owner = text(snap, "engine", "model")
    if owner:
        right = CANVAS_W - PAD - 18
        p.write_right(right, y + 14, "TOTALS FOR", p.tiny, C.fg_3)
        p.write_right(right, y + 46, owner, p.small, C.fg_2)


# ─────────────────────────────────────────────
#  ENTRY POINT
# ─────────────────────────────────────────────
def create_basalt_png(snap: Snapshot) -> bytes:
    """Render the Basalt overlay as a portrait PNG for the panel's PNG layer."""
    t = themes.current()
    apply_palette(t)
    img = Image.new("RGBA", (CANVAS_W, CANVAS_H), color=(0, 0, 0, 0))
    p = Painter(img, t)

    col1_x, col1_w = PAD, 690
    col2_x = col1_x + col1_w + GUTTER
    col2_w = CANVAS_W - col2_x - PAD
    title_y, title_h = PAD, 70
    row_a_y, row_a_h = title_y + title_h + GUTTER, 262
    row_b_y, row_b_h = row_a_y + row_a_h + GUTTER, 190
    totals_y = row_b_y + row_b_h + GUTTER
    totals_h = CANVAS_H - PAD - totals_y

    draw_title(p, snap, title_y, title_h)
    draw_rates(p, snap, col1_x, row_a_y, col1_w, row_a_h)
    draw_experts(p, snap, col2_x, row_a_y, col2_w, row_a_h)
    draw_request(p, snap, col1_x, row_b_y, col1_w, row_b_h)
    draw_hardware(p, snap, col2_x, row_b_y, col2_w, row_b_h)
    draw_totals(p, snap, totals_y, totals_h)

    img = img.rotate(-90, expand=True)
    png = encode_png(img)
    if len(png) > MAX_PNG_BYTES:
        # A busy frame (dense expert map, full charts) can outgrow the limit: fall back to a palette PNG.
        png = encode_png(img.quantize(colors=256, method=Image.Quantize.FASTOCTREE))
        log.debug(f"Basalt PNG quantized to {len(png)} bytes")
    log.debug(f"Basalt PNG rendered: {len(png)} bytes")
    return png


def encode_png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=False)
    return buf.getvalue()
