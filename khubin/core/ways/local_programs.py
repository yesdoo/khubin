"""A model on the person's own computer: no key, no account, and no picture of the screen leaves the machine.

Two ways lead there, and this file knows both.

    # 1. Something is running already: Ollama, LM Studio, the Llama app or llama-server
    for r in await find():
        print(r.title, r.version, [m.name for m in r.seeing()])
    await pull(r, "qwen3.5:4b", on_progress)                    # let it fetch a model, with progress

    # 2. We bring the model along: the official llama.cpp (17 to 29 MB) and two files of a model
    own = Own(data_dir() / "local")
    await own.fetch(CHOICES["small"], on_progress)              # goes on where it was broken off
    here = await own.start(CHOICES["small"])                    # an Endpoint: address, key and name of the model
    ...
    await own.stop()

Nobody but this computer is ever asked, except huggingface.co and github.com for the files of way 2.
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import ipaddress
import json
import logging
import os
import re
import secrets
import shutil
import socket
import tarfile
import time
import zipfile
from collections import deque
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import quote, urlsplit

import aiohttp

from ...host import tied
from .net import trusted, way_out

log = logging.getLogger("khubin")

AGENT = {"User-Agent": "local-model-setup"}         # says nothing about the person or the computer
KNOCK = aiohttp.ClientTimeout(total=2.5, sock_connect=0.4)
MB = 1_000_000


class LocalError(Exception):
    """Something the person has to know about.

    code: no_build      there is no ready-made program for this kind of computer
          no_room       the disk is too full; .args[1] is what is missing, in bytes
          no_memory     the model does not fit into the memory of the graphics card or the computer
          network       a file could not be fetched
          damaged       a file is not what it should be, twice in a row
          blocked       the system does not let the program start (Smart App Control, a virus scanner, missing rights)
          crashed       the program ended by itself; the text is the last it said
          slow          it did not get ready in time
          refused       the running program (Ollama ...) said no; the text is its own
    """

    def __init__(self, code: str, message: str = "", missing: int = 0):
        super().__init__(message or code, missing)
        self.code, self.missing = code, missing

    def __str__(self) -> str:
        return str(self.args[0])


@dataclass(frozen=True)
class Progress:
    what: str                       # the file or the model that is on its way
    done: int                       # bytes
    total: int                      # 0: not known yet
    per_second: float = 0.0

    @property
    def share(self) -> float:
        return self.done / self.total if self.total else 0.0

    @property
    def seconds_left(self) -> float | None:
        return (self.total - self.done) / self.per_second if self.total and self.per_second > 1 else None


OnProgress = Callable[[Progress], None] | None


# ------------------------------------------------------------------ what is running already


@dataclass(frozen=True)
class Model:
    id: str                         # how it has to be asked for
    name: str                       # how the person knows it
    sees: bool | None               # does it take pictures? None: this program does not tell
    size: int = 0                   # bytes on the disk
    params: str = ""                # "4B"
    quant: str = ""                 # "Q4_K_M"
    loaded: bool = False            # in the memory now, so the first answer comes at once
    away: bool = False              # it does not run here but on somebody's server: the pictures would leave this computer


@dataclass(frozen=True)
class Runtime:
    kind: str                       # ollama | lmstudio | llamacpp | other
    base: str                       # http://127.0.0.1:11434, without /v1
    version: str = ""
    models: tuple[Model, ...] = ()
    locked: bool = False            # it wants a token (LM Studio, when the person has switched that on)
    router: bool = False            # llama.cpp that manages several models and can fetch new ones

    @property
    def title(self) -> str:
        return {"ollama": "Ollama", "lmstudio": "LM Studio", "llamacpp": "llama.cpp"}.get(self.kind, "a program on this computer")

    def seeing(self) -> list[Model]:
        """The models that take pictures and really run here, those in the memory first."""
        return sorted((m for m in self.models if m.sees is not False and not m.away), key=lambda m: (not m.loaded, m.sees is None, m.name))


# Where the programs listen when nobody has changed it. 9931: llama-server and the Llama app since llama.cpp 1.0, 8080 before that.
PORTS = (11434, 1234, 9931, 8080, 8000, 1337)
NAMES_THAT_SEE = re.compile(r"(?:^|[-_/ ])(?:vl|vlm|vision|omni)(?:[-_:/. 0-9]|$)|llava|pixtral|gemma-?[34]|qwen-?3\.[5-9]|qwen-?4|internvl|minicpm-v|"
                            r"moondream|molmo|ui-?tars|ui-?venus|gui-?owl|holo-?[1-9]|mai-?ui|fara", re.I)


def is_here(address: str) -> bool:
    """Is this address on this very computer?"""
    host = (urlsplit(address if "//" in address else "//" + address).hostname or "").lower()
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_loopback or ip.is_unspecified          # 0.0.0.0 is what a server listens on, and how we reach our own
    except ValueError:
        return host == "localhost"


def _tidy(address: str) -> str:
    """What a person types, or an environment variable holds, as http://host:port."""
    u = urlsplit(address.strip() if "//" in address else "http://" + address.strip())
    host = (u.hostname or "127.0.0.1").replace("0.0.0.0", "127.0.0.1").replace("localhost", "127.0.0.1")
    port = u.port or (443 if u.scheme == "https" else 80 if "//" in address else 11434)
    return f"{u.scheme or 'http'}://{f'[{host}]' if ':' in host else host}:{port}"


