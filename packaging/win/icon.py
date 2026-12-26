"""Draws khubin.ico, and khubin.png and side.png for the pages of the installer, from the shapes of khubin/ui/icons/khubin.svg: python packaging/win/icon.py

Windows shows the icon at 16 to 256 pixels; every size is drawn large and made smaller by itself, which keeps the small ones sharp. The numbers
below are those of the SVG: when it changes, change them here too.
"""
from __future__ import annotations

import io
import struct
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)          # 16 to 32 at 100 to 200 %: title bars, taskbar, task manager
INK, WHITE, ORANGE = (0x12, 0x15, 0x1C, 255), (0xF4, 0xF5, 0xF7, 255), (0xFF, 0x7A, 0x1A, 255)
ARROW = ((0, 0), (12.6, 4.7), (6.7, 6.7), (4.7, 12.6))  # the arrowhead, as in the SVG
BEHIND = (10.9, 10.9, .86, 2.0, ORANGE)                 # x, y, scale, width of the line around it, colour: drawn first
FRONT = (1.7, 1.7, 1.0, 1.7, WHITE)


def arrow(d: ImageDraw.ImageDraw, k: float, x: float, y: float, scale: float, line: float, colour: tuple) -> None:
    """A filled arrowhead with round corners: the shape, and a thick line around it with a disc at every corner."""
    points = [(k * (23 + 3.5 * (x + scale * px)), k * (23 + 3.5 * (y + scale * py))) for px, py in ARROW]
    wide = k * 3.5 * scale * line
    d.polygon(points, fill=colour)
    for a, b in zip(points, points[1:] + points[:1]):
        d.line((a, b), fill=colour, width=max(1, round(wide)))
        d.ellipse((a[0] - wide / 2, a[1] - wide / 2, a[0] + wide / 2, a[1] + wide / 2), fill=colour)


def picture(size: int) -> Image.Image:
    big = size * max(4, 1024 // size)
    k = big / 128
    im = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    small = size <= 24                                  # hardly any room: let the tile fill the whole square
    edge, round_ = (3, 24) if small else (8, 27)
    d.rounded_rectangle((k * edge, k * edge, k * (128 - edge), k * (128 - edge)), radius=k * round_, fill=INK)
    arrow(d, k, *BEHIND)
    arrow(d, k, *FRONT)
    return im.resize((size, size), Image.Resampling.LANCZOS)


def side() -> Image.Image:
    """The left side of the last page: 164x314 at 100 %, twice that here."""
    im, mark = Image.new("RGB", (328, 628), INK[:3]), picture(256)
    im.paste(mark, (36, 170), mark)
    return im


def stored(im: Image.Image) -> bytes:
    """How a size stands in the file: 256 px as PNG, the smaller ones as bitmaps, like the icons of Python, Visual Studio Code and
    others. Pillow alone writes them all as PNG, which not everything that reads icons understands."""
    if im.width == 256:
        out = io.BytesIO()
        im.save(out, "PNG", optimize=True)
        return out.getvalue()
    w, h = im.size                                      # twice the height: the picture, then a mask that nobody needs any more
    rows = im.transpose(Image.Transpose.FLIP_TOP_BOTTOM).tobytes("raw", "BGRA")
    return struct.pack("<IiiHHIIiiII", 40, w, 2 * h, 1, 32, 0, len(rows), 0, 0, 0, 0) + rows + bytes((w + 31) // 32 * 4 * h)


def main() -> None:
    parts = [(s, stored(picture(s))) for s in SIZES]
    head, at = struct.pack("<HHH", 0, 1, len(parts)), 6 + 16 * len(parts)
    for size, data in parts:
        head += struct.pack("<BBBBHHII", size & 255, size & 255, 0, 0, 1, 32, len(data), at)
        at += len(data)
    (HERE.parents[1] / "khubin/ui/icons/khubin.ico").write_bytes(head + b"".join(data for _, data in parts))
    picture(256).save(HERE / "khubin.png", optimize=True)
    side().save(HERE / "side.png", optimize=True)


if __name__ == "__main__":
    main()
