"""Asks a speech server for the words of a few short sounds, the way Khubin would (aiohttp, multipart), and writes down word for word what went out and what came back.

    python probe.py NAME http://127.0.0.1:8000 MODEL [--key K] [--short]      -> out/NAME.jsonl, and readable on the screen"""
import argparse
import asyncio
import json
import time
import wave
from pathlib import Path

import aiohttp

SOUNDS = Path(__file__).parent / "sounds"
OUT = Path("out")


def wav(name):
    p = SOUNDS / f"{name}.wav"
    with wave.open(str(p)) as w:
        return p.read_bytes(), w.getnframes() / w.getframerate()


class Probe:
    def __init__(self, a):
        self.a, self.root = a, a.root.rstrip("/")
        OUT.mkdir(exist_ok=True)
        self.out = (OUT / f"{a.name}.jsonl").open("a", encoding="utf-8")

    async def __aenter__(self):
        t = aiohttp.TraceConfig()
        t.on_connection_reuseconn.append(self._seen("reused"))
        t.on_connection_create_end.append(self._seen("new"))
        self.s = aiohttp.ClientSession(trace_configs=[t], timeout=aiohttp.ClientTimeout(total=self.a.wait), headers={"User-Agent": "khubin/1.0"})
        return self

    async def __aexit__(self, *_):
        await self.s.close()

    def _seen(self, what):
        async def seen(*_):
            self.conn = what
        return seen

    async def ask(self, title, method="POST", path="/v1/audio/transcriptions", fields=(), sound="", raw=None, key=None, quiet=False):
        head = {"Authorization": f"Bearer {key or self.a.key}"} if key or self.a.key else {}
        body, sent = None, {}
        if method == "POST":
            body = aiohttp.FormData()
            if sound or raw is not None:
                data, seconds = wav(sound) if sound else (raw, None)
                body.add_field("file", data, filename="speech.wav", content_type="audio/wav")
                sent = {"file": {"filename": "speech.wav", "type": "audio/wav", "sound": sound, "bytes": len(data), "seconds": seconds}}
            for k, v in fields:
                body.add_field(k, v)
            sent["fields"] = [list(f) for f in fields]
        self.conn, begin = "", time.monotonic()
        try:
            async with self.s.request(method, self.root + path, data=body, headers=head, allow_redirects=False) as r:
                text = (await r.read()).decode("utf-8", "replace")
                got = {"status": r.status, "reason": r.reason, "headers": [[k, v] for k, v in r.headers.items()], "body": text[:6000], "length": len(text)}
        except Exception as e:
            got = {"error": f"{type(e).__name__}: {e}"}
        ms = round((time.monotonic() - begin) * 1000)
        line = {"server": self.a.name, "title": title, "request": {"method": method, "path": path, "key": bool(head), **sent}, "answer": got, "ms": ms, "connection": self.conn}
        self.out.write(json.dumps(line, ensure_ascii=False) + "\n")
        self.out.flush()
        if not quiet:
            f = " ".join(f"{k}={v!r}" for k, v in fields)
            print(f"\n### {title}\n> {method} {path} {'[' + sound + '.wav]' if sound else ''} {f}{' +key' if head else ''}")
            print(f"< {ms} ms, connection {self.conn or '-'}: {got.get('status', '')} {got.get('reason', '')} {got.get('error', '')}")
            print("<", " | ".join(f"{k}: {v}" for k, v in got.get("headers", []) if k.lower() not in ("date", "x-request-id")))
            print("<", got.get("body", "")[:1500].replace("\n", "\\n"), flush=True)
        return line

    async def all(self):
        m = self.a.model
        th, js, mo = ("language", "th"), ("response_format", "json"), ("model", m)
        ask = self.ask
        if not self.a.short:
            for p in ("/v1/models", "/models", "/", "/health", "/v1/audio/transcriptions"):
                await ask(f"GET {p}", "GET", p)
        await ask("Thai, first time (the model may have to be loaded)", fields=[mo, js, th], sound="clear")
        for _ in range(3):
            await ask("Thai again", fields=[mo, js, th], sound="clear")
        await ask("no language", fields=[mo, js], sound="clear")
        await ask("language auto", fields=[mo, js, ("language", "auto")], sound="clear")
        await ask("Thai with a prompt", fields=[mo, js, th, ("prompt", "Chrome, cache, Gmail, Settings")], sound="clear")
        await ask("a prompt, no language", fields=[mo, js, ("prompt", "Chrome, cache, Gmail, Settings")], sound="clear")
        await ask("Thai, temperature 0", fields=[mo, js, th, ("temperature", "0")], sound="clear")
        await ask("the second sentence", fields=[mo, js, th], sound="stop")
        await ask("the second sentence, no language", fields=[mo, js], sound="stop")
        await ask("silence", fields=[mo, js, th], sound="silence")
        await ask("silence, no language", fields=[mo, js], sound="silence")
        await ask("noise of a room", fields=[mo, js, th], sound="room")
        await ask("a tenth of a second", fields=[mo, js, th], sound="short")
        if self.a.short:
            return
        await ask("no response_format", fields=[mo, th], sound="clear")
        await ask("text", fields=[mo, ("response_format", "text"), th], sound="clear")
        await ask("verbose_json", fields=[mo, ("response_format", "verbose_json"), th], sound="clear")
        await ask("a wrong model", fields=[("model", "no-such-model"), js, th], sound="clear")
        await ask("whisper-1", fields=[("model", "whisper-1"), js, th], sound="clear")
        await ask("no model", fields=[js, th], sound="clear")
        await ask("an empty model", fields=[("model", ""), js, th], sound="clear")
        await ask("an unknown field", fields=[mo, js, th, ("khubin", "1")], sound="clear")
        await ask("a wrong language", fields=[mo, js, ("language", "xx")], sound="clear")
        await ask("language by name", fields=[mo, js, ("language", "thai")], sound="clear")
        await ask("no file", fields=[mo, js, th])
        await ask("no sound in the file", fields=[mo, js, th], raw=b"this is no sound" * 20)
        await ask("an empty file", fields=[mo, js, th], raw=b"")
        await ask("without /v1", path="/audio/transcriptions", fields=[mo, js, th], sound="clear")
        await ask("/v1 twice", path="/v1/v1/audio/transcriptions", fields=[mo, js, th], sound="clear")
        await ask("a key that nobody asked for", fields=[mo, js, th], sound="clear", key="nonsense")
        await ask("stream", fields=[mo, js, th, ("stream", "true")], sound="clear")
        begin = time.monotonic()
        await asyncio.gather(*(ask(f"two at once, {n}", fields=[mo, js, th], sound="clear", quiet=True) for n in (1, 2)))
        print(f"\n### two at once: {round((time.monotonic() - begin) * 1000)} ms together", flush=True)


async def main():
    p = argparse.ArgumentParser()
    p.add_argument("name")
    p.add_argument("root")
    p.add_argument("model")
    p.add_argument("--key", default="")
    p.add_argument("--short", action="store_true")
    p.add_argument("--wait", type=float, default=120)
    async with Probe(p.parse_args()) as probe:
        await probe.all()

asyncio.run(main())
