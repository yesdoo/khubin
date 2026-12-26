#!/usr/bin/env python3
"""Makes the icon of the Mac app from the two arrowheads of khubin/ui/icons/khubin.svg. Run once, when the mark changes; what comes
out is kept in the repository, so that a build needs none of this.

    pip install resvg_py pillow icnsutil
    python3 make_icon.py

    Khubin.icns     up to macOS 15: the finished picture, on Apple's grid (a square of 824 with round corners in 1024)
    Khubin.icon/    macOS 26 and later (Icon Composer): bare layers. The system cuts the square, lights it, and makes the dark, clear
                    and tinted versions. build.py has Xcode's actool turn it into Assets.car.
"""
from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
INK, WHITE, ORANGE = "#12151C", "#F4F5F7", "#FF7A1A"
ARROW = '<path d="M0 0 12.6 4.7 6.7 6.7 4.7 12.6z" transform="{at}" fill="{colour}" stroke="{colour}" stroke-width="{line}" stroke-linejoin="round"/>'
PERSON = ARROW.format(at="translate(1.7 1.7)", colour=WHITE, line=1.7)
AI = ARROW.format(at="translate(10.9 10.9) scale(.86)", colour=ORANGE, line=2)
PLACE = '<g transform="translate(23 23) scale(3.5)">{}</g>'      # as in khubin.svg, whose square is 112 wide and begins at 8, 8

LAYER = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="8 8 112 112" width="1024" height="1024">{}</svg>\n'
# 824 of 1024 for the square, corners of 185: the grid that Apple drew for the icons of macOS 11 to 15.
WHOLE = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024" width="{px}" height="{px}">'
         '<rect x="100" y="100" width="824" height="824" rx="185.4" fill="' + INK + '"/>'
         '<rect x="103" y="103" width="818" height="818" rx="182.4" fill="none" stroke="#fff" stroke-opacity=".14" stroke-width="6"/>'
         '<g transform="translate(100 100) scale(7.35714) translate(-8 -8)">' + PLACE.format(AI + PERSON) + '</g></svg>')
# Not icp4 and icp5, 16 and 32 for old displays: macOS 27 shows a PNG in these as coloured noise. Without them it makes the larger ones smaller.
SIZES = {"ic11": 32, "ic12": 64, "ic07": 128, "ic13": 256, "ic08": 256, "ic14": 512, "ic09": 512, "ic10": 1024}


def layers() -> None:
    folder = HERE / "Khubin.icon"
    (folder / "Assets").mkdir(parents=True, exist_ok=True)
    for name, mark in (("person", PERSON), ("ai", AI)):
        (folder / "Assets" / f"{name}.svg").write_text(LAYER.format(PLACE.format(mark)), "utf-8")

    def group(name: str) -> dict:
        return {"layers": [{"image-name": f"{name}.svg", "name": name}],
                "shadow": {"kind": "neutral", "opacity": 0.5}, "translucency": {"enabled": False, "value": 0.5}}
    r, g, b = (int(INK[i:i + 2], 16) / 255 for i in (1, 3, 5))
    (folder / "icon.json").write_text(json.dumps({
        "fill": {"linear-gradient": [f"srgb:{r:.5f},{g:.5f},{b:.5f},1.00000"] * 2},     # one colour, in the only form seen in other apps
        "groups": [group("person"), group("ai")],                   # the first one is in front
        "supported-platforms": {"squares": ["macOS"]},
    }, indent=2) + "\n", "utf-8")


def finished() -> None:
    import icnsutil
    import resvg_py
    icns = icnsutil.IcnsFile()
    for kind, px in SIZES.items():
        icns.add_media(kind, data=bytes(resvg_py.svg_to_bytes(svg_string=WHOLE.format(px=px))))
    icns.write(str(HERE / "Khubin.icns"))


if __name__ == "__main__":
    layers()
    finished()
    print("made Khubin.icon and Khubin.icns")
