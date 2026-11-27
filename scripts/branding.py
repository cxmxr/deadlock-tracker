"""Draw the DeadTrack bot icon and profile banner (original artwork).

    python scripts/branding.py      -> assets/branding/icon.png, banner.png

An art-deco "D" monogram whose crossbar is a rising/falling stat line,
in brass on near-black. Deliberately not based on Valve's Deadlock logo.
"""
from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

OUT = Path(__file__).resolve().parents[1] / "assets" / "branding"
BG = (16, 17, 20)
BG2 = (28, 30, 35)
BRASS = (214, 168, 82)
BRASS_DIM = (120, 94, 48)
CREAM = (236, 228, 210)
UP = (95, 207, 134)
DOWN = (231, 104, 100)
FONT = "C:/Windows/Fonts/bahnschrift.ttf"
SS = 4  # supersampling for smooth edges


def font(size: int, weight: str = "Bold") -> ImageFont.FreeTypeFont:
    f = ImageFont.truetype(FONT, size)
    try:
        f.set_variation_by_name(weight)
    except Exception:  # noqa: BLE001 - static font: keep as is
        pass
    return f


def deco_ring(d: ImageDraw.ImageDraw, cx: float, cy: float, r: float, w: float) -> None:
    d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=BRASS, width=int(w))
    r2 = r - w * 2.2
    d.ellipse((cx - r2, cy - r2, cx + r2, cy + r2), outline=BRASS_DIM, width=max(1, int(w * 0.4)))
    for k in range(24):  # tick marks, like a gauge
        a = math.tau * k / 24
        long = k % 6 == 0
        r_in = r2 - (w * 2.4 if long else w * 1.2)
        d.line((cx + r2 * math.cos(a), cy + r2 * math.sin(a), cx + r_in * math.cos(a), cy + r_in * math.sin(a)),
               fill=BRASS if long else BRASS_DIM, width=max(1, int(w * (0.5 if long else 0.3))))


def monogram(d: ImageDraw.ImageDraw, cx: float, cy: float, h: float) -> None:
    """A geometric "D": a stem plus a half-stadium bowl, with a stat line through it."""
    w = h * 0.78
    t = h * 0.15
    x0, y0 = cx - w / 2, cy - h / 2
    bowl_r = h / 2
    # outer shape
    d.rectangle((x0, y0, x0 + w - bowl_r, y0 + h), fill=CREAM)
    d.pieslice((x0 + w - 2 * bowl_r, y0, x0 + w, y0 + h), -90, 90, fill=CREAM)
    # counter (hole)
    ix0, iy0, ih = x0 + t, y0 + t, h - 2 * t
    ir = ih / 2
    d.rectangle((ix0, iy0, x0 + w - bowl_r, iy0 + ih), fill=BG)
    d.pieslice((x0 + w - bowl_r - ir, iy0, x0 + w - bowl_r + ir, iy0 + ih), -90, 90, fill=BG)
    # stat line across the counter: down, up, peak
    pts = [(ix0 - t * 0.2, cy + ih * 0.12), (ix0 + w * 0.22, cy + ih * 0.22), (ix0 + w * 0.40, cy - ih * 0.05),
           (ix0 + w * 0.55, cy + ih * 0.05), (x0 + w * 0.86, cy - ih * 0.28)]
    lw = int(t * 0.42)
    d.line(pts, fill=BRASS, width=lw, joint="curve")
    for p in pts[1:-1]:
        d.ellipse((p[0] - lw * 0.7, p[1] - lw * 0.7, p[0] + lw * 0.7, p[1] + lw * 0.7), fill=BRASS)
    tip = pts[-1]
    d.polygon([(tip[0] + lw * 1.6, tip[1] - lw * 1.2), (tip[0] - lw * 1.0, tip[1] - lw * 0.9),
               (tip[0] + lw * 0.4, tip[1] + lw * 1.3)], fill=UP)