async def _json(s: aiohttp.ClientSession, url: str, data: Any = None, token: str = "") -> tuple[int, Any]:
    """Status and content; (0, None) when nobody is there or it is something else."""
    head = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        async with s.request("GET" if data is None else "POST", url, json=data, headers=head, allow_redirects=False) as r:
            return r.status, json.loads(await r.text()) if r.status < 400 else None
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, OSError):
        return 0, None


async def find(also: Iterable[str] = (), *, token: str = "", session: aiohttp.ClientSession | None = None) -> list[Runtime]:
    """All programs on this computer that run models, asked at the same time; takes 0.05 s, at most 2.5 s.

    also: more addresses, for instance one that the person has typed. OLLAMA_HOST counts by itself."""
    seen = [f"http://127.0.0.1:{p}" for p in PORTS]
    if (host := os.environ.get("OLLAMA_HOST")) and is_here(host):
        seen.insert(0, _tidy(host if re.search(r":\d+$", host) or "//" in host else host + ":11434"))
    seen = list(dict.fromkeys([*map(_tidy, also), *seen]))
    async with _session(session) as s:
        found = await asyncio.gather(*(look(a, token=token, session=s) for a in seen))
    return [r for r in found if r]


@contextlib.asynccontextmanager
async def _session(given: aiohttp.ClientSession | None = None):
    if given:
        yield given
        return
    # No proxy: these addresses are on this computer, and a proxy would neither find them nor may it hear of them.
    async with aiohttp.ClientSession(timeout=KNOCK, headers=AGENT, trust_env=False) as s:
        yield s


async def look(address: str, *, token: str = "", session: aiohttp.ClientSession | None = None) -> Runtime | None:
    """What answers at this address, with its models. None: nothing that we can use."""
    base = _tidy(address)
    async with _session(session) as s:
        try:
            u = urlsplit(base)
            _, w = await asyncio.wait_for(asyncio.open_connection(u.hostname, u.port), 0.5)
            w.close()
        except (OSError, asyncio.TimeoutError):
            return None                             # nobody there: the usual case, and it costs a thousandth of a second
        for ask in (_ollama, _lmstudio, _llamacpp, _other):
            if r := await ask(s, base, token):
                return r
    return None


async def _ollama(s: aiohttp.ClientSession, base: str, token: str) -> Runtime | None:
    _, v = await _json(s, base + "/api/version")
    if not isinstance(v, dict) or "version" not in v:
        return None
    _, tags = await _json(s, base + "/api/tags")
    if not isinstance(tags, dict) or not isinstance(tags.get("models"), list):
        return None                                 # LM Studio answers /api/version too, but not this
    _, ps = await _json(s, base + "/api/ps")
    running = {m.get("name") for m in (ps or {}).get("models") or []}

    async def one(m: dict) -> Model | None:
        can = m.get("capabilities")
        if can is None:                             # older ones tell it only for each model by itself
            _, d = await _json(s, base + "/api/show", {"model": m["name"]})
            can = (d or {}).get("capabilities")
        if can is not None and "completion" not in can:
            return None                             # makes pictures or numbers, not text
        d = m.get("details") or {}
        away = bool(m.get("remote_host") or m.get("remote_model")) or bool(re.search(r"[:-]cloud$", m["name"]))
        return Model(m["name"], m["name"].removesuffix(":latest"), None if can is None else "vision" in can, m.get("size") or 0,
                     d.get("parameter_size") or "", d.get("quantization_level") or "", m["name"] in running, away)

    models = await asyncio.gather(*(one(m) for m in tags["models"] if m.get("name")))
    return Runtime("ollama", base, str(v["version"]), tuple(m for m in models if m))


