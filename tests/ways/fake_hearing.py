"""Stand-ins for whoever turns speech into words, so that nobody needs a key, a graphics card or the internet to test.

The programs that people run at home were started and asked on 28 December 2026: what stands here is what they have answered, word for word. OpenAI and
OpenRouter have only been asked with a wrong key; what they say to a right one is from their documentation.

    async with StandIn("speaches", key="home-key") as s:
        ... s.address ...               # http://127.0.0.1:port/v1
        s.asked[-1].fields              # what was asked, s.asked[-1].sound: the sound in it
"""
from __future__ import annotations

import asyncio
import io
import json
import re
import time
import wave
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

from aiohttp import web

from khubin.core.ways.transcribe import begun, spoken

UVICORN, JSON, PLAIN = {"Server": "uvicorn"}, "application/json", "text/plain"


@dataclass(frozen=True)
class Kind:
    """How one of them answers. {model}: the name that was asked for."""
    heard: str                                          # the test sentence, told that it is Thai ...
    guessed: str = ""                                   # ... and not told so
    lists: Mapping[str, str] = field(default_factory=dict)
    strange: tuple[int, str] | None = None              # a model that it does not have. None: it takes what it has, whatever the name
    keyless: tuple[int, str] = (401, '{"error":{"message":"Invalid API Key","type":"authentication_error","code":401}}')
    lost: tuple[int, str] = (404, '{"detail":"Not Found"}')                         # an address that it does not have
    door: str = "/v1/audio/transcriptions"
    headers: Mapping[str, str] = field(default_factory=dict)
    answer: str = '{"text":"{text}"}'
    nameless: tuple[int, str] | None = None             # it was not told which model. None: as with a strange one


SPEACHES = ('{"data":[{"id":"Systran/faster-whisper-small","created":1798419558,"object":"model","owned_by":"Systran","language":["en","zh","th"],"task":"automatic-speech-recognition"},'
            '{"id":"speaches-ai/Kokoro-82M-v1.0-ONNX","created":1798419558,"object":"model","owned_by":"speaches-ai","task":"text-to-speech"}],"object":"list"}')
OLLAMA = ('{"object":"list","data":[{"id":"gemma3:270m","object":"model","created":1798420286,"owned_by":"library"},'
          '{"id":"gemma4:e2b","object":"model","created":1798420284,"owned_by":"library"}]}')
# The last one is not from there: Ollama marks in this way what runs on servers of its maker.
TAGS = ('{"models":[{"name":"gemma3:270m","model":"gemma3:270m","size":291554930,"details":{"format":"gguf","family":"gemma3"},"capabilities":["completion"]},'
        '{"name":"gemma4:e2b","model":"gemma4:e2b","size":4587156505,"details":{"format":"gguf","family":"gemma4"},"capabilities":["completion","vision","audio","tools","thinking"]},'
        '{"name":"gemma4:31b-cloud","model":"gemma4:31b-cloud","remote_host":"https://ollama.com:443","capabilities":["completion","audio"]}]}')
LLAMACPP = ('{"models":[{"name":"ggml-org/Qwen3-ASR-0.6B-GGUF","model":"ggml-org/Qwen3-ASR-0.6B-GGUF","type":"model","capabilities":["completion","multimodal"]}],"object":"list",'
            '"data":[{"id":"ggml-org/Qwen3-ASR-0.6B-GGUF","object":"model","architecture":{"input_modalities":["text","audio"],"output_modalities":["text"]},"owned_by":"llamacpp"}]}')
VLLM = '{"object":"list","data":[{"id":"openai/whisper-tiny","object":"model","created":1798420300,"owned_by":"vllm","root":"openai/whisper-tiny","max_model_len":448}]}'
WHISPERASR = ('{"object":"list","data":[{"id":"whisper-1","object":"model","created":0,"owned_by":"whisper-asr-webservice"},'
              '{"id":"small","object":"model","created":0,"owned_by":"whisper-asr-webservice"}]}')
OPENROUTER = json.dumps({"data": [{"id": m, "architecture": {"modality": "audio->transcription", "input_modalities": ["audio"], "output_modalities": ["transcription"]}} for m in (
    "microsoft/mai-transcribe-2.5", "elevenlabs/scribe-v3", "microsoft/mai-transcribe-2", "openai/whisper-large-v3")]})

