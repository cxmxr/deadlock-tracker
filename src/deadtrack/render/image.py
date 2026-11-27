"""The dashboard picture: hero tier board plus the best items at each cost.

Drawn with Pillow from the meta snapshot and the cached icons. Works on
Windows (Segoe UI) and on the GitHub runner (DejaVu); falls back to Pillow's
built-in font if neither is installed.
"""
from __future__ import annotations

import io
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont, ImageOps

from ..site import icon_cache_path

W = 1200
PAD = 28
BG = (18, 20, 23)
PANEL = (26, 29, 34)
LINE = (46, 51, 59)
FG = (235, 230, 220)
MUTED = (154, 160, 168)
ACCENT = (224, 176, 79)
UP = (95, 207, 134)
DOWN = (239, 116, 112)
TIER_COLORS = {"S": (242, 181, 68), "A": (116, 207, 140), "B": (100, 175, 216), "C": (163, 169, 180),
               "D": (229, 122, 125)}
FONT_CANDIDATES = {
    False: ["C:/Windows/Fonts/segoeui.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/dejavu/DejaVuSans.ttf"],
    True: ["C:/Windows/Fonts/segoeuib.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
           "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf"],
}
_font_cache: dict[tuple[int, bool], ImageFont.ImageFont] = {}


def font(size: int, bold: bool = False) -> ImageFont.ImageFont:
    key = (size, bold)
    if key not in _font_cache:
        for path in FONT_CANDIDATES[bold]:
            if Path(path).exists():
                _font_cache[key] = ImageFont.truetype(path, size)
                break
        else:
            _font_cache[key] = ImageFont.load_default(size=size)
    return _font_cache[key]


def _icon(url: str | None, cache: Path, size: int, round_: bool) -> Image.Image | None:
    if not url:
        return None
    p = icon_cache_path(url, cache)
    if not p.exists():
        return None
    try:
        im = Image.open(p).convert("RGBA")
    except OSError:
        return None
    im = ImageOps.fit(im, (size, size))
    if round_:
        mask = Image.new("L", (size, size), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
        im.putalpha(mask)
    return im


def _text_w(d: ImageDraw.ImageDraw, s: str, f) -> int:
    return int(d.textlength(s, font=f))


def _fit(d: ImageDraw.ImageDraw, s: str, f, width: int) -> str:
    if _text_w(d, s, f) <= width:
        return s
    while s and _text_w(d, s + "…", f) > width:
        s = s[:-1]
    return s + "…"


def render_dashboard(meta: dict[str, Any], catalog: dict[str, Any], cache: Path, bracket: str = "ranked",
                     role: str = "current") -> bytes:
    hero_icons = {str(x["id"]): x.get("icon") for x in catalog["heroes"].values()}
    item_icons = {str(x["id"]): x.get("icon") for x in catalog["items"].values()}
    rows = []
    for h in meta["heroes"].values():
        e = h["brackets"].get(bracket) or {}
        r = e.get(role)
        if r:
            rows.append((h, e, r))
    rows.sort(key=lambda x: -(x[2]["score_z"] or -9))
    tiers = {t: [x for x in rows if x[2]["tier"] == t] for t in TIER_COLORS}

    chip_h, gap, per_row = 44, 8, 6
    chip_w = (W - 2 * PAD - 64 - (per_row - 1) * gap) // per_row
    board_h = sum(max(1, -(-len(v) // per_row)) * (chip_h + gap) + 10 for v in tiers.values())
    items_h = 40 + 28 + 3 * 38 + 6
    H = 96 + board_h + 30 + items_h + PAD
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)

    samp = (meta.get("samples", {}).get(bracket, {}) or {}).get(role, {})
    label = next((b["label"] for b in meta["brackets"] if b["name"] == bracket), bracket)
    title = meta["patches"][role]["title"]
    d.text((PAD, PAD - 4), "Hero tiers", font=font(30, True), fill=FG)
    sub = f"{label} · {title} · ~{samp.get('approx_matches', 0):,} matches"
    if samp.get("provisional"):
        sub += " · provisional"
    d.text((PAD, PAD + 36), sub, font=font(18), fill=MUTED)

    y = 96
    for t, members in tiers.items():
        n_rows = max(1, -(-len(members) // per_row))
        d.rounded_rectangle((PAD, y, PAD + 48, y + chip_h), 8, fill=TIER_COLORS[t])
        tw = _text_w(d, t, font(26, True))
        d.text((PAD + 24 - tw / 2, y + 6), t, font=font(26, True), fill=(17, 17, 17))
        for i, (h, e, r) in enumerate(members):
            cx = PAD + 64 + (i % per_row) * (chip_w + gap)
            cy = y + (i // per_row) * (chip_h + gap)
            d.rounded_rectangle((cx, cy, cx + chip_w, cy + chip_h), chip_h // 2, fill=PANEL, outline=LINE)
            ic = _icon(hero_icons.get(str(h["id"])), cache, chip_h - 8, True)
            if ic:
                img.paste(ic, (cx + 4, cy + 4), ic)
            else:
                d.ellipse((cx + 4, cy + 4, cx + chip_h - 4, cy + chip_h - 4), fill=LINE)
            steps = e.get("tier_change") if role == "current" else None
            arrow = ("↑" if steps > 0 else "↓") if steps else ""
            name_w = chip_w - chip_h - 14 - (18 if arrow else 0)
            name = _fit(d, h["name"] + ("?" if r["provisional"] else ""), font(17), name_w)
            d.text((cx + chip_h + 2, cy + 11), name, font=font(17), fill=FG)
            if arrow:
                d.text((cx + chip_w - 22, cy + 9), arrow, font=font(20, True), fill=UP if steps > 0 else DOWN)
        y += n_rows * (chip_h + gap) + 10

    # Best items at each cost.
    y += 16
    d.line((PAD, y, W - PAD, y), fill=LINE, width=1)
    y += 14
    d.text((PAD, y), "Top items by cost", font=font(22, True), fill=FG)
    d.text((PAD + 230, y + 4), "vs same-cost items at the same net worth", font=font(16), fill=MUTED)
    y += 40
    costs = sorted({i["cost"] for i in meta["items"].values()})
    col_w = (W - 2 * PAD) // max(1, len(costs))
    for k, c in enumerate(costs):
        x = PAD + k * col_w
        d.text((x, y), f"{c:,} souls", font=font(17, True), fill=ACCENT)
        items = [(i, i["brackets"].get(bracket, {}).get(role)) for i in meta["items"].values() if i["cost"] == c]
        items = sorted([x_ for x_ in items if x_[1]], key=lambda x_: -(x_[1]["score_z"] or -9))[:3]
        for j, (it, r) in enumerate(items):
            yy = y + 28 + j * 38
            ic = _icon(item_icons.get(str(it["id"])), cache, 30, False)
            if ic:
                img.paste(ic, (x, yy), ic)
            tier = r["tier"] or "-"
            d.rounded_rectangle((x + 36, yy + 3, x + 60, yy + 27), 5, fill=TIER_COLORS.get(tier, LINE))
            d.text((x + 42, yy + 3), tier, font=font(17, True), fill=(17, 17, 17))
            d.text((x + 68, yy + 4), _fit(d, it["name"], font(17), col_w - 80), font=font(17), fill=FG)

    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()
