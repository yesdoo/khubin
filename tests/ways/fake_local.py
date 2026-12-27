"""Servers that play Ollama, LM Studio, llama.cpp and the place where the files come from. The answers are copied from the
real ones: llama.cpp 1.2.0 and Ollama 0.40.26 as they were asked here, LM Studio from its documentation of 26 December 2026."""
from __future__ import annotations

import asyncio
import json

from aiohttp import web


class Stand:
    """One of them on a free port."""

    def __init__(self, routes, token: str = "", free: tuple[str, ...] = ()):
        self.routes, self.token, self.free, self.asked, self.base = routes, token, free, [], ""         # free: without the token too

    async def __aenter__(self):
        @web.middleware
        async def note(request, handler):
            body = await request.read() if request.can_read_body else b""
            self.asked.append((request.method, request.path_qs, json.loads(body) if body[:1] == b"{" else body, dict(request.headers)))
            if self.token and request.path not in self.free and request.headers.get("Authorization") != f"Bearer {self.token}":
                return web.json_response({"error": {"message": "Invalid API Key"}}, status=401)
            return await handler(request)

        app = web.Application(middlewares=[note], client_max_size=64 * 1024 * 1024)
        for method, path, handler in self.routes(self):
            app.router.add_route(method, path, handler)
        self._runner = web.AppRunner(app, shutdown_timeout=0.2)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", 0)
        await site.start()
        self.base = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"
        return self

    async def __aexit__(self, *_):
        await self._runner.cleanup()


def js(value, status=200):
    async def handler(request):
        return web.json_response(value, status=status)
    return handler


async def lines(request, items, *, gap=0.0, kind="application/x-ndjson", form=lambda d: json.dumps(d, ensure_ascii=False) + "\n"):
    r = web.StreamResponse(headers={"Content-Type": kind})
    await r.prepare(request)
    for d in items:
        await r.write(form(d).encode())
        if gap:
            await asyncio.sleep(gap)
    return r


# ---------------------------------------------------------------- Ollama

OLLAMA_MODELS = [
    {"name": "qwen3.5:4b", "model": "qwen3.5:4b", "size": 3389983735, "digest": "a" * 64, "capabilities": ["completion", "vision", "tools", "thinking"],
     "details": {"format": "gguf", "family": "qwen35", "parameter_size": "4.2B", "quantization_level": "Q4_K_M"}},
    {"name": "lfm3:latest", "model": "lfm3:latest", "size": 1100000000, "digest": "b" * 64, "capabilities": ["completion", "tools"],
     "details": {"format": "gguf", "family": "lfm3", "parameter_size": "1.7B", "quantization_level": "Q4_K_M"}},
    {"name": "gemma4:cloud", "model": "gemma4:cloud", "size": 380, "digest": "c" * 64, "remote_model": "gemma4:31b", "remote_host": "https://ollama.com:443",
     "capabilities": ["completion", "vision"], "details": {}},
    {"name": "embeddinggemma-2:latest", "model": "embeddinggemma-2:latest", "size": 400000000, "digest": "d" * 64, "capabilities": ["embedding"], "details": {}},
]


def ollama(models=OLLAMA_MODELS, *, old=False, pulls=None, chat=None):
    def routes(self):
        listed = [{k: v for k, v in m.items() if not (old and k == "capabilities")} for m in models]

        async def show(request):
            d = await request.json()
            m = next((m for m in models if m["name"] == d["model"]), None)
            return web.json_response({"capabilities": m["capabilities"], "details": m["details"], "model_info": {}} if m else {"error": "not found"}, status=200 if m else 404)

        async def pull(request):
            return await lines(request, pulls or [
                {"status": "pulling manifest"},
                {"status": "pulling aaa", "digest": "sha256:aaa", "total": 1000},
                {"status": "pulling aaa", "digest": "sha256:aaa", "total": 1000, "completed": 400},
                {"status": "pulling bbb", "digest": "sha256:bbb", "total": 500, "completed": 500},
                {"status": "pulling aaa", "digest": "sha256:aaa", "total": 1000, "completed": 1000},
                {"status": "verifying sha256 digest"}, {"status": "writing manifest"}, {"status": "success"}], gap=0.4)

        return [("GET", "/api/version", js({"version": "0.40.26"})), ("GET", "/api/tags", js({"models": listed})), ("POST", "/api/show", show),
                ("GET", "/api/ps", js({"models": [{"name": "qwen3.5:4b", "size_vram": 1}]})), ("POST", "/api/pull", pull),
                *([("POST", "/api/chat", chat)] if chat else [])]
    return routes


