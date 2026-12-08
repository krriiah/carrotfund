"""Draws the leaderboard as a PNG table, so it looks the same on desktop and mobile."""
import io

from PIL import Image, ImageDraw, ImageFont

BG = (30, 31, 34)          # Discord dark background
ROW_ALT = (37, 38, 42)
LIVE_BG = (35, 58, 40)     # green tint for the live strategy
WALLET_BG = (43, 45, 49)
TEXT = (235, 236, 238)
MUTED = (148, 155, 164)
GREEN = (87, 199, 110)
RED = (237, 102, 99)
ACCENT = (63, 163, 77)
RANK = {1: (232, 188, 64), 2: (192, 198, 206), 3: (205, 127, 50)}

SCALE = 2          # render at 2x so it stays sharp
PAD, ROW_H, GAP = 16, 36, 22


def _font(size):
    return ImageFont.load_default(size=size * SCALE)


def _fmt(x):
    # plain ASCII: the built-in font has no Unicode minus sign
    return "-" if x is None else f"{x:+.1f}%"


def _color(x):
    return MUTED if x is None or abs(x) < 0.05 else (GREEN if x > 0 else RED)


def render(wallet, rows, live, baseline, version) -> io.BytesIO:
    """wallet: dict(value, total, tick, day) or None; rows: ranked list of dict(name, total, tick, day)."""
    f_title, f_head, f_row, f_small = _font(20), _font(11), _font(16), _font(11)
    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))

    def width(t, f):
        return probe.textlength(t, font=f) / SCALE

    # column layout sized to the content
    rank_w = 28
    tag_w = 40
    name_w = max([width(r["name"], f_row) + (tag_w if r["name"] == live else 0) for r in rows] +
                 [width("Your wallet", f_row)]) + GAP
    num_w = max(width("+100.0%", f_row), width("TOTAL", f_head)) + GAP
    x_rank = PAD + rank_w / 2
    x_name = PAD + rank_w + 8
    x_total = x_name + name_w + num_w
    x_tick = x_total + num_w
    x_day = x_tick + num_w
    W = int(x_day + PAD)
    H = int(PAD + 30 + (ROW_H + 8 if wallet else 0) + 26 + len(rows) * ROW_H + 26)

    img = Image.new("RGB", (W * SCALE, H * SCALE), BG)
    d = ImageDraw.Draw(img)

    def s(v):
        return int(round(v * SCALE))

    def text(x, y, t, font, fill, anchor="ls", bold=False):
        d.text((s(x), s(y)), t, font=font, fill=fill, anchor=anchor,
               stroke_width=1 if bold else 0, stroke_fill=fill)

    def band(top, fill, radius=0):
        box = [s(PAD - 6), s(top), s(W - PAD + 6), s(top + ROW_H)]
        (d.rounded_rectangle(box, radius=s(radius), fill=fill) if radius else d.rectangle(box, fill=fill))

    d.rectangle([0, 0, s(4), s(H)], fill=ACCENT)
    y = PAD + 18
    text(PAD, y, "Leaderboard", f_title, TEXT, bold=True)
    text(W - PAD, y, f"since reset at {baseline:,.2f}", f_small, MUTED, anchor="rs")
    y += 12

    def numbers(row, mid):
        for x, key in ((x_total, "total"), (x_tick, "tick"), (x_day, "day")):
            text(x, mid, _fmt(row[key]), f_row, _color(row[key]), anchor="rs")

    if wallet:
        band(y, WALLET_BG, radius=6)
        mid = y + ROW_H / 2 + 6
        text(x_name, mid, "Your wallet", f_row, TEXT, bold=True)
        numbers(wallet, mid)
        y += ROW_H + 8

    hy = y + 18
    text(x_rank, hy, "#", f_head, MUTED, anchor="ms")
    text(x_name, hy, "STRATEGY", f_head, MUTED)
    for x, label in ((x_total, "TOTAL"), (x_tick, "TICK"), (x_day, "DAY")):
        text(x, hy, label, f_head, MUTED, anchor="rs")
    y += 26

    for i, r in enumerate(rows):
        rank, top = i + 1, y + i * ROW_H
        mid = top + ROW_H / 2 + 6
        is_live = r["name"] == live
        if is_live:
            band(top, LIVE_BG)
        elif i % 2:
            band(top, ROW_ALT)
        if rank in RANK:
            cy = top + ROW_H / 2
            d.ellipse([s(x_rank - 10), s(cy - 10), s(x_rank + 10), s(cy + 10)], fill=RANK[rank])
            text(x_rank, cy + 4, str(rank), f_head, BG, anchor="ms", bold=True)
        else:
            text(x_rank, mid, str(rank), f_row, MUTED, anchor="ms")
        text(x_name, mid, r["name"], f_row, TEXT, bold=is_live)
        if is_live:
            tx = x_name + width(r["name"], f_row) + 8
            d.rounded_rectangle([s(tx), s(mid - 14), s(tx + 34), s(mid + 2)], radius=s(4), fill=ACCENT)
            text(tx + 17, mid - 2, "LIVE", f_small, (255, 255, 255), anchor="ms", bold=True)
        numbers(r, mid)

    text(PAD, H - 9, f"Carrot Fund · {version}" + (f" · wallet {wallet['value']:,.0f} carrots" if wallet else ""),
         f_small, MUTED)
    buf = io.BytesIO()
    img.quantize(colors=96).save(buf, "PNG", optimize=True)
    buf.seek(0)
    return buf
