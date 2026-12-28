"""local_programs.py against servers that play the others, and against a program that plays llama-server."""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import signal
import subprocess
import sys
import tarfile
import textwrap
import time
import zipfile
from pathlib import Path

import pytest

from khubin.core import fetch
from khubin.core.ways import local_programs as local
from khubin.core.ways.local_programs import Build, Choice, File, LocalError, Own, Progress, Runtime, build_for, download, find, look, pull, unpack
from tests.ways.fake_hearing import StandIn
from tests.ways.fake_local import Files, Stand, llamacpp_one, llamacpp_router, lmstudio, lmstudio_old, ollama, plain


def run(coro):
    return asyncio.run(coro)


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


# ---------------------------------------------------------------- finding


def test_ollama_and_its_models():
    async def go():
        async with Stand(ollama()) as s:
            r = await look(s.base)
            assert (r.kind, r.version, r.title) == ("ollama", "0.40.26", "Ollama")
            by = {m.id: m for m in r.models}
            assert by["qwen3.5:4b"].sees and by["qwen3.5:4b"].loaded and by["qwen3.5:4b"].quant == "Q4_K_M" and by["qwen3.5:4b"].params == "4.2B"
            assert by["lfm3:latest"].sees is False and by["lfm3:latest"].name == "lfm3"
            assert "embeddinggemma-2:latest" not in by          # makes numbers, not text
            assert not [a for a in s.asked if a[1] == "/api/show"]
    run(go())


def test_models_on_somebody_elses_server_are_never_offered():
    """gemma4:cloud looks like every other model of Ollama, but the pictures of the screen would leave this computer."""
    async def go():
        async with Stand(ollama()) as s:
            r = await look(s.base)
            assert next(m for m in r.models if m.id == "gemma4:cloud").away
            assert [m.id for m in r.seeing()] == ["qwen3.5:4b"]
    run(go())


def test_older_ollama_is_asked_for_each_model():
    async def go():
        async with Stand(ollama(old=True)) as s:
            r = await look(s.base)
            assert [m.id for m in r.seeing()] == ["qwen3.5:4b"]
            assert sum(a[1] == "/api/show" for a in s.asked) == 4
    run(go())


def test_lm_studio():
    async def go():
        async with Stand(lmstudio()) as s:
            r = await look(s.base)
            assert r.kind == "lmstudio" and [m.id for m in r.models] == ["qwen/qwen3.5-4b", "deepseek-r1"]
            assert [(m.id, m.loaded, m.quant) for m in r.seeing()] == [("qwen/qwen3.5-4b", True, "Q4_K_M")]
        async with Stand(lmstudio_old) as s:
            r = await look(s.base)
            assert r.kind == "lmstudio" and [m.id for m in r.seeing()] == ["qwen2-vl-7b-instruct"]
        async with Stand(lmstudio(), token="secret") as s:
            assert (await look(s.base)).locked and not (await look(s.base)).models
            assert [m.id for m in (await look(s.base, token="secret")).seeing()] == ["qwen/qwen3.5-4b"]
    run(go())


def test_llama_server_and_the_llama_app():
    async def go():
        async with Stand(llamacpp_one) as s:
            r = await look(s.base)
            assert (r.kind, r.router, r.version) == ("llamacpp", False, "b13368-7b923e60a")
            assert [(m.name, m.sees, m.loaded) for m in r.models] == [("Qwen3.5-4B-Q4_K_M", True, True)]
        async with Stand(llamacpp_router()) as s:
            r = await look(s.base)
            assert r.kind == "llamacpp" and r.router
            assert [m.id for m in r.seeing()] == ["ggml-org/Qwen3.5-4B-GGUF:Q4_K_M"]      # the half fetched one is not offered
            assert not r.seeing()[0].loaded
        async with Stand(llamacpp_one, token="secret", free=("/health", "/v1/health")) as s:       # as the real one does it
            r = await look(s.base)
            assert (r.kind, r.locked, r.models) == ("llamacpp", True, ())
            assert (await look(s.base, token="secret")).seeing()[0].name == "Qwen3.5-4B-Q4_K_M"
    run(go())


