"""The first sentences of mix/ with a large model on the processor, without a server in between: python large.py MODEL NAME"""
import io
import json
import os
import sys
import time
import wave
import zipfile

import numpy as np
from faster_whisper import WhisperModel

m = WhisperModel(sys.argv[1], device="cpu", compute_type="int8", cpu_threads=4)
z, out, begin = zipfile.ZipFile("mix/mix.zip"), [], time.monotonic()
os.makedirs("out", exist_ok=True)
for r in json.load(open("mix/mix.json", encoding="utf-8")):
    if time.monotonic() - begin > 660:
        break
    with wave.open(io.BytesIO(z.read(r["id"] + ".wav"))) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768
    t = time.monotonic()
    s, _ = m.transcribe(x, language="th", beam_size=5)
    said = "".join(p.text for p in s)
    out.append({"id": r["id"], "want": r["text"], "got": said, "ms": round((time.monotonic() - t) * 1000)})
    print(out[-1]["ms"], "ms", r["id"], r["text"], "|", said, flush=True)
    json.dump({"result": "", "sentences": out}, open(f"out/quality-{sys.argv[2]}.json", "w", encoding="utf-8"), ensure_ascii=False)
