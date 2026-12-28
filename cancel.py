"""Does a server stop working on a question when we hang up? Asks, hangs up after a quarter of the time, and asks something else at once.

    python cancel.py http://127.0.0.1:8000 MODEL"""
import asyncio
import statistics
import sys
import time
import zipfile

import aiohttp

root, model = sys.argv[1:3]
z = zipfile.ZipFile("mix/mix.zip")
sounds = [z.read(f"mix_{n:03d}.wav") for n in (8, 10, 16, 20, 22, 23, 25, 26, 30, 35)]


async def ask(s, sound):
    f = aiohttp.FormData()
    f.add_field("file", sound, filename="speech.wav", content_type="audio/wav")
    for k, v in (("model", model), ("response_format", "json"), ("language", "th")):
        f.add_field(k, v)
    begin = time.monotonic()
    async with s.post(root + "/v1/audio/transcriptions", data=f) as r:
        await r.read()
    return time.monotonic() - begin


async def main():
    async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(force_close=True)) as s:
        await ask(s, sounds[0])
        alone = statistics.median([await ask(s, x) for x in sounds[1:5]])
        after = []
        for a, b in ((5, 6), (7, 8)):
            t = asyncio.create_task(ask(s, sounds[a]))
            await asyncio.sleep(alone / 4)
            t.cancel()
            after.append(await ask(s, sounds[b]))
            await asyncio.sleep(alone)
        print(f"RESULT alone {alone * 1000:.0f} ms; right after one that was hung up on {[round(x * 1000) for x in after]} ms: "
              f"{'it goes on with the old one' if statistics.mean(after) > 1.45 * alone else 'it stops'}", flush=True)

asyncio.run(main())