async def _lmstudio(s: aiohttp.ClientSession, base: str, token: str) -> Runtime | None:
    status, d = await _json(s, base + "/api/v1/models", token=token)
    if status in (401, 403):
        _, health = await _json(s, base + "/health")            # llama-server with a key refuses everything but this
        return Runtime("llamacpp" if isinstance(health, dict) and health.get("status") == "ok" else "lmstudio", base, locked=True)
    if isinstance(d, dict) and isinstance(d.get("models"), list):
        out = []
        for m in d["models"]:
            if m.get("type") == "llm" and m.get("key"):
                q = m.get("quantization") or {}
                out.append(Model(m["key"], m.get("display_name") or m["key"], bool((m.get("capabilities") or {}).get("vision")), m.get("size_bytes") or 0,
                                 m.get("params_string") or "", q.get("name") or "", bool(m.get("loaded_instances"))))
        return Runtime("lmstudio", base, "", tuple(out))
    status, d = await _json(s, base + "/api/v0/models", token=token)        # before 0.4
    if isinstance(d, dict) and isinstance(d.get("data"), list) and any("type" in m for m in d["data"]):
        return Runtime("lmstudio", base, "0.3", tuple(
            Model(m["id"], m["id"], m.get("type") == "vlm", 0, "", m.get("quantization") or "", m.get("state") == "loaded")
            for m in d["data"] if m.get("type") in ("llm", "vlm")))
    return None


def _takes_pictures(m: dict) -> bool | None:
    kinds = (m.get("architecture") or {}).get("input_modalities")
    return None if kinds is None else "image" in kinds


async def _llamacpp(s: aiohttp.ClientSession, base: str, token: str) -> Runtime | None:
    status, list_ = await _json(s, base + "/v1/models", token=token)
    if status in (401, 403):
        return Runtime("other", base, locked=True)
    entries = [m for m in (list_ or {}).get("data") or [] if isinstance(m, dict) and m.get("id")] if isinstance(list_, dict) else []
    router = any("status" in m for m in entries)
    _, props = await _json(s, base + "/props", token=token)
    props = props if isinstance(props, dict) else {}
    if not (router or "build_info" in props or props.get("role") == "router" or any(m.get("owned_by") == "llamacpp" for m in entries)):
        return None
    out = []
    for m in entries:
        state = (m.get("status") or {}).get("value", "loaded")
        if state in ("downloading", "incomplete"):
            continue
        sees = _takes_pictures(m)
        if sees is None and not router:
            sees = (props.get("modalities") or {}).get("vision")
        name = re.split(r"[\\/]", m["id"])[-1].removesuffix(".gguf") if not router else m["id"]
        out.append(Model(m["id"], name, sees, (m.get("meta") or {}).get("size") or 0, loaded=state in ("loaded", "sleeping")))
    return Runtime("llamacpp", base, str(props.get("build_info") or ""), tuple(out), router=router or props.get("role") == "router")


async def _other(s: aiohttp.ClientSession, base: str, token: str) -> Runtime | None:
    """vLLM, Jan, mlx-vlm and the like: they name their models but not what these can do."""
    _, d = await _json(s, base + "/v1/models", token=token)
    if not isinstance(d, dict) or not isinstance(d.get("data"), list):
        return None
    ids = [m["id"] for m in d["data"] if isinstance(m, dict) and isinstance(m.get("id"), str)]
    return Runtime("other", base, "", tuple(Model(i, i, True if NAMES_THAT_SEE.search(i) else None) for i in ids)) if ids else None


# ------------------------------------------------------------------ let a running program fetch a model


async def pull(r: Runtime, model: str, on_progress: OnProgress = None, *, token: str = "") -> str:
    """Let Ollama, LM Studio or the Llama app fetch a model. Returns the name it has there. Cancel the task to break it off; asking again
    goes on where it stopped.

    Ollama:     qwen3.5:4b, or hf.co/<who>/<what>:Q4_K_M
    LM Studio:  qwen/qwen3.5-4b, or https://huggingface.co/<who>/<what>
    llama.cpp:  <who>/<what>:Q4_K_M"""
    tell = _Teller(model, on_progress)
    wait = aiohttp.ClientTimeout(total=None, sock_connect=5, sock_read=600)
    async with aiohttp.ClientSession(timeout=wait, headers={**AGENT, **({"Authorization": f"Bearer {token}"} if token else {})}, trust_env=False) as s:
        try:
            if r.kind == "ollama":
                return await _pull_ollama(s, r.base, model, tell)
            if r.kind == "lmstudio":
                return await _pull_lmstudio(s, r.base, model, tell)
            if r.kind == "llamacpp" and r.router:
                return await _pull_llamacpp(s, r.base, model, tell)
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            raise LocalError("network", f"{r.title}: {e!r}") from e
    raise LocalError("refused", f"{r.title} cannot fetch models")


