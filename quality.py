"""How well a model hears Thai with English words in between: forty short sentences, spoken by a computer (VoxCPM2, voices made up from a description).

    python quality.py NAME http://127.0.0.1:8000 MODEL [--language th] [--prompt WORDS] [--key K] [--first N]"""
import argparse
import asyncio
import json
import re
import statistics
import time
import zipfile
from pathlib import Path

import aiohttp

HERE = Path(__file__).parent / "mix"


def plain(t):
    return re.sub(r"[^a-z0-9฀-๿]", "", t.lower().replace("ๆ", ""))


def distance(a, b):
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        last, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            last, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, last + (x != y))
    return row[-1]


async def main():
    p = argparse.ArgumentParser()
    p.add_argument("name")
    p.add_argument("root")
    p.add_argument("model")
    p.add_argument("--language", default="th")
    p.add_argument("--prompt", default="")
    p.add_argument("--key", default="")
    p.add_argument("--first", type=int, default=40)
    p.add_argument("--extra", default="", help="more fields: audio_ctx=512")
    a = p.parse_args()
    wrong = letters = found = names = right = 0
    took, out = [], []
    head = {"Authorization": f"Bearer {a.key}"} if a.key else {}
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=180), headers=head) as s:
        for n, r in enumerate([None, *json.loads((HERE / "mix.json").read_text("utf-8"))[:a.first]]):
            warm, r = r is None, r or {"id": "mix_000", "text": "", "names": []}
            f = aiohttp.FormData()
            f.add_field("file", zipfile.ZipFile(HERE / "mix.zip").read(r["id"] + ".wav"), filename="speech.wav", content_type="audio/wav")
            f.add_field("model", a.model)
            f.add_field("response_format", "json")
            for k in ("language", "prompt"):
                if v := getattr(a, k):
                    f.add_field(k, v)
            for pair in a.extra.split():
                f.add_field(*pair.split("=", 1))
            begin = time.monotonic()
            async with s.post(a.root + "/v1/audio/transcriptions", data=f) as q:
                t = await q.text()
            ms = round((time.monotonic() - begin) * 1000)
            if q.status != 200:
                print(r["id"], q.status, t[:300])
                continue
            if warm:
                continue
            said = json.loads(t)["text"]
            want, got = plain(r["text"]), plain(said)
            d = distance(want, got)
            hit = [x for x in r["names"] if plain(x) in got]
            wrong, letters, found, names, right = wrong + d, letters + len(want), found + len(hit), names + len(r["names"]), right + (d == 0)
            took.append(ms)
            out.append({"id": r["id"], "want": r["text"], "got": said, "ms": ms, "wrong": d, "names": f"{len(hit)}/{len(r['names'])}"})
            print(f"{r['id']} {ms:6} ms {d:3} {len(hit)}/{len(r['names'])} | {r['text']} | {said.strip()!r}", flush=True)
    if took:
        q = sorted(took)
        line = f"RESULT {a.name} language={a.language or '-'} prompt={'yes' if a.prompt else 'no'} {a.extra}: {len(out)} sentences, letters wrong {100 * wrong / letters:.1f} %, names {found}/{names}, whole sentences right {right}, " \
               f"half in {statistics.median(took):.0f} ms, 90 % in {q[int(len(q) * .9)]} ms"
        print(line, flush=True)
        Path("out").mkdir(exist_ok=True)
        with open(f"out/quality-{a.name}.json", "w", encoding="utf-8") as fh:
            json.dump({"result": line, "sentences": out}, fh, ensure_ascii=False, indent=1)

asyncio.run(main())