def make_icon(size: int = 1024) -> Image.Image:
    S = size * SS
    img = Image.new("RGB", (S, S), BG)
    glow = Image.new("RGB", (S, S), BG)
    gd = ImageDraw.Draw(glow)
    gd.ellipse((S * 0.18, S * 0.18, S * 0.82, S * 0.82), fill=BG2)
    img = Image.blend(img, glow.filter(ImageFilter.GaussianBlur(S * 0.08)), 1.0)
    d = ImageDraw.Draw(img)
    deco_ring(d, S / 2, S / 2, S * 0.46, S * 0.014)
    monogram(d, S / 2 + S * 0.02, S / 2, S * 0.42)
    return img.resize((size, size), Image.LANCZOS)


def make_banner(w: int = 1360, h: int = 480) -> Image.Image:
    W, H = w * SS, h * SS
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    # deco sunburst fan from the bottom centre
    for k in range(-14, 15):
        a = math.pi / 2 + k * math.pi / 34
        d.line((W / 2, H * 1.25, W / 2 + math.cos(a) * W, H * 1.25 - math.sin(a) * W),
               fill=(24, 25, 30) if k % 2 else (20, 21, 25), width=int(W * 0.022))
    # faint stat line behind the title
    pts, n = [], 26
    for i in range(n + 1):
        x = W * i / n
        y = H * (0.64 + 0.10 * math.sin(i * 0.9) + 0.05 * math.sin(i * 2.3) - 0.012 * i)
        pts.append((x, y))
    d.line(pts, fill=(58, 50, 34), width=int(H * 0.012), joint="curve")
    # framing rules
    m = H * 0.09
    for off, col, wd in ((0, BRASS, 0.010), (H * 0.035, BRASS_DIM, 0.004)):
        d.rectangle((m + off, m + off, W - m - off, H - m - off), outline=col, width=int(H * wd))
    # title
    f = font(int(H * 0.30), "Bold")
    title = "DEADTRACK"
    spacing = H * 0.035
    widths = [d.textlength(c, font=f) for c in title]
    total = sum(widths) + spacing * (len(title) - 1)
    x = (W - total) / 2
    y = H * 0.27
    for c, cw in zip(title, widths):
        d.text((x + H * 0.012, y + H * 0.012), c, font=f, fill=(8, 8, 10))
        d.text((x, y), c, font=f, fill=CREAM)
        x += cw + spacing
    # rule with diamond, then tagline
    ry = H * 0.70
    d.line((W * 0.30, ry, W * 0.46, ry), fill=BRASS, width=int(H * 0.008))
    d.line((W * 0.54, ry, W * 0.70, ry), fill=BRASS, width=int(H * 0.008))
    s = H * 0.03
    d.polygon([(W / 2, ry - s), (W / 2 + s, ry), (W / 2, ry + s), (W / 2 - s, ry)], fill=BRASS)
    tf = font(int(H * 0.075), "SemiBold")
    tag = "PATCH  ·  META  ·  TRACKER"
    d.text(((W - d.textlength(tag, font=tf)) / 2, H * 0.75), tag, font=tf, fill=BRASS)
    # small up/down marks in the corners
    for cx, col, up in ((W * 0.275, UP, True), (W * 0.725, DOWN, False)):
        cy, r = ry, H * 0.032
        tri = [(cx, cy - r), (cx + r, cy + r * 0.8), (cx - r, cy + r * 0.8)] if up else \
              [(cx, cy + r), (cx + r, cy - r * 0.8), (cx - r, cy - r * 0.8)]
        d.polygon(tri, fill=col)
    return img.resize((w, h), Image.LANCZOS)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    make_icon().save(OUT / "icon.png", optimize=True)
    make_banner().save(OUT / "banner.png", optimize=True)
    print(f"wrote {OUT / 'icon.png'} and {OUT / 'banner.png'}")


if __name__ == "__main__":
    main()
