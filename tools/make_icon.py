"""tandem.svg -> tandem.ico, in every size that Windows asks for: 16 px beside the clock at 100 %, 20 at 125 %, 24 at 150 %, up to 256.

    python tools/make_icon.py tandem/ui/icons/tandem.svg tandem_win/tandem.ico

Needs Pillow and an installed Chrome, which draws the picture (tests/chromium.py). Only the largest picture is a PNG: small ones as PNG
are not read by everything in Windows."""
import base64, io, struct, sys, tempfile
from pathlib import Path
sys.path[:0] = [str(Path(__file__).resolve().parent.parent / "tests")]
from PIL import Image
from chromium import Chromium
svg = Path(sys.argv[1]).read_bytes()
pictures = []
c = Chromium(Path(tempfile.gettempdir()), 300, 300, 1)
try:
    for size in (256, 64, 48, 40, 32, 28, 24, 20, 16):
        c.run(f"document.documentElement.innerHTML = '<body style=\"margin:0;background:none\"><img width={size} height={size} src=\"data:image/svg+xml;base64,{base64.b64encode(svg).decode()}\"></body>'")
        c.run("document.images[0].decode()")
        c.rest(0.1)
        data = c.ask("Page.captureScreenshot", format="png", clip={"x": 0, "y": 0, "width": size, "height": size, "scale": 1})["data"]
        pictures.append(Image.open(io.BytesIO(base64.b64decode(data))).convert("RGBA"))
finally:
    c.close()


def bitmap(p):
    """As it stands in an icon file: a header for twice the height, the picture upside down in blue, green, red, alpha, and a mask that nobody needs any more."""
    w, h = p.size
    rows = p.transpose(Image.Transpose.FLIP_TOP_BOTTOM).tobytes("raw", "BGRA")
    return struct.pack("<IiiHHIIiiII", 40, w, 2 * h, 1, 32, 0, len(rows), 0, 0, 0, 0) + rows + bytes((w + 31) // 32 * 4 * h)


def png(p):
    out = io.BytesIO()
    p.save(out, "PNG", optimize=True)
    return out.getvalue()


ordered = sorted(pictures, key=lambda p: p.width)
blocks = [png(p) if p.width == 256 else bitmap(p) for p in ordered]
at, head = 6 + 16 * len(blocks), struct.pack("<HHH", 0, 1, len(blocks))
for p, b in zip(ordered, blocks):
    head += struct.pack("<BBBBHHII", p.width & 255, p.height & 255, 0, 0, 1, 32, len(b), at)
    at += len(b)
Path(sys.argv[2]).write_bytes(head + b"".join(blocks))