def test_others_tell_only_names():
    async def go():
        async with Stand(plain) as s:
            r = await look(s.base)
            assert r.kind == "other" and [(m.id, m.sees) for m in r.seeing()] == [("inclusionAI/UI-Venus-2-9B", True), ("meta/llama-3", None)]
    run(go())


def test_who_only_listens_or_speaks_is_no_ai():
    """Whoever has speaches or LocalAI for the speech is not offered a Whisper to look at the screen."""
    async def go():
        for kind, left in (("speaches", []), ("vllm", []), ("parakeet", []), ("localai", ["small-q5", "voice-en"])):        # these names tell nobody anything
            async with StandIn(kind) as s:
                assert [m.id for m in (await look(s.address)).seeing()] == left
    run(go())


def test_find_asks_all_at_once_and_only_here(monkeypatch):
    async def go():
        async with Stand(ollama()) as a, Stand(lmstudio()) as b:
            monkeypatch.setattr(local, "PORTS", (int(a.base.rsplit(":", 1)[1]), int(b.base.rsplit(":", 1)[1]), 1))
            monkeypatch.delenv("OLLAMA_HOST", raising=False)
            t = time.monotonic()
            assert [r.kind for r in await find()] == ["ollama", "lmstudio"]
            assert time.monotonic() - t < 1.5
            monkeypatch.setattr(local, "PORTS", (1,))
            monkeypatch.setenv("OLLAMA_HOST", a.base.replace("http://127.0.0.1", "0.0.0.0"))
            assert [r.kind for r in await find()] == ["ollama"]
            monkeypatch.setenv("OLLAMA_HOST", "192.0.2.7:11434")           # another computer: not without being asked
            assert await find() == []
            assert [r.kind for r in await find(also=[a.base + "/v1"])] == ["ollama"]
    run(go())


def test_a_silent_or_foreign_service_does_not_hold_us_up(monkeypatch):
    async def go():
        async def mute(reader, writer):
            await reader.read(-1)

        async def odd(reader, writer):
            await reader.read(100)
            writer.write(b"SSH-2.0-OpenSSH_9.6\r\n")
            await writer.drain()
            writer.close()
        one, two = await asyncio.start_server(mute, "127.0.0.1", 0), await asyncio.start_server(odd, "127.0.0.1", 0)
        monkeypatch.setattr(local, "PORTS", tuple(s.sockets[0].getsockname()[1] for s in (one, two)))
        monkeypatch.setattr(local, "KNOCK", local.aiohttp.ClientTimeout(total=0.3))
        t = time.monotonic()
        assert await find() == []
        assert time.monotonic() - t < 4
        one.close()
        two.close()
    run(go())


def test_never_through_a_proxy(monkeypatch):
    async def go():
        async with Stand(ollama()) as s:
            for k in ("HTTP_PROXY", "http_proxy", "ALL_PROXY"):
                monkeypatch.setenv(k, "http://127.0.0.1:9")
            assert (await look(s.base)).kind == "ollama"
    run(go())


@pytest.mark.parametrize("typed, want", [("localhost:11434", "http://127.0.0.1:11434"), ("http://localhost:1234/v1", "http://127.0.0.1:1234"), ("127.0.0.1:9931", "http://127.0.0.1:9931"),
                                         (" 0.0.0.0:11434 ", "http://127.0.0.1:11434"), ("http://[::1]:8080/", "http://[::1]:8080"), ("myserver", "http://myserver:11434")])
def test_addresses(typed, want):
    assert local._tidy(typed) == want


def test_is_here():
    assert all(map(local.is_here, ("localhost:1", "http://127.0.0.1", "127.8.8.8:3", "http://[::1]:5", "0.0.0.0")))
    assert not any(map(local.is_here, ("192.168.1.3:11434", "http://example.org", "127.example.org.evil.net:1", "ollama.com")))


# ---------------------------------------------------------------- let others fetch


def test_ollama_fetches_with_one_progress_for_all_parts():
    async def go():
        got: list[Progress] = []
        async with Stand(ollama()) as s:
            assert await pull(Runtime("ollama", s.base), "qwen3.5:4b", got.append) == "qwen3.5:4b"
            assert s.asked[-1][2] == {"model": "qwen3.5:4b", "stream": True}
        assert [p.done for p in got] == sorted(p.done for p in got) and (got[-1].done, got[-1].total) == (1500, 1500)
        assert any(p.per_second > 0 for p in got)
    run(go())


