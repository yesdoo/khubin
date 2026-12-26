#!/usr/bin/env python3
"""Fetches what the ears need: the speech recogniser and the voice detector, about 665 MB, into the models folder.

    python tools/fetch_ears_model.py        (KHUBIN_MODELS=/some/folder puts them elsewhere)

Khubin does the same by itself after its first start (khubin/core/models.py, with the list of the files). This is for the installer, for tests and for
computers without a screen. It goes on where it stopped. Licences: khubin/ears/LICENCES.md
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from khubin.core.models import EARS, ears_dir, in_a_terminal  # noqa: E402  (found only after the line above)

if __name__ == "__main__":
    sys.exit(in_a_terminal(EARS, ears_dir(), "Speech recognition is ready. / ระบบฟังเสียงพร้อมแล้ว",
                           "Run this again later, it goes on where it stopped. / ลองใหม่ภายหลังได้ จะโหลดต่อจากที่ค้างไว้"))