class _Teller:
    """Passes progress on, at most five times a second, with the speed of the last ten seconds."""

    def __init__(self, what: str, to: OnProgress):
        self.what, self.to = what, to
        self._last, self._marks = 0.0, deque([(time.monotonic(), 0)], maxlen=60)
        self._begun = False

    def __call__(self, done: int, total: int, last: bool = False) -> None:
        now = time.monotonic()
        if not self._begun:                         # what was there already has not come at any speed
            self._begun = True
            self._marks = deque([(now, done)], maxlen=60)
        if not self.to or not last and now - self._last < 0.2:
            return
        self._last = now
        while len(self._marks) > 2 and now - self._marks[0][0] > 10:
            self._marks.popleft()
        t0, d0 = self._marks[0]
        self._marks.append((now, done))
        self.to(Progress(self.what, done, total, max(0.0, (done - d0) / (now - t0)) if now - t0 > 0.05 else 0.0))


async def _pull_ollama(s: aiohttp.ClientSession, base: str, model: str, tell: _Teller) -> str:
    parts: dict[str, tuple[int, int]] = {}
    async with s.post(base + "/api/pull", json={"model": model, "stream": True}) as r:
        if r.status >= 400:
            raise LocalError("refused", (await r.text())[:300])
        async for raw in r.content:
            if not raw.strip():
                continue
            d = json.loads(raw)
            if d.get("error"):
                raise LocalError("refused", str(d["error"])[:300])
            if d.get("digest") and d.get("total"):
                parts[d["digest"]] = (d.get("completed") or 0, d["total"])
                tell(sum(a for a, _ in parts.values()), sum(b for _, b in parts.values()))
            elif d.get("status") == "success":
                total = sum(b for _, b in parts.values())
                tell(total, total, last=True)
                return model
    raise LocalError("network", "Ollama broke off")


async def _pull_lmstudio(s: aiohttp.ClientSession, base: str, model: str, tell: _Teller, every: float = 0.5) -> str:
    link, _, quant = model.partition("@")
    if m := re.match(r"(https://huggingface\.co/[^:]+):(\w+)$", link):
        link, quant = m[1], m[2]
    async with s.post(base + "/api/v1/models/download", json={"model": link, **({"quantization": quant} if quant else {})}) as r:
        d = await _answer(r)
    if d.get("status") == "already_downloaded":
        return model
    job, total = d.get("job_id"), d.get("total_size_bytes") or 0
    while d.get("status") in ("downloading", "paused"):
        await asyncio.sleep(every)
        async with s.get(f"{base}/api/v1/models/download/status/{quote(str(job), safe='')}") as r:
            d = await _answer(r)
        total = d.get("total_size_bytes") or total
        tell(d.get("downloaded_bytes") or 0, total)
    if d.get("status") != "completed":
        raise LocalError("network", f"LM Studio: {d.get('status')}")
    tell(total, total, last=True)
    return model


async def _pull_llamacpp(s: aiohttp.ClientSession, base: str, model: str, tell: _Teller) -> str:
    async with s.get(base + "/models/sse") as events:                       # first listen, then ask: nothing may be missed
        async with s.post(base + "/models", json={"model": model, "sidecars": ["mmproj"]}) as r:
            await _answer(r)
        async for raw in events.content:
            if not raw.startswith(b"data:"):
                continue
            try:
                d = json.loads(raw[5:])
            except ValueError:
                continue
            if d.get("model") != model:
                continue
            data = d.get("data") if isinstance(d.get("data"), dict) else {}
            if d.get("event") == "download_progress":
                files = [v for v in (data.get("progress") or data).values() if isinstance(v, dict) and "total" in v]
                tell(sum(v.get("done") or 0 for v in files), sum(v["total"] or 0 for v in files))
            elif d.get("event") == "download_finished":
                async with s.get(base + "/models?reload=1") as r:
                    await r.read()
                return model
            elif d.get("event") == "download_failed":
                raise LocalError("network", "stopped" if data.get("stopped") else str(data or "the download failed")[:300])
    raise LocalError("network", "llama.cpp broke off")


async def _answer(r: aiohttp.ClientResponse) -> dict:
    text = await r.text()
    try:
        d = json.loads(text)
    except ValueError:
        d = {}
    if r.status >= 400 or not isinstance(d, dict) or d.get("error"):
        e = d.get("error") if isinstance(d, dict) else None
        raise LocalError("refused", str((e.get("message") if isinstance(e, dict) else e) or text)[:300])
    return d