KINDS = {
    "ollama": Kind("ล้างแคชในโครม", "ล้างแคชในโครม", {"/v1/models": OLLAMA, "/api/tags": TAGS},
                   (404, '{"error":{"message":"model \\"{model}\\" not found, try pulling it first","type":"not_found_error","param":null,"code":null}}'), lost=(404, "404 page not found"),
                   nameless=(400, '{"error":{"message":"model is required","type":"invalid_request_error","param":null,"code":null}}')),
    "llamacpp": Kind("ล้างแคชใน Chrome.", "ล้างแคชใน Chrome.", {"/v1/models": LLAMACPP}, headers={"Server": "llama.cpp"},
                     lost=(404, '{"error":{"message":"File Not Found","type":"not_found_error","code":404}}'),
                     answer='{"type":"transcript.text.done","text":"{text}","usage":{"type":"tokens","input_tokens":36,"output_tokens":8,"total_tokens":44}}'),
    "speaches": Kind("หลังแค่ช์ในครม", "long cash in Chrome.", {"/v1/models": SPEACHES}, (404, '{"detail":"Model \'{model}\' is not installed locally. You can download the model using `POST /v1/models`"}'),
                     (403, '{"detail":"Forbidden"}'), headers=UVICORN, nameless=(422, '{"detail":[{"type":"missing","loc":["body","model"],"msg":"Field required","input":null}]}')),
    "whispercpp": Kind("ล้างแค่ช์ในครม\\n", " Lang cash nae crom.\\n", headers={"Server": "whisper.cpp"}, lost=(404, "File Not Found ({path})")),
    "whispercpp-plain": Kind("ล้างแค่ช์ในครม\\n", " Lang cash nae crom.\\n", headers={"Server": "whisper.cpp"}, lost=(404, "File Not Found ({path})"), door="/inference"),
    "localai": Kind("ล้างแค่ช์ในครม", "Lankash Necron.", {"/v1/models": '{"object":"list","data":[{"id":"small-q5","object":"model"},{"id":"voice-en","object":"model"}]}\n',
                                                         "/api/models/capabilities": '{"data":[{"id":"small-q5","capabilities":["FLAG_TRANSCRIPT"],"backend":"whisper"},{"id":"voice-en","capabilities":["FLAG_TTS"],"backend":"piper"}]}'},
                    (404, '{"error":{"code":404,"message":"model \\"{model}\\" not found. To see available models, call GET /v1/models","type":"invalid_request_error"}}\n'),
                    (401, '{"error":{"code":401,"message":"An authentication key is required","type":"invalid_request_error"}}'),
                    (404, '{"error":{"code":404,"message":"Resource not found","type":""}}\n'), answer='{"text":"{text}","language":"th","duration":1.7599999904632568}\n'),
    "vllm": Kind("ล้างแค่ ในคร้ม", " Lancash, Necrone.", {"/v1/models": VLLM},
                 (404, '{"error":{"message":"The model `{model}` does not exist. Valid aliases: openai/whisper-tiny.","type":"NotFoundError","param":"model","code":404}}'),
                 (401, '{"error":"Unauthorized"}'), headers=UVICORN, answer='{"text":"{text}","usage":{"type":"duration","seconds":2}}'),
    "whisperasr": Kind("หลังแค่ช์ในคลม", "long cash in Chrome.", {"/v1/models": WHISPERASR}, None,
                       (401, '{"error":{"message":"Invalid or missing API key","type":"invalid_request_error","param":null,"code":"invalid_api_key"}}'),
                       (404, '{"error":{"message":"Not Found","type":"invalid_request_error","param":null,"code":null}}'), headers=UVICORN, answer='{"text":"{text}","usage":{"type":"duration","seconds":2}}',
                       nameless=(400, '{"error":{"message":"model: Field required","type":"invalid_request_error","param":"model","code":null}}')),
    "parakeet": Kind("Lang cash ne chrome.", "Lang cash ne chrome.", {"/v1/models": '{"object":"list","data":[{"id":"parakeet-tdt-0.6b","object":"model","owned_by":"nvidia","loaded":true}]}\n'}, lost=(404, "404 page not found\n")),
    "openai": Kind("ล้าง cache ใน Chrome", "ล้าง cache ใน Chrome", {"/v1/models": '{"object":"list","data":[{"id":"gpt-6.1-terra","object":"model"},{"id":"gpt-transcribe","object":"model"},{"id":"tts-2","object":"model"}]}'},
                   (404, '{"error":{"message":"The model `{model}` does not exist or you do not have access to it.","type":"invalid_request_error","param":null,"code":"model_not_found"}}'),
                   (401, '{"error":{"message":"Incorrect API key provided: sk-made-***test. You can find your API key at https://platform.openai.com/account/api-keys.",'
                         '"type":"invalid_request_error","code":"invalid_api_key","param":null},"status":401}'),
                   answer='{"text":"{text}","languages":[{"code":"th"}],"usage":{"type":"tokens","input_tokens":14,"input_token_details":{"text_tokens":0,"audio_tokens":14},"output_tokens":45,"total_tokens":59}}'),
    "openrouter": Kind("ล้าง cache ใน Chrome", "ล้าง cache ใน Chrome.", {"/v1/models": OPENROUTER}, (404, '{"error":{"message":"No endpoints found for {model}.","code":404}}'),
                       (401, '{"error":{"message":"Invalid API key: this is not an OpenRouter API key. OpenRouter keys start with \\"sk-or-\\".","code":401}}'),
                       answer='{"text":"{text}","usage":{"seconds":{seconds},"cost":{cost}}}'),
}
A_DOLLAR_BUYS = 36_000                                  # seconds of sound, at OpenRouter