def test_ollama_says_no():
    async def go():
        async with Stand(ollama(pulls=[{"status": "pulling manifest"}, {"error": "pull model manifest: file does not exist"}])) as s:
            with pytest.raises(LocalError) as e:
                await pull(Runtime("ollama", s.base), "nonsense")
            assert e.value.code == "refused" and "does not exist" in str(e.value)
        async with Stand(ollama(pulls=[{"status": "pulling manifest"}])) as s:        # it was ended in the middle
            with pytest.raises(LocalError) as e:
                await pull(Runtime("ollama", s.base), "x")
            assert e.value.code == "network"
        with pytest.raises(LocalError) as e:
            await pull(Runtime("ollama", "http://127.0.0.1:1"), "x")
        assert e.value.code == "network"
    run(go())


def test_lm_studio_fetches():
    async def go():
        got: list[Progress] = []
        async with Stand(lmstudio()) as s:
            await pull(Runtime("lmstudio", s.base), "https://huggingface.co/lmstudio-community/Qwen3.5-4B-GGUF:Q4_K_M", got.append)
            assert s.asked[0][2] == {"model": "https://huggingface.co/lmstudio-community/Qwen3.5-4B-GGUF", "quantization": "Q4_K_M"}
            assert (got[-1].done, got[-1].total) == (2000, 2000) and got[0].done == 500
        async with Stand(lmstudio(already=True)) as s:
            assert await pull(Runtime("lmstudio", s.base), "qwen/qwen3.5-4b") == "qwen/qwen3.5-4b"
        async with Stand(lmstudio([{"status": "failed"}])) as s:
            with pytest.raises(LocalError):
                await pull(Runtime("lmstudio", s.base), "x")
    run(go())


def test_the_llama_app_fetches():
    name = "ggml-org/Qwen3.5-4B-GGUF:Q4_K_M"

    async def go():
        got: list[Progress] = []
        async with Stand(llamacpp_router()) as s:
            r = await look(s.base)
            assert await asyncio.wait_for(pull(r, name, got.append), 4) == name
            assert next(a[2] for a in s.asked if a[0] == "POST") == {"model": name, "sidecars": ["mmproj"]}
            assert [(p.done, p.total) for p in got] == [(150, 1200), (1200, 1200)]
        async with Stand(llamacpp_router([{"model": name, "event": "download_failed", "data": {"stopped": True}}])) as s:
            with pytest.raises(LocalError) as e:
                await pull(Runtime("llamacpp", s.base, router=True), name)
            assert str(e.value) == "stopped"
        with pytest.raises(LocalError):
            await pull(Runtime("llamacpp", "http://127.0.0.1:1", router=False), name)
    run(go())


# ---------------------------------------------------------------- our own files


BIG = os.urandom(1024) * 700                # 0.7 MB


def one(s: Stand, name="model.gguf", data=BIG, size=None, sum_=None) -> File:
    return File(name, f"{s.base}/{name}", len(data) if size is None else size, sum_ or sha(data))


def test_download_goes_on_where_it_broke(tmp_path):
    async def go():
        src, got = Files({"model.gguf": BIG}, breaks=[100_000, 0, 250_000]), []
        async with Stand(src.routes) as s:
            p = await download(one(s), tmp_path, got.append, nap=0.01)
        assert p.read_bytes() == BIG and not (tmp_path / "model.gguf.part").exists()
        assert src.starts[0] == 0 and src.starts == sorted(src.starts) and src.starts[-1] >= 200_000      # nothing was fetched twice
        assert (got[-1].done, got[-1].total) == (len(BIG), len(BIG))
    run(go())


def test_download_goes_on_after_a_restart(tmp_path):
    async def go():
        (tmp_path / "model.gguf.part").write_bytes(BIG[:300_000])
        src = Files({"model.gguf": BIG})
        async with Stand(src.routes) as s:
            await download(one(s), tmp_path)
        assert src.starts == [300_000]
        async with Stand(src.routes) as s:
            await download(one(s), tmp_path)
        assert src.starts == [300_000]                                  # it is there and right: nobody was asked
    run(go())


