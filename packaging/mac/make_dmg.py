#!/usr/bin/env python3
"""Puts the signed app on a disk image with a window that shows what to do.

    pip install dmgbuild==2.0.0         (its own code runs here: never in the step or job that has the signing key)
    python3 make_dmg.py Khubin.app Khubin-mac.dmg

The image itself is not signed. Gatekeeper refuses a downloaded image that is signed by somebody it does not know, but opens one
without a signature and checks the app inside.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

from dmgbuild import build_dmg
from dmgbuild.core import DMGError                  # not in the package itself: `dmgbuild.DMGError` does not exist

HERE = Path(__file__).resolve().parent


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("app", type=Path)
    ap.add_argument("image", type=Path)
    a = ap.parse_args()
    # With a certificate from Apple there is nothing to explain about the first opening.
    signed = subprocess.run(["codesign", "--display", "--verbose=2", a.app], capture_output=True, text=True).stderr
    plain = "\nAuthority=Developer ID Application" in signed
    settings = {
        "files": [str(a.app.resolve())],
        "symlinks": {"Applications": "/Applications"},
        "icon": str(HERE / "icon/Khubin.icns"),                                         # of the opened image on the desktop
        "background": str(HERE / "dmg" / ("plain.png" if plain else "first.png")),    # it finds the @2x beside it by itself
        "window_rect": ((200, 160), (660, 366 if plain else 526)),
        "icon_locations": {a.app.name: (170, 150), "Applications": (490, 150)},
        # Not "hide_extensions" for the app: that writes Finder information on it, and `codesign --verify --strict` then calls the
        # signature of every copy invalid ("resource fork, Finder information, or similar detritus not allowed").
        "icon_size": 104,
        "text_size": 13,
        "format": "ULMO",               # LZMA, macOS 10.15 and later: a third less to download than the default
        "filesystem": "HFS+",
    }
    for attempt in range(1, 4):         # on a busy machine now and then "Resource busy"
        a.image.unlink(missing_ok=True)
        try:
            build_dmg(str(a.image), "Khubin", settings=settings)
            break
        except (DMGError, subprocess.CalledProcessError) as e:
            print(f"attempt {attempt}: {e}", file=sys.stderr)
            if attempt == 3:
                raise
            time.sleep(15)
    print(f"{a.image}: {a.image.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