@dataclass
class Trouble:
    """What it answers instead."""
    status: int
    body: Any
    headers: Mapping[str, str] = field(default_factory=dict)


@dataclass
class Asked:
    fields: dict[str, list[str]]
    sound: bytes
    headers: dict[str, str]
    order: list[str]


class StandIn:
    def __init__(self, kind: str = "openai", *, key: str = "", says: str | Callable[[Asked], str] = "", late: float | list[float] = 0.0, idle: float = 0.0, loading: int = 0,
                 trouble: list[Trouble | None] | None = None):
        """says: what it hears when the sound is not the test sentence. late: seconds for an answer, or for one after the other; at home it does one thing at a
        time. idle: after so many seconds of silence it hangs up, and tells nobody. loading: so many times it is not ready yet. trouble: what goes wrong first,
        one after the other; None: nothing."""
        self.kind, self.name, self.key, self.says = KINDS[kind], kind, key, says
        self._late, self._idle, self.loading, self.trouble = late, idle, loading, trouble or []
        self.asked: list[Asked] = []
        self.looked: list[str] = []
        self.gone = 0                                   # times that somebody has hung up before the answer
        self.lines = 0                                  # connections that were opened
        self._used: dict[int, float] = {}
        self._one = asyncio.Lock()

    async def start(self, ssl_context: Any = None, port: int = 0) -> StandIn:
        app = web.Application(client_max_size=64 * 1024 * 1024)
        app.router.add_route("*", "/{path:.*}", self._serve)
        self._runner = web.AppRunner(app, keepalive_timeout=600, handler_cancellation=True, shutdown_timeout=0.2)
        await self._runner.setup()
        make = self._runner.server.__call__

        def count() -> Any:
            self.lines += 1
            return make()
        self._server = await asyncio.get_running_loop().create_server(count, "127.0.0.1", port, ssl=ssl_context)
        self.port = self._server.sockets[0].getsockname()[1]
        self.address = f"{'https' if ssl_context else 'http'}://127.0.0.1:{self.port}/v1"
        return self

    async def stop(self) -> None:
        self._server.close()
        await self._runner.cleanup()

    async def __aenter__(self) -> StandIn:
        return await self.start()

    async def __aexit__(self, *_: object) -> None:
        await self.stop()

    def _answer(self, status: int, body: str, headers: Mapping[str, str] = {}, **fill: Any) -> web.Response:
        for k, v in fill.items():
            body = body.replace("{" + k + "}", str(v))
        kind = JSON if body.lstrip()[:1] in "{[" else "text/html" if body.lstrip()[:1] == "<" else PLAIN
        return web.Response(status=status, body=body.encode("utf-8", "surrogatepass"), headers={"Content-Type": kind, **self.kind.headers, **headers})

    async def _serve(self, request: web.Request) -> web.StreamResponse:
        line, now = id(request.transport), time.monotonic()
        if self._idle and now - self._used.pop(line, now) > self._idle:
            request.transport.abort()                   # type: ignore[union-attr]
            return web.Response()
        try:
            return await (self._look(request) if request.method == "GET" else self._listen(request))
        except asyncio.CancelledError:
            self.gone += 1
            raise
        finally:
            self._used[line] = time.monotonic()

    def _refused(self, request: web.Request) -> web.Response | None:
        if self.key and request.headers.get("Authorization") != f"Bearer {self.key}":
            return self._answer(*self.kind.keyless)
        if self.loading:
            self.loading -= 1
            return self._answer(503, '{"error":{"message":"Loading model","type":"unavailable_error","code":503}}')
        return None

    async def _look(self, request: web.Request) -> web.Response:
        self.looked.append(request.path_qs)
        if no := self._refused(request):
            return no
        there = self.kind.lists.get(request.path)
        return self._answer(200, there) if there else self._answer(*self.kind.lost, path=request.path)

    async def _listen(self, request: web.Request) -> web.Response:
        form = await request.post()
        fields = {k: [v for v in form.getall(k) if isinstance(v, str)] for k in form if k != "file"}
        file = form.get("file")
        asked = Asked(fields, _pcm(file.file.read()) if isinstance(file, web.FileField) else b"", dict(request.headers), list(form))
        self.asked.append(asked)
        if no := self._refused(request):
            return no
        if self.trouble and (t := self.trouble.pop(0)):
            return self._answer(t.status, t.body if isinstance(t.body, str) else json.dumps(t.body), t.headers)
        if request.path != self.kind.door:
            return self._answer(*self.kind.lost, path=request.path)
        if complaint := self._complaint(fields, asked.sound):
            return self._answer(*complaint)
        model = fields.get("model", [""])[0]
        if not model and self.kind.nameless:
            return self._answer(*self.kind.nameless)
        known = "".join(self.kind.lists.values())
        if self.kind.strange and f'"{model}"' not in known:
            return self._answer(*self.kind.strange, model=model)
        late = self._late.pop(0) if isinstance(self._late, list) and self._late else self._late or 0.0
        if self.name in ("openai", "openrouter"):
            await asyncio.sleep(late)
        else:
            async with self._one:
                await asyncio.sleep(late)
        text = self._hears(asked)
        seconds = len(asked.sound) / 32000
        return self._answer(200, self.kind.answer, text=text, seconds=seconds, cost=f"{seconds / A_DOLLAR_BUYS:.10f}")

    def _hears(self, asked: Asked) -> str:
        thai = "th" in asked.fields.get("language", []) + asked.fields.get("languages[]", [])
        if asked.sound == spoken():
            return self.kind.heard if thai else self.kind.guessed
        if asked.sound == begun():
            return "ล้าง"
        text = self.says(asked) if callable(self.says) else self.says
        return json.dumps(text, ensure_ascii=True)[1:-1]

    def _complaint(self, fields: dict[str, list[str]], sound: bytes) -> tuple[int, str] | None:
        """What each of them does not take."""
        languages = fields.get("language", []) + fields.get("languages[]", [])
        if not sound:
            return 400, '{"error":{"message":"Failed to load image or audio file","type":"invalid_request_error","param":null,"code":null}}'
        if self.name in ("llamacpp", "openai", "openrouter") and fields.get("response_format") != ["json"]:
            return 400, '{"error":{"code":400,"message":"Only \'json\' response_format is supported for transcription","type":"invalid_request_error"}}'
        if self.name == "openai" and "language" in fields:
            return 400, '{"error":{"message":"Unsupported parameter: \'language\' is not supported with this model. Use \'languages\' instead.","type":"invalid_request_error","param":"language","code":"unsupported_parameter"}}'
        if self.name == "openrouter" and not isinstance(json.loads(fields.get("provider", ["{}"])[0]), dict):
            return 400, '{"error":{"message":"provider must be an object","code":400}}'
        if any(not re.fullmatch(r"th|en", x) for x in languages):
            return (500, "Internal Server Error") if self.name == "speaches" else (400, f'{{"error":{{"message":"unsupported language \\"{languages[0]}\\", use an ISO 639-1 code such as \\"en\\"","type":"invalid_request_error","param":null,"code":null}}}}')
        return None


def _pcm(file: bytes) -> bytes:
    """All of them want sound that says what it is."""
    try:
        with wave.open(io.BytesIO(file)) as w:
            return w.readframes(w.getnframes()) if (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, 16000) else b""
    except (wave.Error, EOFError):
        return b""


async def raw(*replies: bytes | float) -> tuple[asyncio.Server, str]:
    """Answers whatever is asked with these bytes exactly as they are (a number: wait so long), and hangs up. Without any it only hangs up."""
    async def serve(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        try:
            head = await r.readuntil(b"\r\n\r\n")
            await r.readexactly(next((int(h.split(b":")[1]) for h in head.split(b"\r\n") if h.lower().startswith(b"content-length")), 0))
            for p in replies:
                if isinstance(p, bytes):
                    w.write(p)
                    await w.drain()
                else:
                    await asyncio.sleep(p)
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            w.close()
    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    return server, f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/v1"