def test_a_server_without_ranges(tmp_path):
    async def go():
        (tmp_path / "model.gguf.part").write_bytes(BIG[:300_000])
        async with Stand(Files({"model.gguf": BIG}, ranges=False).routes) as s:
            assert (await download(one(s), tmp_path)).read_bytes() == BIG
    run(go())


def test_a_damaged_piece_is_thrown_away_once(tmp_path):
    async def go():
        (tmp_path / "model.gguf.part").write_bytes(b"?" * 300_000)
        async with Stand(Files({"model.gguf": BIG}).routes) as s:
            assert (await download(one(s), tmp_path, nap=0.01)).read_bytes() == BIG
        (tmp_path / "model.gguf").unlink()
        async with Stand(Files({"model.gguf": BIG}, wrong=9).routes) as s:
            with pytest.raises(LocalError) as e:
                await download(one(s), tmp_path, nap=0.01)
        assert e.value.code == "damaged" and not (tmp_path / "model.gguf").exists() and not (tmp_path / "model.gguf.part").exists()
    run(go())


def test_troubles_of_a_download(tmp_path, monkeypatch):
    async def go():
        async with Stand(Files({"model.gguf": BIG}, status=404).routes) as s:
            with pytest.raises(LocalError) as e:
                await download(one(s), tmp_path, nap=0.001)
            assert e.value.code == "network" and "404" in str(e.value)
        async with Stand(Files({"model.gguf": BIG}, status=503).routes) as s:
            with pytest.raises(LocalError) as e:
                await download(one(s), tmp_path, nap=0.001)
            assert e.value.code == "network"
        with pytest.raises(LocalError) as e:
            await download(File("a", "http://127.0.0.1:1/a", 5, "0" * 64), tmp_path, nap=0.001)
        assert e.value.code == "network"
        monkeypatch.setattr(local.shutil, "disk_usage", lambda p: type("U", (), {"free": 1000})())
        with pytest.raises(LocalError) as e:
            await download(File("b", "http://127.0.0.1:1/b", 3_000_000_000, "0" * 64), tmp_path)
        assert e.value.code == "no_room" and e.value.missing > 3_000_000_000
    run(go())


def test_cancelling_keeps_what_has_come(tmp_path):
    async def go():
        src = Files({"model.gguf": BIG}, breaks=[200_000])
        async with Stand(src.routes) as s:
            t = asyncio.create_task(download(one(s), tmp_path, nap=30))
            while not (tmp_path / "model.gguf.part").exists() or (tmp_path / "model.gguf.part").stat().st_size < 200_000:
                await asyncio.sleep(0.01)
            t.cancel()
            with pytest.raises(asyncio.CancelledError):
                await t
            await download(one(s), tmp_path)
            assert src.starts == [0, 200_000]
    run(go())


def test_a_checked_file_is_not_read_again_but_a_changed_one_is(tmp_path, monkeypatch):
    f = File("m", "", len(BIG), sha(BIG))
    (tmp_path / "m").write_bytes(BIG)
    assert fetch.is_right(tmp_path / "m", f)
    monkeypatch.setattr(fetch, "checksum", lambda p: pytest.fail("read again"))
    assert fetch.is_right(tmp_path / "m", f)
    monkeypatch.undo()
    (tmp_path / "m").write_bytes(b"?" * len(BIG))
    os.utime(tmp_path / "m", (1, 1))                        # the clock of Windows has ticks of 15 ms
    assert not fetch.is_right(tmp_path / "m", f)
    assert not fetch.is_right(tmp_path / "nowhere", f)


# ---------------------------------------------------------------- the program