# ---------------------------------------------------------------- LM Studio

LM_MODELS = {"models": [
    {"type": "llm", "publisher": "qwen", "key": "qwen/qwen3.5-4b", "display_name": "Qwen3.5 4B", "architecture": "qwen35", "quantization": {"name": "Q4_K_M", "bits_per_weight": 4},
     "size_bytes": 3398986144, "params_string": "4B", "loaded_instances": [{"id": "qwen/qwen3.5-4b", "config": {"context_length": 4096}}], "max_context_length": 262144,
     "format": "gguf", "capabilities": {"vision": True, "trained_for_tool_use": True, "reasoning": {"allowed_options": ["off", "on"], "default": "on"}}},
    {"type": "llm", "publisher": "deepseek", "key": "deepseek-r1", "display_name": "DeepSeek R1", "quantization": None, "size_bytes": 1, "params_string": None, "loaded_instances": [],
     "max_context_length": 131072, "format": "gguf", "capabilities": {"vision": False, "trained_for_tool_use": True}},
    {"type": "embedding", "publisher": "gaianet", "key": "text-embedding", "display_name": "Nomic", "quantization": None, "size_bytes": 1, "loaded_instances": [], "format": "gguf"}]}


def lmstudio(status=None, *, already=False, chat=None, loads=None):
    steps = list(status or [{"status": "downloading", "downloaded_bytes": 500, "total_size_bytes": 2000}, {"status": "downloading", "downloaded_bytes": 1500, "total_size_bytes": 2000},
                            {"status": "completed", "downloaded_bytes": 2000, "total_size_bytes": 2000}])

    def routes(self):
        async def start(request):
            return web.json_response({"status": "already_downloaded"} if already else {"job_id": "job_49/3", "status": "downloading", "total_size_bytes": 2000})

        async def state(request):
            assert request.match_info["job"] == "job_49/3"
            return web.json_response({"job_id": "job_49/3", **(steps.pop(0) if len(steps) > 1 else steps[0])})

        async def load(request):
            return web.json_response({"type": "llm", "instance_id": "x", "status": "loaded", "load_time_seconds": 1.0})

        return [("GET", "/api/v1/models", js(LM_MODELS)), ("POST", "/api/v1/models/download", start), ("GET", "/api/v1/models/download/status/{job}", state),
                ("POST", "/api/v1/models/load", loads or load), ("GET", "/v1/models", js({"object": "list", "data": [{"id": "qwen/qwen3.5-4b", "object": "model"}]})),
                *([("POST", "/v1/chat/completions", chat)] if chat else [])]
    return routes


def lmstudio_old(self):
    """0.3: only the older interface."""
    return [("GET", "/api/v0/models", js({"object": "list", "data": [
        {"id": "qwen2-vl-7b-instruct", "object": "model", "type": "vlm", "quantization": "4bit", "state": "not-loaded"},
        {"id": "llama-3.1", "object": "model", "type": "llm", "quantization": "4bit", "state": "loaded"},
        {"id": "nomic", "object": "model", "type": "embeddings", "state": "not-loaded"}]}))]


# ---------------------------------------------------------------- llama.cpp


