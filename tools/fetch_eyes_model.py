#!/usr/bin/env python3
"""Fetches what the eyes need: three small networks that find and read the text on a button, 12 MB, into the models folder.

    python tools/fetch_eyes_model.py        (KHUBIN_MODELS=/some/folder puts them elsewhere)

Always these exact files: khubin/core/eyes.py names each one with its version and SHA-256. All of them are under the
Apache License 2.0, which allows personal and commercial use: <https://www.apache.org/licenses/LICENSE-2.0>

    find.onnx              PP-OCRv6_tiny_det           Copyright (c) PaddlePaddle Authors
    read.onnx, read.yml    th_PP-OCRv5_mobile_rec      Copyright (c) PaddlePaddle Authors
    quick.onnx, quick.txt  OpenThai2.2-OCR-Text, rec2  iApp Technology; its NOTICE is stored next to it

None of the files is changed.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fetch_ears_model import File, fetch_all  # noqa: E402  (the same careful download)
from khubin.core.eyes import MODELS, eyes_dir  # noqa: E402  (found only after the line above)

HUB = "https://huggingface.co"
OPENTHAI = MODELS[-1]
FILES = (*(File(m.name, f"{HUB}/{m.repo}/resolve/{m.revision}/{m.path}", m.size, m.sha256) for m in MODELS),
         File("NOTICE", f"{HUB}/{OPENTHAI.repo}/resolve/{OPENTHAI.revision}/NOTICE", 1117,
              "bf146b77496b7893d28a5900dc7286631c767429240b61ba04aa1d495a86168d"))


def main(files: tuple[File, ...] = FILES, folder: Path | None = None) -> int:
    return fetch_all(files, folder or eyes_dir(), "Reading buttons is ready. / ระบบอ่านปุ่มพร้อมแล้ว",
                     "Khubin works without it, but knows buttons only by the names their programs give. Run this again later.\n"
                     "ใช้งานได้โดยไม่มีส่วนนี้ แต่จะรู้จักปุ่มจากชื่อที่โปรแกรมบอกเท่านั้น ลองใหม่ภายหลังได้")


if __name__ == "__main__":
    sys.exit(main())
