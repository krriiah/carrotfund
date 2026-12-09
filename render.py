"""Terminal-style images for the leaderboard, status and strategy list.

Black background, amber headers, green/red numbers, JetBrains Mono (bundled in fonts/, SIL OFL).
"""
import io
import os

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
BG, AMBER, TEXT, DIM, RULE = (8, 8, 6), (255, 176, 0), (220, 220, 210), (110, 110, 100), (40, 38, 30)
GREEN, RED, BAR_G, BAR_R, LIVE_BG = (0, 230, 118), (255, 82, 82), (0, 170, 90), (200, 60, 60), (40, 30, 0)
S = 2           # render at 2x for sharpness
PAD = 16
WIDTH = 600     # every image gets the same width, so Discord shows their text at the same size


def _font(bold=False, size=13):
    path = os.path.join(HERE, "fonts", "JetBrainsMono-Bold.ttf" if bold else "JetBrainsMono-Regular.ttf")
    try:
        return ImageFont.truetype(path, size * S)
    except OSError:
        return ImageFont.load_default(size=size * S)


F, FB = _font(), _font(True)
F_SMALL = _font(size=11)


def pct(x):
    return "--" if x is None else f"{x:+.1f}%"


def color(x):
    return DIM if x is None or abs(x) < 0.05 else (GREEN if x > 0 else RED)


class Canvas:
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.img = Image.new("RGB", (int(w * S), int(h * S)), BG)
        self.d = ImageDraw.Draw(self.img)

    def text(self, x, y, t, font=F, fill=TEXT, anchor="ls"):
        self.d.text((x * S, y * S), t, font=font, fill=fill, anchor=anchor)

    def rect(self, x0, y0, x1, y1, fill, r=0):
        box = [x0 * S, y0 * S, x1 * S, y1 * S]
        (self.d.rounded_rectangle(box, radius=r * S, fill=fill) if r else self.d.rectangle(box, fill=fill))

    def line(self, x0, y0, x1, y1, fill, width=1):
        self.d.line([x0 * S, y0 * S, x1 * S, y1 * S], fill=fill, width=width * S)

    def header(self, left, right):
        self.rect(0, 0, self.w, 26, AMBER)
        self.text(12, 18, left, FB, BG)
        self.text(self.w - 12, 18, right, FB, BG, "rs")

    def png(self, footer=None):
        if footer:
            self.text(PAD, self.h - 10, footer, F_SMALL, DIM)
        buf = io.BytesIO()
        self.img.quantize(colors=64).save(buf, "PNG", optimize=True)
        buf.seek(0)
        return buf


def _tw(t, font=F):
    return ImageDraw.Draw(Image.new("RGB", (1, 1))).textlength(t, font=font) / S


def leaderboard(wallet, rows, live, baseline, version):
    """wallet: dict(value, total, tick, day) or None; rows: ranked list of dict(name, total, tick, day)."""
    show_day = any(r["day"] is not None for r in rows + ([wallet] if wallet else []))
    RH = 26
    labels = [f"{i + 1:>2}. {r['name'].upper()}" + (" *" if r["name"] == live else "") for i, r in enumerate(rows)]
    name_w = max([_tw(l, FB) for l in labels] + [_tw("#  STRATEGY", FB)])
    num_w = _tw("+100.0%", FB) + 14
    bar_half = 42
    x_zero = PAD + name_w + 16 + bar_half
    val_w = _tw("10,000", F) + 14
    x_val = x_zero + bar_half + 10 + val_w
    x_tot = x_val + num_w
    x_tick = x_tot + num_w
    x_day = x_tick + num_w
    W = (x_day if show_day else x_tick) + PAD
    if W < WIDTH:   # widen to the common width, keeping the numbers against the right edge
        shift = WIDTH - W
        x_zero, x_val, x_tot, x_tick, x_day, W = (x_zero + shift / 2, x_val + shift, x_tot + shift,
                                                  x_tick + shift, x_day + shift, WIDTH)
    top = 104
    c = Canvas(W, top + len(rows) * RH + 44)
    c.header("CARROT FUND <LEADERBOARD>", "SINCE RESET")

    def numbers(r, y, bold_total=True):
        c.text(x_val, y, f"{r['value']:,.0f}", F, TEXT, "rs")
        c.text(x_tot, y, pct(r["total"]), FB if bold_total else F, color(r["total"]), "rs")
        c.text(x_tick, y, pct(r["tick"]), F, color(r["tick"]), "rs")
        if show_day:
            c.text(x_day, y, pct(r["day"]), F, color(r["day"]), "rs")

    maxabs = max([abs(r["total"]) for r in rows] + ([abs(wallet["total"])] if wallet else []) + [5.0])
    # full bar = at least ±2%, so small moves stay visible

    def draw_bar(total, cy, thick=9):
        length = abs(total) / maxabs * bar_half
        y0, y1 = cy - thick / 2, cy + thick / 2
        if total > 0.05:
            c.rect(x_zero, y0, x_zero + max(length, 2), y1, BAR_G, r=2)
        elif total < -0.05:
            c.rect(x_zero - max(length, 2), y0, x_zero, y1, BAR_R, r=2)
        else:
            c.rect(x_zero - 1, y0, x_zero + 1, y1, DIM)

    if wallet:
        c.line(x_zero, 36, x_zero, 60, RULE)
        draw_bar(wallet["total"], 47, thick=11)
        c.text(PAD, 52, "WALLET", FB, AMBER)
        numbers(wallet, 52)
    c.text(PAD, 86, " #  STRATEGY", FB, AMBER)
    c.text(x_val, 86, "VALUE", FB, AMBER, "rs")
    c.text(x_tot, 86, "TOTAL", FB, AMBER, "rs")
    c.text(x_tick, 86, "TICK", FB, AMBER, "rs")
    if show_day:
        c.text(x_day, 86, "DAY", FB, AMBER, "rs")
    c.line(PAD, 94, W - PAD, 94, AMBER)
    c.line(x_zero, top, x_zero, top + len(rows) * RH, RULE)

    for i, (r, label) in enumerate(zip(rows, labels)):
        y = top + i * RH
        mid = y + RH / 2 + 4
        is_live = r["name"] == live
        if is_live:
            c.rect(PAD - 6, y + 1, W - PAD + 6, y + RH - 1, LIVE_BG)
        c.text(PAD, mid, label, FB if is_live else F, AMBER if is_live else TEXT)
        draw_bar(r["total"], y + RH / 2)
        numbers(r, mid)
    foot = f"* LIVE  ·  RESET AT {baseline:,.2f}  ·  {version.upper()}"
    return c.png(foot)


