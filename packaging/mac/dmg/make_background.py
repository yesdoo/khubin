#!/usr/bin/env python3
"""Draws what lies behind the two icons in the window of the disk image. Run once, when a text changes; the pictures are kept in the
repository.

    pip install resvg_py fonttools brotli
    python3 make_background.py <folder with plex-*.woff2, that is khubin/ui/web/fonts>

    plain.png, plain@2x.png    for a release with a certificate from Apple
    first.png, first@2x.png    for one without: how to open it the first time. The words are those of System Settings, in Thai as
                               in https://support.apple.com/th-th/guide/mac-help/mh40617/mac
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

import resvg_py
from fontTools.ttLib import TTFont

HERE = Path(__file__).resolve().parent
WIDTH = 660                                 # points; make_dmg.py places the icons at 170 and 490, 150 from the top
HEIGHTS = {"plain": 380, "first": 540}      # some more than the window shows
INK, QUIET, ORANGE = "#12151C", "#4B5464", "#C2540A"

STEPS = (       # Thai, English
    ("เปิด Khubin จาก Applications หนึ่งครั้ง macOS จะยังไม่ให้เปิด กด “เสร็จสิ้น” อย่ากดปุ่มถังขยะ",
     "Open Khubin from Applications once. macOS stops it: click “Done”, not “Move to Trash”."),
    ("ไปที่ การตั้งค่าระบบ › ความเป็นส่วนตัวและความปลอดภัย แล้วเลื่อนลงล่างสุด",
     "Go to System Settings › Privacy & Security and scroll to the end."),
    ("กด “ยืนยันจะเปิด” แล้วใส่รหัสผ่านของเครื่อง ทำแค่ครั้งแรกครั้งเดียว",
     "Click “Open Anyway” and enter your password. Only this first time."),
)


def text(x: float, y: float, words: str, size: float, colour: str = INK, weight: int = 400, anchor: str = "start") -> str:
    words = words.replace("&", "&amp;")
    return (f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{colour}" text-anchor="{anchor}" '
            f'font-family="IBM Plex Sans Thai">{words}</text>')


def picture(kind: str) -> str:
    height = HEIGHTS[kind]
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {height}" width="{WIDTH}" height="{height}">',
           f'<rect width="{WIDTH}" height="{height}" fill="#EEF0F3"/>',
           text(WIDTH / 2, 44, "ลาก Khubin ไปใส่ Applications", 19, weight=600, anchor="middle"),
           text(WIDTH / 2, 66, "Drag Khubin into Applications", 13, QUIET, anchor="middle"),
           f'<path d="M262 150h118m-15-13 16 13-16 13" fill="none" stroke="{ORANGE}" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/>']
    if kind == "first":
        out += [f'<path d="M40 262H{WIDTH - 40}" stroke="#C9CED6"/>',
                text(40, 292, "เปิดครั้งแรก", 15, weight=600), text(128, 292, "The first time you open it", 12, QUIET)]
        for n, (thai, english) in enumerate(STEPS):
            y = 326 + 58 * n
            out += [f'<circle cx="52" cy="{y + 3}" r="12" fill="{ORANGE}"/>', text(52, y + 7.5, str(n + 1), 13, "#fff", 600, "middle"),
                    text(76, y, thai, 13.5), text(76, y + 19, english, 11.5, QUIET)]
    return "".join(out) + "</svg>"


def main() -> None:
    fonts = []
    for file in sorted(Path(sys.argv[1]).glob("plex-*.woff2")):
        font = TTFont(file)
        font.flavor = None
        ttf = io.BytesIO()
        font.save(ttf)
        fonts.append(ttf.getvalue())
    for kind in HEIGHTS:
        for zoom, mark in ((1, ""), (2, "@2x")):
            png = resvg_py.svg_to_bytes(svg_string=picture(kind), zoom=zoom, font_data=fonts, skip_system_fonts=True)
            (HERE / f"{kind}{mark}.png").write_bytes(bytes(png))


if __name__ == "__main__":
    main()