# ------------------------------------------------------------------ our own: the files


@dataclass(frozen=True)
class File:
    name: str                       # in our folder
    url: str
    size: int
    sha256: str


@dataclass(frozen=True)
class Choice:
    """A model that we have measured with our own instructions."""
    id: str
    title: str
    text: File                      # the model
    eyes: File                      # the part that looks at pictures
    licence: str
    memory: int                     # MiB that it needs on the graphics card, picture and conversation included
    context: int = 8192
    args: tuple[str, ...] = ()

    @property
    def files(self) -> tuple[File, File]:
        return self.text, self.eyes

    @property
    def size(self) -> int:
        return self.text.size + self.eyes.size


HF = "https://huggingface.co/"
CHOICES: dict[str, Choice] = {}


def _choice(id: str, title: str, repo: str, commit: str, text: tuple[str, int, str], eyes: tuple[str, int, str], licence: str, memory: int, **more: Any) -> None:
    def file(f: tuple[str, int, str]) -> File:
        return File(f[0], f"{HF}{repo}/resolve/{commit}/{f[0]}", f[1], f[2])
    CHOICES[id] = Choice(id, title, file(text), file(eyes), licence, memory, **more)


# Always a commit and a checksum, so that a file can never change under us.
_choice("small", "Qwen3.5 4B", "ggml-org/Qwen3.5-4B-GGUF", "8d43d974efc48399cb58957ad49c8b26bf5a109c",
        ("Qwen3.5-4B-Q4_K_M.gguf", 3_032_091_584, "217002fa8008ef4fc6d548353a3aebef055a96e6ff8e0e2c0953ef8254a89c14"),
        ("mmproj-Qwen3.5-4B-Q8_0.gguf", 366_894_560, "5a5ba634d46f9888599963bfc52194eadf099e1efdbee46d71957d911cf62654"), "Apache-2.0", 4200)


@dataclass(frozen=True)
class Build:
    """The official llama.cpp for one kind of computer, as it comes from its own release page."""
    file: File
    how: str                        # metal | vulkan | opencl


TAG = "b13368"                      # = llama.cpp 1.2.0 of 16 December 2026
_GH = f"https://github.com/ggml-org/llama.cpp/releases/download/{TAG}/llama-{TAG}-bin-"


def _build(tail: str, size: int, sha: str, how: str) -> Build:
    return Build(File(f"llama-{TAG}-bin-{tail}", _GH + tail, size, sha), how)


BUILDS = {
    ("mac", "arm64"): _build("macos-arm64.tar.gz", 17_629_551, "615d610946ca893197d29d6fe4fced29db4a65aafc06c6883617902cdf8b066c", "metal"),
    ("win", "x64"): _build("win-vulkan-x64.zip", 30_696_248, "77549767d85ad0fa04d8c5823394baad7b24ee032e2f444b065c65d51e125a07", "vulkan"),
    ("win", "arm64"): _build("win-opencl-adreno-arm64.zip", 16_464_223, "b49cd8d7382f16c5988591381cb482ed8b04e169b51ce5e25052bd036c607629", "opencl"),
    ("linux", "x64"): _build("ubuntu-vulkan-x64.tar.gz", 29_003_767, "cf3808175fe69d93f2b5283a9585638603cb61a7b4e6bb7e03fc2f8994ebddd5", "vulkan"),
    ("linux", "arm64"): _build("ubuntu-vulkan-arm64.tar.gz", 24_392_530, "fc115b1915440b027e787cbeb323afca71c79f461ac3e264f0df744b0c4f31be", "vulkan"),
}


def build_for(system: str, machine: str) -> Build:
    try:
        return BUILDS[system, machine]
    except KeyError:
        raise LocalError("no_build", f"{system} {machine}") from None


TRIES = 6                           # in a row without a single new byte
SPARE = 300 * MB                    # so much of the disk stays free