FAKE = """\
#!{python}
import http.server, json, os, socket, sys, threading, time
socket.getfqdn = str             # see conftest.py
a = sys.argv[1:]
mode = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "mode")).read().strip()
if "--list-devices" in a:
    print("Available devices:\\n  Vulkan0: AMD Radeon 760M Graphics (RADV PHOENIX) (16148 MiB, 14916 MiB free)\\n  Vulkan1: NVIDIA GeForce RTX 4060 (8188 MiB, 7806 MiB free)")
    sys.exit()
here = os.path.dirname(os.path.abspath(__file__))
json.dump({{"args": a, "key": os.environ.get("LLAMA_API_KEY"), "env": sorted(os.environ), "pid": os.getpid()}}, open(os.path.join(here, "started.json"), "w"))
print("0.00.1 I srv start", file=sys.stderr, flush=True)
if mode == "memory":
    print("0.01.2 E ggml_vulkan: Device memory allocation of size 3221225472 failed.\\n0.01.3 E ggml_vulkan: vk::Device::allocateMemory: ErrorOutOfDeviceMemory", file=sys.stderr); sys.exit(1)
if mode == "broken":
    print("0.01.2 E gguf_init_from_file: invalid magic characters", file=sys.stderr); sys.exit(1)
if mode == "never":
    time.sleep(60)
ready = time.monotonic() + 0.4
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *x): pass
    def do_GET(self):
        ok = time.monotonic() > ready
        body = json.dumps({{"status": "ok"}} if ok else {{"error": {{"code": 503, "message": "Loading model"}}}}).encode()
        self.send_response(200 if ok else 503); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_POST(self):
        os._exit(3)
http.server.ThreadingHTTPServer(("127.0.0.1", int(a[a.index("--port") + 1])), H).serve_forever()
"""


def fake_program() -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as t:
        for name, text in (("llama-b13368/llama-server", FAKE.format(python=sys.executable)), ("llama-b13368/mode", "fine"), ("llama-b13368/LICENSE", "MIT")):
            i = tarfile.TarInfo(name)
            i.size, i.mode = len(text.encode()), 0o755
            t.addfile(i, io.BytesIO(text.encode()))
    return out.getvalue()


@pytest.fixture
def own(tmp_path):
    """Everything is there already, as after fetch()."""
    if sys.platform == "win32":
        pytest.skip("Windows starts no script in the place of llama-server.exe")
    folder = tmp_path / "ที่ เก็บ"                                            # a Thai name with a space, as people have them
    (folder / "models/small").mkdir(parents=True)
    arc = tmp_path / "p.tar.gz"
    arc.write_bytes(fake_program())
    unpack(arc, folder / local.TAG)
    o = Own(folder)
    o.mode = lambda m: (o.program / "mode").write_text(m)
    o.started = lambda: json.loads((o.program / "started.json").read_text())
    return o


CHOICE = Choice("small", "Small", File("m.gguf", "", 1, "x"), File("e.gguf", "", 1, "x"), "MIT", 4200, args=("--spec-type", "none"))


def alive(pid: int) -> bool:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        pass
    try:                                                                        # a Mac has no /proc
        os.kill(pid, 0)
        return not Path("/proc").exists()
    except OSError:
        return False


@pytest.mark.skipif(sys.platform == "win32", reason="there the program has another name; tests/real/ways.py fetches the real one")
def test_fetch_everything_and_only_once(tmp_path):
    async def go():
        prog, text, eyes = fake_program(), BIG, BIG[::-1]
        src = Files({"p.tar.gz": prog, "t.gguf": text, "e.gguf": eyes})
        got: list[Progress] = []
        async with Stand(src.routes) as s:
            c = Choice("small", "Small", one(s, "t.gguf", text), one(s, "e.gguf", eyes), "MIT", 1)
            o, b = Own(tmp_path / "x"), Build(one(s, "p.tar.gz", prog), "vulkan")
            assert not o.is_here(c)
            await o.fetch(c, got.append, build=b)
            assert o.is_here(c) and o.program and os.access(o.program / "llama-server", os.X_OK)
            assert [p.done for p in got] == sorted(p.done for p in got) and got[-1].done == got[-1].total == len(prog) + 2 * len(BIG)
            assert {p.what for p in got} == {"Small"}
            n = len(src.starts)
            await o.fetch(c, build=b)
            assert len(src.starts) == n
            assert not list((tmp_path / "x/downloads").glob("*"))
            assert o.remove(c) >= 2 * len(BIG) and not o.is_here(c)
    run(go())


def test_start_and_stop(own):
    async def go():
        e = await own.start(CHOICE)
        s = own.started()
        a = s["args"]
        assert own.running and own.endpoint == e and e.base.startswith("http://127.0.0.1:") and e.model == "small"
        assert s["key"] == e.key and e.key not in a and len(e.key) > 20                 # nobody reads it from the list of processes
        assert a[a.index("--host") + 1] == "127.0.0.1" and "--offline" in a and a[a.index("--device") + 1] == "Vulkan1"
        assert e.device == "NVIDIA GeForce RTX 4060" and "--spec-type" in a
        pid = s["pid"]
        assert alive(pid)
        t = time.monotonic()
        await own.stop()
        assert time.monotonic() - t < 2 and not alive(pid) and not own.running and own.endpoint is None
        e2 = await own.start(CHOICE)
        assert e2.key != e.key
        await own.stop()
        await own.stop()
    run(go())