def llamacpp_one(self):
    """llama-server with one model, as it answers with b13368."""
    return [("GET", "/health", js({"status": "ok"})),
            ("GET", "/v1/models", js({"object": "list", "data": [{"id": "/home/ก ข/Qwen3.5-4B-Q4_K_M.gguf", "object": "model", "owned_by": "llamacpp",
                                                                   "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["text"]}, "meta": {"size": 3021123584}}]})),
            ("GET", "/props", js({"build_info": "b13368-7b923e60a", "modalities": {"vision": True, "audio": False}, "total_slots": 1}))]


def llamacpp_router(events=None):
    given = events

    def routes(self):
        asked = asyncio.Event()

        async def sse(request):
            r = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
            await r.prepare(request)
            await r.write(b": hello\n\n")
            await asked.wait()
            name = "ggml-org/Qwen3.5-4B-GGUF:Q4_K_M"
            for d in given or [{"model": "other", "event": "download_failed", "data": {}},
                               {"model": name, "event": "download_progress", "data": {"https://x/a.gguf": {"done": 100, "total": 1000}, "https://x/b.gguf": {"done": 50, "total": 200}}},
                               {"model": name, "event": "download_progress", "data": {"progress": {"https://x/a.gguf": {"done": 1000, "total": 1000}, "https://x/b.gguf": {"done": 200, "total": 200}}}},
                               {"model": name, "event": "download_finished", "data": {}}]:
                await r.write(f"data: {json.dumps(d)}\n\n".encode())
                await asyncio.sleep(0.4)                # more than the fifth of a second in which only one is passed on, also on a computer that is late
            await asyncio.sleep(5)
            return r

        async def post(request):
            asked.set()
            return web.json_response({"success": True})

        both = js({"object": "list", "data": [
            {"id": "ggml-org/Qwen3.5-4B-GGUF:Q4_K_M", "object": "model", "status": {"value": "unloaded"}, "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["text"]}},
            {"id": "ggml-org/gpt-oss-20b-GGUF:MXFP4", "object": "model", "status": {"value": "loaded"}, "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]}},
            {"id": "x/half-GGUF:Q8_0", "object": "model", "status": {"value": "incomplete"}, "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["text"]}}]})
        return [("GET", "/health", js({"status": "ok"})), ("GET", "/v1/models", both), ("GET", "/models", both), ("POST", "/models", post), ("GET", "/models/sse", sse),
                ("GET", "/props", js({"role": "router", "build_info": "b13499-x"}))]
    return routes


def plain(self):
    """vLLM and others: names, nothing else."""
    return [("GET", "/v1/models", js({"object": "list", "data": [{"id": "inclusionAI/UI-Venus-2-9B", "object": "model"}, {"id": "meta/llama-3", "object": "model"}]}))]


# ---------------------------------------------------------------- the place where the files come from


class Files:
    """Gives out files, with everything that can go wrong on the way."""

    def __init__(self, files: dict[str, bytes], *, breaks: list[int] | None = None, ranges=True, status: int = 0, wrong: int = 0):
        self.files, self.breaks, self.ranges, self.status, self.wrong = files, list(breaks or []), ranges, status, wrong
        self.starts: list[int] = []

    def routes(self, stand):
        async def get(request):
            if self.status:
                return web.Response(status=self.status)
            data = self.files[request.match_info["name"]]
            if self.wrong:
                self.wrong -= 1
                data = b"x" * len(data)
            start = int(request.headers.get("Range", "bytes=0-")[6:].rstrip("-")) if self.ranges else 0
            self.starts.append(start)
            if start >= len(data) and start:
                return web.Response(status=416)
            head = {"Content-Length": str(len(data) - start)}
            if start:
                head["Content-Range"] = f"bytes {start}-{len(data) - 1}/{len(data)}"
            r = web.StreamResponse(status=206 if start else 200, headers=head)
            await r.prepare(request)
            body = data[start:]
            if self.breaks:
                await r.write(body[:self.breaks.pop(0)])
                await asyncio.sleep(0.05)
                request.transport.abort()           # the line is dead
                return r
            for i in range(0, len(body), 65536):
                await r.write(body[i:i + 65536])
            return r
        return [("GET", "/{name}", get)]
