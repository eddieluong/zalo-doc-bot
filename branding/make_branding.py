"""Generates avatar + cover options for the Zalo bot (SVG -> PNG) and one contact sheet.

    python branding/make_branding.py      (needs: pip install cairosvg pillow)
"""
from pathlib import Path

import cairosvg
from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent
NAME = "Bot hỗ trợ đọc tài liệu"
TAGLINE = "Gửi tài liệu, hỏi gì cũng trả lời kèm trích dẫn"
FEATURES = ["PDF · Word · Excel · Ảnh · Link", "Nhớ mọi tài liệu đã gửi", "Trích nguyên văn, ghi số trang"]
FONT = "Noto Sans, DejaVu Sans, sans-serif"

THEMES = {
    "A": {"label": "A · Xanh Zalo", "bg1": "#0A7CFF", "bg2": "#0052CC", "paper": "#FFFFFF", "ink": "#0068FF",
          "line": "#CFE0FF", "accent": "#FFC531", "text": "#FFFFFF", "sub": "#DCE9FF"},
    "B": {"label": "B · Xanh đậm + ngọc", "bg1": "#0F2747", "bg2": "#0B1B33", "paper": "#FFFFFF", "ink": "#12B5A6",
          "line": "#D5EEF0", "accent": "#12B5A6", "text": "#FFFFFF", "sub": "#A9BED6"},
    "C": {"label": "C · Sáng, tối giản", "bg1": "#F4F8FF", "bg2": "#E3EEFF", "paper": "#0068FF", "ink": "#FFFFFF",
          "line": "#5C9DFF", "accent": "#FF8A00", "text": "#0B2A55", "sub": "#4A6288"},
}


def icon(t, x, y, s):
    """Document with a chat bubble and a check mark; (x, y) top-left, s = size of the 100x100 design box."""
    k = s / 100
    return f"""
  <g transform="translate({x},{y}) scale({k})">
    <rect x="18" y="8" width="52" height="68" rx="7" fill="{t['paper']}" opacity="0.98"/>
    <path d="M56 8 L70 22 L56 22 Z" fill="{t['line']}"/>
    <rect x="27" y="28" width="30" height="5" rx="2.5" fill="{t['line']}"/>
    <rect x="27" y="39" width="34" height="5" rx="2.5" fill="{t['line']}"/>
    <rect x="27" y="50" width="22" height="5" rx="2.5" fill="{t['line']}"/>
    <path d="M52 54 h34 a8 8 0 0 1 8 8 v16 a8 8 0 0 1 -8 8 h-18 l-9 8 v-8 h-7 a8 8 0 0 1 -8 -8 v-16 a8 8 0 0 1 8 -8 z"
          fill="{t['accent']}"/>
    <path d="M60 70 l6 6 l12 -12" fill="none" stroke="{t['paper'] if t['paper'] != '#0068FF' else '#FFFFFF'}"
          stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>
  </g>"""


def avatar_svg(t, size=1024):
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 {size} {size}">
  <defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0" stop-color="{t['bg1']}"/><stop offset="1" stop-color="{t['bg2']}"/></linearGradient></defs>
  <rect width="{size}" height="{size}" fill="url(#g)"/>
  {icon(t, size * 0.17, size * 0.15, size * 0.68)}
</svg>"""


def cover_svg(t, w=1920, h=1080):
    feats = "".join(
        f'<circle cx="{w*0.465}" cy="{h*0.645 + i*h*0.075}" r="9" fill="{t["accent"]}"/>'
        f'<text x="{w*0.485}" y="{h*0.645 + i*h*0.075 + 13}" font-family="{FONT}" font-size="40" fill="{t["sub"]}">{f}</text>'
        for i, f in enumerate(FEATURES))
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">
  <defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0" stop-color="{t['bg1']}"/><stop offset="1" stop-color="{t['bg2']}"/></linearGradient></defs>
  <rect width="{w}" height="{h}" fill="url(#g)"/>
  <circle cx="{w*0.9}" cy="{h*0.1}" r="{h*0.45}" fill="{t['accent']}" opacity="0.08"/>
  <circle cx="{w*0.05}" cy="{h*0.98}" r="{h*0.32}" fill="{t['sub']}" opacity="0.08"/>
  {icon(t, w * 0.13, h * 0.27, h * 0.46)}
  <text x="{w*0.44}" y="{h*0.42}" font-family="{FONT}" font-size="88" font-weight="bold" fill="{t['text']}">{NAME}</text>
  <text x="{w*0.44}" y="{h*0.52}" font-family="{FONT}" font-size="46" fill="{t['sub']}">{TAGLINE}</text>
  {feats}
</svg>"""


def main():
    tiles = []
    for key, t in THEMES.items():
        av, cv = OUT / f"avatar_{key}.png", OUT / f"cover_{key}.png"
        cairosvg.svg2png(bytestring=avatar_svg(t).encode(), write_to=str(av))
        cairosvg.svg2png(bytestring=cover_svg(t).encode(), write_to=str(cv))
        tiles.append((t["label"], av, cv))

    # Contact sheet: one row per theme, avatar shown as a circle (as Zalo crops it) + cover.
    row_h, pad, av_s, cv_w = 300, 30, 240, 427
    sheet = Image.new("RGB", (pad * 3 + av_s + cv_w + 30, pad + len(tiles) * (row_h + pad)), "#F2F4F7")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.truetype("/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf", 26)
    for i, (label, av, cv) in enumerate(tiles):
        y = pad + i * (row_h + pad)
        draw.text((pad, y + 6), label, fill="#1F2937", font=font)
        a = Image.open(av).convert("RGB").resize((av_s, av_s))
        mask = Image.new("L", (av_s, av_s), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, av_s, av_s), fill=255)
        sheet.paste(a, (pad, y + 48), mask)
        c = Image.open(cv).convert("RGB").resize((cv_w, int(cv_w * 1080 / 1920)))
        sheet.paste(c, (pad * 2 + av_s + 30, y + 48))
    sheet.save(OUT / "contact_sheet.png")
    print("written to", OUT)


if __name__ == "__main__":
    main()
