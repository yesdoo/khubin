"""Does somebody lose a part of what was said, when it is two sentences with a short silence between them? An experiment.   python parts.py ADDRESS MODEL"""
import asyncio, io, json, os, sys, wave, zipfile, time
import numpy as np
sys.path.insert(0, os.getcwd())
from khubin.core.ways.transcribe import Line, service_at, believed, _letters

z = zipfile.ZipFile("mix/mix.zip"); rows = json.load(open("mix/mix.json"))
def sound(r):
    with wave.open(io.BytesIO(z.read(r["id"] + ".wav"))) as w:
        assert w.getframerate() == 16000 and w.getnchannels() == 1
        return np.frombuffer(w.readframes(w.getnframes()), "<i2")
quiet = (np.random.default_rng(1).standard_normal(int(0.35 * 16000)) * 30).astype("<i2")

async def main():
    line, lost = Line(service_at(sys.argv[1]), sys.argv[2]), 0
    begin = time.monotonic()
    for a, b in zip(rows[::2], rows[1::2]):
        if time.monotonic() - begin > 200: break
        s = np.concatenate([sound(a), quiet, sound(b)]).tobytes(); want = a["text"] + " " + b["text"]
        t = time.monotonic(); got, _ = await line.transcribe(s, thai=True); took = time.monotonic() - t
        share = len(_letters(got)) / len(_letters(want)); kept = believed(got, want, len(s) / 32000)
        lost += share < 0.6
        print(f"{'LOST ' if share < 0.6 else '     '}{share:4.2f} {took:4.1f} s {'kept' if kept else 'ours'} | {want} | {got}", flush=True)
    print("lost", lost)
    await line.close()
asyncio.run(main())