async def download(f: File, folder: Path, on_progress: OnProgress = None, *, session: aiohttp.ClientSession | None = None,
                   nap: float = 1.0) -> Path:
    """Fetch one file, or what is missing of it. The checksum decides whether it is right."""
    path, part = folder / f.name, folder / (f.name + ".part")
    await asyncio.to_thread(folder.mkdir, parents=True, exist_ok=True)
    if await asyncio.to_thread(is_right, path, f):
        return path
    tell, idle, afresh = _Teller(f.name, on_progress), 0, False
    timeout = aiohttp.ClientTimeout(total=None, sock_connect=20, sock_read=40)
    own = session or aiohttp.ClientSession(timeout=timeout, headers=AGENT, connector=aiohttp.TCPConnector(ssl=trusted()), proxy=way_out(f.url))
    try:
        while True:
            have = part.stat().st_size if part.exists() else 0
            if f.size and (missing := f.size - have + SPARE - shutil.disk_usage(folder).free) > 0:
                raise LocalError("no_room", f"{f.name} needs {f.size / 1e9:.1f} GB", missing)
            why = ""
            if not f.size or have < f.size:
                try:
                    await _more(own, f, part, have, tell)
                except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
                    if isinstance(e, OSError) and e.errno == 28:
                        raise LocalError("no_room", f"{f.name}: the disk is full", f.size - have) from e
                    if isinstance(e, aiohttp.ClientResponseError) and e.status in (401, 403, 404, 410):
                        raise LocalError("network", f"{f.name}: the server refuses it ({e.status})") from e
                    why = repr(e)
            now = part.stat().st_size if part.exists() else 0
            if now and not why and (not f.size or now >= f.size):
                if await asyncio.to_thread(_sum, part) == f.sha256:
                    os.replace(part, path)
                    await asyncio.to_thread(_remember, path, f)
                    tell(now, now, last=True)
                    return path
                part.unlink()
                if afresh:
                    raise LocalError("damaged", f.name)
                afresh, idle = True, 0              # once more from the beginning: an old piece may have been broken
                continue
            idle = 0 if now > have else idle + 1
            if idle >= TRIES:
                raise LocalError("network", f"{f.name}: {why}")
            await asyncio.sleep(min(15, nap * 2 ** idle))
    finally:
        if own is not session:
            await own.close()


async def _more(s: aiohttp.ClientSession, f: File, part: Path, have: int, tell: _Teller) -> None:
    async with s.get(f.url, headers={"Range": f"bytes={have}-"} if have else {}) as r:
        if r.status == 416:                         # there is nothing behind what we have
            return
        r.raise_for_status()
        goes_on = have and r.status == 206 and r.headers.get("Content-Range", "").startswith(f"bytes {have}-")
        have = have if goes_on else 0
        total = f.size or have + (r.content_length or 0)
        with part.open("ab" if goes_on else "wb") as out:
            async for piece in r.content.iter_chunked(1 << 20):
                await asyncio.to_thread(out.write, piece)
                have += len(piece)
                tell(have, total)
                if f.size and have > f.size:
                    raise LocalError("damaged", f"{f.name}: the server sends another file than expected")