def status(items, version):
    """items: list of (label, value, value_color) rows; value_color None = normal text."""
    RH = 24
    label_w = max(_tw(l, FB) for l, _, _ in items) + 24
    W = max(WIDTH, PAD + label_w + max(_tw(v) for _, v, _ in items) + PAD)
    c = Canvas(W, 44 + len(items) * RH + 8)
    c.header("CARROT FUND <STATUS>", version.upper())
    for i, (label, value, col) in enumerate(items):
        y = 52 + i * RH
        if label == "":
            continue
        c.text(PAD, y, label, FB, AMBER)
        c.text(PAD + label_w, y, value, F, col or TEXT)
    return c.png()


TYPE_COLORS = {"HOLD": (96, 165, 250), "SIGNAL": (192, 132, 252), "TICK": (251, 146, 60)}


def strategies(items, live, note):
    """items: list of (name, kind, rule). Table with outlined TYPE tags; the live strategy is highlighted."""
    f_tag = _font(True, 12)
    RH = 26
    tag_w = max(_tw(k, f_tag) for _, k, _ in items) + 26
    name_w = max(_tw(n.upper() + (" *" if n == live else ""), FB) for n, _, _ in items) + 20
    W = max(WIDTH, PAD * 2 + tag_w + name_w + max(_tw(d) for _, _, d in items) + 10)
    H = 44 + 30 + len(items) * RH + 36
    c = Canvas(W, H)
    c.header("CARROT FUND <STRATEGIES>", "* LIVE")
    x_name, x_rule = PAD + tag_w, PAD + tag_w + name_w
    c.text(PAD, 66, "TYPE", FB, AMBER)
    c.text(x_name, 66, "STRATEGY", FB, AMBER)
    c.text(x_rule, 66, "RULE", FB, AMBER)
    c.line(PAD, 74, W - PAD, 74, AMBER)
    y = 74
    for name, kind, rule in items:
        mid = y + RH / 2 + 8
        is_live = name == live
        if is_live:
            c.rect(PAD - 6, y + 4, W - PAD + 6, y + RH + 4, LIVE_BG)
        col = TYPE_COLORS.get(kind, DIM)
        tw = _tw(kind, f_tag)
        c.d.rounded_rectangle([PAD * S, (mid - 14) * S, (PAD + tw + 14) * S, (mid + 4) * S],
                              radius=4 * S, outline=col, width=3)
        c.text(PAD + 7, mid - 1, kind, f_tag, col)
        c.text(x_name, mid, name.upper() + (" *" if is_live else ""), FB, AMBER if is_live else TEXT)
        c.text(x_rule, mid, rule, F, AMBER if is_live else (190, 190, 180))
        y += RH
    c.text(PAD, H - 14, note, F_SMALL, DIM)
    return c.png()
