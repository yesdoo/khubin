"""What the ways to an AI need of a real system: whom it trusts, a file that only this person can read, and a program of others that is fetched, may
start, and ends with us.   KHUBIN_REAL_DESKTOP=yes python -m tests.real.ways

Only for throw-away machines: it fetches 80 MB (llama.cpp and a tiny model that is good for nothing) and writes into the folders of the person.
No key is used, and nobody is asked a question except the program that runs here.
"""
import asyncio
import ctypes
import os
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

import aiohttp

from khubin.core.ways import look_test, net
from khubin.core.ways.local_brain import LocalBrain, Place
from khubin.core.ways.local_programs import TAG, WHOLE, Choice, File, Own, fingerprint
from khubin.host import kept_file, tied
from tests.ways.test_openai_protocol import certificate

DOORS = ("https://api.anthropic.com/", "https://api.openai.com/", "https://auth.openai.com/.well-known/openid-configuration",
         "https://generativelanguage.googleapis.com/", "https://openrouter.ai/robots.txt", "https://huggingface.co/robots.txt")
REPO = "https://huggingface.co/ggml-org/tinygemma3-GGUF/resolve/c287502cd9e278dac8eed805c112cce5d0081e0b/"
TINY = Choice("tiny", "Tiny", File("tinygemma3-Q8_0.gguf", REPO + "tinygemma3-Q8_0.gguf", 47_227_552, "7566ae7219c93ea2ecc692a931ee122d30c55261d0e2c3347acb8b939d2e9abd"),
              File("mmproj-tinygemma3.gguf", REPO + "mmproj-tinygemma3.gguf", 1_039_072, "93c2ba8c34574dd8f2dfda64931fc20943de2f941bfe03e6e9eca68951b80604"), "", 1000, 2048)


async def trust() -> str:
    """The services are trusted, and somebody with a certificate of their own is not."""
    found, t0 = [], time.monotonic()
    net.way_out(DOORS[0])
    slow = time.monotonic() - t0
    assert slow < 0.1, f"looking for a proxy holds up everything for {slow:.2f} s"
    async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=net.trusted()), timeout=aiohttp.ClientTimeout(total=20)) as s:
        for door in DOORS:
            async with s.get(door, proxy=net.way_out(door), allow_redirects=False) as r:
                found.append(r.status)
        with tempfile.TemporaryDirectory() as d:        # somebody whom nobody knows, with a certificate that they have made themselves
            server = await asyncio.start_server(lambda r, w: w.close(), "127.0.0.1", 0, ssl=certificate(Path(d)))
            try:
                async with s.get(f"https://localhost:{server.sockets[0].getsockname()[1]}/"):
                    raise AssertionError("a certificate is trusted that nobody knows")
            except aiohttp.ClientSSLError:
                server.close()
    return f"{type(net.trusted()).__module__}, answers {found}, proxy looked up in {slow * 1000:.1f} ms"


async def kept() -> str:
    """The sign-in of ChatGPT: comes back, is not to be read by others, and one process at a time may renew it."""
    f = kept_file.KeptFile(kept_file.folder() / "try.json")
    f.save({"refresh": "a secret that has more than 2,560 bytes " * 100})
    raw = f.path.read_bytes()
    assert f.load()["refresh"].startswith("a secret"), "it does not come back"
    assert b"a secret" not in raw if sys.platform == "win32" else f.path.stat().st_mode & 0o777 == 0o600
    held = f.take()
    code = f"from khubin.host.kept_file import KeptFile; from pathlib import Path; print(KeptFile(Path({str(f.path)!r})).take())"
    other = [subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip()]
    held.close()
    other.append(subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip())
    f.path.unlink()
    assert other[0] == "None" and "BufferedWriter" in other[1], other
    return str(f.path.parent)


async def program(folder: Path) -> str:
    """llama.cpp is fetched, starts, looks at a picture and answers."""
    own, t0 = Own(folder), time.monotonic()
    await own.fetch(TINY)
    fetched = time.monotonic() - t0
    devices = [f"{d.name} ({d.total} MiB)" for d in await own.devices()]
    assert WHOLE.get(tied.kind()) in (None, fingerprint(folder / TAG)), "with a new version of llama.cpp its fingerprint has to change too"
    here = await own.start(TINY, device="none")
    if sys.platform == "darwin":
        pid = own._p.process.pid
        assert ctypes.CDLL(None).responsibility_get_pid_responsible_for_pid(pid) == pid, "it has the permissions that macOS gave to us"
    b = LocalBrain(Place("llamacpp", here.base, here.model, here.key), context=2048)
    await b.start()
    t0 = time.monotonic()
    answer = "".join([p async for p in b.ask("REQUEST (typed): what is this?", [look_test.draw()[0]])])
    took = time.monotonic() - t0
    await b.close()
    await own.stop()
    assert not own.running
    return f"{tied.kind()}, fetched in {fetched:.0f} s, devices {devices}, an answer of {len(answer)} letters in {took:.1f} s"


async def ends_with_us(folder: Path) -> str:
    """Killed without a chance to tidy up: what we have started goes too."""
    p = subprocess.Popen([sys.executable, "-m", "tests.real.ways", "child", str(folder)], stdout=subprocess.PIPE, text=True)
    address = p.stdout.readline().strip()
    assert address.startswith("http"), address

    async def answers() -> bool:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=2)) as s:
            try:
                async with s.get(address + "/health") as r:
                    return r.status == 200
            except (aiohttp.ClientError, asyncio.TimeoutError):
                return False
    assert await answers()
    p.kill()
    p.wait()
    t0 = time.monotonic()
    while await answers():
        assert time.monotonic() - t0 < 10, "it goes on without us"
        await asyncio.sleep(0.1)
    return f"gone after {time.monotonic() - t0:.1f} s"


async def child(folder: Path) -> None:
    own = Own(folder)
    print((await own.start(TINY, device="none")).base, flush=True)
    await asyncio.sleep(120)


async def main() -> int:
    bad = 0
    folder = Path(tempfile.gettempdir()) / "khubin-try" / "ที่ เก็บ"         # a Thai name with a space, as people have them
    for name, limit, go in (("trust", 120, trust), ("kept", 60, kept), ("program", 400, lambda: program(folder)), ("ends_with_us", 120, lambda: ends_with_us(folder))):
        print(f"... {name}", flush=True)
        try:
            print(f"ok   {name}: {await asyncio.wait_for(go(), limit)}", flush=True)
        except Exception:
            bad += 1
            print(f"FAIL {name}\n{traceback.format_exc()}", flush=True)
    return bad


if __name__ == "__main__":
    if os.environ.get("KHUBIN_REAL_DESKTOP") != "yes":
        sys.exit("only for a throw-away machine: set KHUBIN_REAL_DESKTOP=yes there")
    sys.exit(asyncio.run(child(Path(sys.argv[2])) if sys.argv[1:2] == ["child"] else main()))