def _sum(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _remember(path: Path, f: File) -> None:
    """To read several gigabytes again at every start would take seconds: note that this very file has been checked."""
    s = path.stat()
    path.with_name(path.name + ".checked").write_text(json.dumps([f.sha256, s.st_size, s.st_mtime_ns]))


def is_right(path: Path, f: File) -> bool:
    try:
        s = path.stat()
    except OSError:
        return False
    if f.size and s.st_size != f.size:
        return False
    with contextlib.suppress(OSError, ValueError):
        if json.loads(path.with_name(path.name + ".checked").read_text()) == [f.sha256, s.st_size, s.st_mtime_ns]:
            return True
    if _sum(path) != f.sha256:
        return False
    with contextlib.suppress(OSError):
        _remember(path, f)
    return True


def unpack(archive: Path, folder: Path) -> Path:
    """Unpack the program next to its place and move it there in one step. Returns the folder with llama-server in it."""
    if done := _program(folder):
        return done
    fresh = folder.with_name(folder.name + ".new")
    shutil.rmtree(fresh, ignore_errors=True)
    fresh.mkdir(parents=True)
    if archive.name.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            for n in z.namelist():
                if not (fresh / n).resolve().is_relative_to(fresh.resolve()):
                    raise LocalError("damaged", archive.name)
            z.extractall(fresh)
    else:
        with tarfile.open(archive) as t:
            t.extractall(fresh, filter="data")
    if not _program(fresh):
        raise LocalError("damaged", f"{archive.name}: there is no llama-server in it")
    shutil.rmtree(folder, ignore_errors=True)
    os.replace(fresh, folder)
    done = _program(folder)
    assert done
    return done


def _program(folder: Path) -> Path | None:
    name = tied.program("llama-server")
    if folder.is_dir():
        for p in (folder / name, *folder.glob("*/" + name)):
            if p.is_file():
                return p.parent
    return None


# ------------------------------------------------------------------ our own: the program


@dataclass(frozen=True)
class Endpoint:
    """Where the model answers. Speaks OpenAI's Chat Completions and llama.cpp's own additions."""
    base: str                       # http://127.0.0.1:41233
    key: str
    model: str
    device: str = ""                # what it runs on, in the words of llama.cpp: "Apple M2", "NVIDIA GeForce RTX 4060"; "" is the processor
    free: int = 0                   # MiB that were free there before the start


@dataclass(frozen=True)
class Device:
    id: str                         # Vulkan0, MTL0
    name: str
    total: int                      # MiB
    free: int


OUT_OF_MEMORY = re.compile(r"out of (?:device |host )?memory|failed to allocate|ErrorOutOfDeviceMemory|insufficient memory|unable to allocate", re.I)
READY = 180.0                       # seconds for loading; an old disk needs half a minute for 6 GB


class Own:
    """Our own llama.cpp with one model. It listens on 127.0.0.1 only, at a port and with a key that are new every time, writes nothing
    to the disk and ends with us, whatever becomes of us."""

    def __init__(self, folder: Path, *, on_exit: Callable[[str], None] | None = None):
        self.folder = folder
        self.on_exit = on_exit                      # called with its last words when it ends without having been told to
        self.endpoint: Endpoint | None = None
        self._p: tied.Tied | None = None
        self._said: deque[str] = deque(maxlen=60)
        self._tasks: list[asyncio.Task] = []
        self._stopping = False

    # ---- files

    def _place(self, choice: Choice) -> Path:
        return self.folder / "models" / choice.id

    @property
    def program(self) -> Path | None:
        return _program(self.folder / TAG)

    def is_here(self, choice: Choice) -> bool:
        """Quick: looks at names and sizes, and at the note that they have been checked."""
        return bool(self.program) and all((self._place(choice) / f.name).is_file() and (self._place(choice) / (f.name + ".checked")).is_file() for f in choice.files)

    async def fetch(self, choice: Choice, on_progress: OnProgress = None, *, build: Build | None = None, session: aiohttp.ClientSession | None = None) -> None:
        """Program and model. The progress runs over all files together. Cancel it at any time; the next call goes on from there."""
        files: list[tuple[File, Path]] = [(f, self._place(choice)) for f in choice.files]
        if not self.program:
            build = build or build_for(*tied.kind())
            files.insert(0, (build.file, self.folder / "downloads"))
        total, before = sum(f.size for f, _ in files), 0
        for f, folder in files:
            def tell(p: Progress, before: int = before) -> None:
                if on_progress:
                    on_progress(replace(p, what=choice.title, done=before + p.done, total=max(total, before + p.total)))
            path = await download(f, folder, tell, session=session)
            if folder.name == "downloads":
                await asyncio.to_thread(unpack, path, self.folder / TAG)
                path.unlink(missing_ok=True)
                path.with_name(path.name + ".checked").unlink(missing_ok=True)
            before += path.stat().st_size if path.exists() else f.size

    def remove(self, choice: Choice) -> int:
        """Delete the files of a model. Returns how many bytes that gave back."""
        place = self._place(choice)
        n = sum(p.stat().st_size for p in place.glob("*") if p.is_file()) if place.is_dir() else 0
        shutil.rmtree(place, ignore_errors=True)
        return n

    # ---- running

    async def devices(self) -> list[Device]:
        """What llama.cpp could compute on, besides the processor. Empty on a computer without usable graphics."""
        exe = self._exe()
        try:
            out = await tied.once([exe, "--list-devices"], Path(exe).parent, _environment(), 30)
        except OSError as e:
            raise LocalError("blocked", str(e)) from e
        return [Device(m[1], m[2], int(m[3]), int(m[4])) for m in
                re.finditer(r"^\s*(\w+): (.+) \((\d+) MiB, (\d+) MiB free\)", out, re.M)]

    def _exe(self) -> str:
        if not self.program:
            raise LocalError("crashed", "the program has not been fetched")
        return str(self.program / tied.program("llama-server"))

    async def start(self, choice: Choice, *, device: str = "", most: int = 0, ready: float = READY) -> Endpoint:
        """Start it and wait until it can answer. device: one of devices(), the one with the most memory when nothing is said, "none" for
        the processor alone. most: MiB of graphics memory that it may take; 0: what the model needs."""
        await self.stop()
        self._stopping = False
        found = await self.devices()
        chosen = next((d for d in found if d.id == device), None) if device else max(found, key=_worth, default=None)
        if device == "none":
            chosen = None
        for attempt in range(3):
            port, key = _free_port(), secrets.token_urlsafe(24)
            place = self._place(choice)
            args = [self._exe(), "-m", str(place / choice.text.name), "--mmproj", str(place / choice.eyes.name), "--alias", choice.id,
                    "--host", "127.0.0.1", "--port", str(port), "--offline", "--no-ui", "--no-slots",
                    "-c", str(choice.context), "-np", "1", "--reasoning", "off", "--cache-ram", "0", "--sleep-idle-seconds", "1800", *choice.args]
            if chosen:
                args += ["--device", chosen.id, "-ngl", "all" if not most or most >= choice.memory else "auto"]
            else:
                args += ["--device", "none", "-ngl", "0", "--no-mmproj-offload"]
            try:
                await self._launch(args, key)
                await self._until_ready(port, key, ready)
            except LocalError as e:
                await self.stop()
                if attempt < 2 and e.code == "crashed" and re.search(r"couldn't bind|address already in use|bind", str(e), re.I):
                    continue                        # somebody has taken the port in that very moment
                raise
            self.endpoint = Endpoint(f"http://127.0.0.1:{port}", key, choice.id, chosen.name if chosen else "", chosen.free if chosen else 0)
            return self.endpoint
        raise LocalError("crashed", "no free port")

    async def _launch(self, args: list[str], key: str) -> None:
        self._said.clear()
        env = {**_environment(), "LLAMA_API_KEY": key}              # not on the command line, where every program can read it
        try:
            self._p = await tied.Tied.start(args, Path(args[0]).parent, env)
        except OSError as e:
            raise LocalError("blocked", str(e)) from e
        self._tasks = [asyncio.create_task(self._listen(self._p.process), name="own-listen"), asyncio.create_task(self._watch(self._p.process), name="own-watch")]

    async def _listen(self, p: asyncio.subprocess.Process) -> None:
        assert p.stderr
        while True:
            try:
                raw = await p.stderr.readline()
            except ValueError:                      # a line longer than a megabyte
                continue
            if not raw:
                return
            line = raw.decode("utf-8", "replace").rstrip()
            self._said.append(line)
            log.debug("[llama] %s", line)

    async def _watch(self, p: asyncio.subprocess.Process) -> None:
        code = await p.wait()
        if self._p and p is self._p.process and not self._stopping:
            words = self._last_words()
            log.warning("llama-server ended by itself with %s: %s", code, words)
            if self.endpoint and self.on_exit:
                self.endpoint = None
                self.on_exit(words)

    def _last_words(self) -> str:
        """What it complained about, or simply the last it said."""
        said = [re.sub(r"^[\d.]+ [A-Z] ", "", s) for s in self._said]
        bad = [s for s in said if re.search(r"error|fail|exception|unable|not found|invalid|unsupported", s, re.I)]
        return " | ".join((bad or said)[-3:])[:600]

    async def _until_ready(self, port: int, key: str, seconds: float) -> None:
        assert self._p
        until = time.monotonic() + seconds
        async with _session() as s:
            while time.monotonic() < until:
                if self._p.process.returncode is not None:
                    await asyncio.sleep(0.05)       # let the last lines arrive
                    words = self._last_words()
                    raise LocalError("no_memory" if OUT_OF_MEMORY.search("\n".join(self._said)) else "crashed", words)
                status, d = await _json(s, f"http://127.0.0.1:{port}/health")
                if status == 200 and (d or {}).get("status") == "ok":
                    return
                await asyncio.sleep(0.1)
        raise LocalError("slow", self._last_words())

    @property
    def running(self) -> bool:
        return self._p is not None and self._p.process.returncode is None

    async def stop(self) -> None:
        p, self._p, self.endpoint, self._stopping = self._p, None, None, True
        if p:
            await p.stop()
        for t in self._tasks:
            t.cancel()
        self._tasks = []


def _worth(d: Device) -> tuple[bool, int]:
    """A graphics card of its own before the graphics of the processor, which only borrows its memory; then the larger one."""
    shares = re.search(r"Radeon(?:\(TM\))?(?: Vega)?(?: \d+ ?M)? Graphics|Intel.*\b(?:U?HD|Iris)|Intel\(R\) (?:Arc\(TM\) )?(?:Graphics|1\d\d[VTU])|llvmpipe|SwiftShader",
                       d.name, re.I)
    return not shares, d.total


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _environment() -> dict[str, str]:
    """Ours without what would change its behaviour: settings for llama.cpp, tokens, proxies."""
    out = {k: v for k, v in os.environ.items() if not re.match(r"(LLAMA|GGML|MTMD|HF|HUGGING|OPENAI|ANTHROPIC|CLAUDE|KHUBIN)_|(https?|all)_proxy$", k, re.I)}
    out["LD_LIBRARY_PATH"] = ""                     # a packed program on Linux has one that does not fit others
    return out
