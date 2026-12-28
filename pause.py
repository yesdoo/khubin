"""Does a server hang up just when we send the next sentence? Waits for about as long as it keeps a connection (5 s in most) and sends again.

    python pause.py http://127.0.0.1:8000 MODEL"""
import asyncio
import sys
import time

import aiohttp

root, model = sys.argv[1:3]
sound = open("sounds/stop.wav", "rb").read()


async def main():
    new = []
    t = aiohttp.TraceConfig()

    async def made(*_):
        new.append(1)
    t.on_connection_create_end.append(made)
    async with aiohttp.ClientSession(trace_configs=[t], connector=aiohttp.TCPConnector(keepalive_timeout=60)) as s:
        for pause in (0, 1, 3, 4.5, 4.9, 4.95, 4.99, 4.995, 5.0, 5.0, 5.0, 5.005, 5.01, 5.05, 5.1, 5.5, 7, 12):
            await asyncio.sleep(pause)
            f = aiohttp.FormData()
            f.add_field("file", sound, filename="speech.wav", content_type="audio/wav")
            f.add_field("model", model)
            f.add_field("response_format", "json")
            f.add_field("language", "th")
            new.clear()
            begin = time.monotonic()
            try:
                async with s.post(root + "/v1/audio/transcriptions", data=f) as r:
                    said = f"{r.status} {(await r.text())[:60]!r}"
            except Exception as e:
                said = f"FAILED {type(e).__name__}: {e}"
            print(f"after {pause} s: {'a new connection' if new else 'the same connection'}, {round((time.monotonic() - begin) * 1000)} ms, {said}", flush=True)

asyncio.run(main())