def test_the_processor_alone_or_a_chosen_card(own):
    async def go():
        e = await own.start(CHOICE, device="none")
        a = own.started()["args"]
        assert a[a.index("--device") + 1] == "none" and "--no-mmproj-offload" in a and e.device == ""
        e = await own.start(CHOICE, device="Vulkan0", most=2000)
        a = own.started()["args"]
        assert a[a.index("--device") + 1] == "Vulkan0" and a[a.index("-ngl") + 1] == "auto" and "760M" in e.device
        await own.stop()
    run(go())


@pytest.mark.parametrize("mode, code, words", [("memory", "no_memory", "ErrorOutOfDeviceMemory"), ("broken", "crashed", "invalid magic"), ("never", "slow", "")])
def test_it_does_not_start(own, mode, code, words):
    async def go():
        own.mode(mode)
        with pytest.raises(LocalError) as e:
            await own.start(CHOICE, ready=1.0)
        assert e.value.code == code and words in str(e.value) and not own.running
        assert not alive(own.started()["pid"])
    run(go())


def test_it_ends_by_itself(own):
    async def go():
        heard: list[str] = []
        own.on_exit = heard.append
        e = await own.start(CHOICE)
        async with local.aiohttp.ClientSession() as s:
            with pytest.raises(local.aiohttp.ClientError):
                await s.post(e.base + "/crash", data="x")
        await asyncio.sleep(0.3)
        assert heard and not own.running and own.endpoint is None
        await own.start(CHOICE)                                                         # and it can be started again
        assert own.running
        await own.stop()
        assert len(heard) == 1
    run(go())


@pytest.mark.parametrize("how", ["kill", "leave"])
def test_it_never_outlives_us(own, how):
    """Killed without a chance to tidy up: the model must not stay in the memory of the graphics card."""
    code = textwrap.dedent(f"""
        import asyncio, os
        from tests.ways.test_local_programs import CHOICE
        from khubin.core.ways.local_programs import Own
        from pathlib import Path
        async def go():
            o = Own(Path({str(own.folder)!r}))
            await o.start(CHOICE)
            print("up", flush=True)
            {"await asyncio.sleep(60)" if how == "kill" else "os._exit(0)"}
        asyncio.run(go())
    """)
    p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, cwd=Path(__file__).parents[2], env={**os.environ, "PYTHONPATH": str(Path(__file__).parents[2])})
    assert p.stdout.readline().strip() == b"up"
    pid = own.started()["pid"]
    if how == "kill":
        assert alive(pid)
        p.send_signal(signal.SIGKILL)
    p.wait()
    until = time.monotonic() + 3
    while alive(pid) and time.monotonic() < until:
        time.sleep(0.02)
    assert not alive(pid)


def test_what_it_inherits(own, monkeypatch):
    async def go():
        for k in ("LLAMA_ARG_CTX_SIZE", "HF_TOKEN", "ANTHROPIC_API_KEY", "HTTPS_PROXY", "GGML_VK_VISIBLE_DEVICES"):
            monkeypatch.setenv(k, "x")
        monkeypatch.setenv("LANG", "C.UTF-8")
        await own.start(CHOICE)
        env = own.started()["env"]
        assert "LANG" in env and "LLAMA_API_KEY" in env
        assert not {"LLAMA_ARG_CTX_SIZE", "HF_TOKEN", "ANTHROPIC_API_KEY", "HTTPS_PROXY", "GGML_VK_VISIBLE_DEVICES"} & set(env)
        await own.stop()
    run(go())


