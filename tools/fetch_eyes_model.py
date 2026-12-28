#!/usr/bin/env python3
"""Fetches what the eyes need: three small networks that find and read the text on a button, 12 MB, into the models folder.

    python tools/fetch_eyes_model.py        (KHUBIN_MODELS=/some/folder puts them elsewhere)

khubin/core/eyes.py names each file with its version and SHA-256. All of them are unchanged and under the Apache License 2.0, which allows personal and
commercial use: <https://www.apache.org/licenses/LICENSE-2.0>

    find.onnx              PP-OCRv6_tiny_det           Copyright (c) PaddlePaddle Authors
    read.onnx, read.yml    th_PP-OCRv5_mobile_rec      Copyright (c) PaddlePaddle Authors
    quick.onnx, quick.txt  OpenThai2.2-OCR-Text, rec2  iApp Technology; its NOTICE is stored next to it
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from khubin.core.eyes import eyes_dir  # noqa: E402  (found only after the line above)
from khubin.core.models import EYES, in_a_terminal  # noqa: E402

if __name__ == "__main__":
    sys.exit(in_a_terminal(EYES, eyes_dir(), "Reading buttons is ready. / ระบบอ่านปุ่มพร้อมแล้ว",
                           "Khubin works without it, but knows buttons only by the names their programs give. Run this again later.\n"
                           "ใช้งานได้โดยไม่มีส่วนนี้ แต่จะรู้จักปุ่มจากชื่อที่โปรแกรมบอกเท่านั้น ลองใหม่ภายหลังได้"))