def test_a_program_that_somebody_has_exchanged_gets_no_pictures(own, monkeypatch):
    """Only where the system has given us permissions that this somebody does not have."""
    async def go():
        monkeypatch.setitem(local.WHOLE, local.tied.kind(), local.fingerprint(own.folder / local.TAG))
        (own.program / "libggml-evil.so").write_text("it would be loaded too")
        await own.start(CHOICE)
        await own.stop()
        monkeypatch.setattr(local.host, "guarded", lambda: True)
        with pytest.raises(LocalError) as e:
            await own.start(CHOICE)
        assert e.value.code == "damaged" and not own.program and not own.is_here(CHOICE), "and the next time it is fetched anew"
    run(go())


def test_the_program_as_it_was_fetched_starts(own, monkeypatch):
    async def go():
        monkeypatch.setitem(local.WHOLE, local.tied.kind(), local.fingerprint(own.folder / local.TAG))
        monkeypatch.setattr(local.host, "guarded", lambda: True)
        (own.folder / local.TAG / ".DS_Store").write_text("the Finder was here")
        await own.start(CHOICE)
        assert own.running
        await own.stop()
    run(go())


def test_devices(own):
    async def go():
        d = await own.devices()
        assert [(x.id, x.total) for x in d] == [("Vulkan0", 16148), ("Vulkan1", 8188)]
        assert max(d, key=local._worth).id == "Vulkan1"             # the graphics card, although the other one can borrow more memory
    run(go())
    D = local.Device
    assert max([D("a", "Intel(R) UHD Graphics 770", 16000, 1), D("b", "NVIDIA GeForce GTX 1650", 4096, 1)], key=local._worth).id == "b"
    borrowing = ("AMD Radeon(TM) Graphics", "AMD Radeon 760M Graphics (RADV PHOENIX)", "AMD Radeon Graphics (RADV RENOIR)", "Intel(R) Iris(R) Xe Graphics", "Intel(R) UHD Graphics",
                 "Intel(R) Arc(TM) Graphics", "Intel(R) Arc(TM) 140V GPU (16GB)", "Intel(R) Graphics (RPL-S)", "llvmpipe (LLVM 19.1.1, 256 bits)")
    own_memory = ("AMD Radeon RX 7600", "AMD Radeon Pro W6600", "NVIDIA GeForce RTX 3050 Laptop GPU", "Intel(R) Arc(TM) A770 Graphics", "Intel(R) Arc(TM) B580 Graphics", "Tesla T4")
    for a in borrowing:
        for b in own_memory:
            assert max([D("a", a, 32000, 1), D("b", b, 4096, 1)], key=local._worth).id == "b", (a, b)


def test_no_build_for_this():
    assert build_for("linux", "x64").file.url.endswith("ubuntu-vulkan-x64.tar.gz") and build_for("win", "x64").file.name.endswith(".zip")
    assert build_for("mac", "arm64").how == "metal"
    with pytest.raises(LocalError) as e:
        build_for("mac", "x64")
    assert e.value.code == "no_build"


def test_unpack_refuses_to_leave_its_folder(tmp_path):
    with zipfile.ZipFile(tmp_path / "a.zip", "w") as z:
        z.writestr("../evil.txt", "x")
        z.writestr("llama-server", "x")
    with pytest.raises(LocalError):
        unpack(tmp_path / "a.zip", tmp_path / "in" / "x")
    assert not (tmp_path / "in" / "evil.txt").exists() and not (tmp_path / "evil.txt").exists()
    with tarfile.open(tmp_path / "b.tar.gz", "w:gz") as t:
        i = tarfile.TarInfo("../../evil.txt")
        t.addfile(i, io.BytesIO(b""))
    with pytest.raises((LocalError, tarfile.TarError)):
        unpack(tmp_path / "b.tar.gz", tmp_path / "in" / "y")
    with zipfile.ZipFile(tmp_path / "c.zip", "w") as z:
        z.writestr("readme.txt", "x")
    with pytest.raises(LocalError) as e:
        unpack(tmp_path / "c.zip", tmp_path / "in" / "z")
    assert e.value.code == "damaged"


def test_every_choice_is_pinned():
    for c in local.CHOICES.values():
        for f in c.files:
            assert f.url.startswith("https://huggingface.co/") and "/resolve/main/" not in f.url and len(f.sha256) == 64 and f.size > 100 * local.MB
    for b in local.BUILDS.values():
        assert b.file.url.startswith("https://github.com/ggml-org/llama.cpp/releases/download/") and len(b.file.sha256) == 64 and b.file.size > 10 * local.MB
