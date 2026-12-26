"""The AI behind Tandem, reached through the person's own Claude Code sign-in.

One long-lived Claude session with no tools: we send a picture and a few lines of
text, it streams back action lines. The session is started before it is needed,
because the first request of a new process is slower than the rest.

Measured from the target machine (Dec 2026, 1920x1080 picture, five action lines):
Opus 5.6 at low effort starts answering after about 1.5 s and hit 70 of 70 click
targets, faster and at least as exact as every other model, so it is the default.
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import AsyncIterator, Callable, Protocol, Sequence

from ..paths import cache_dir


@dataclass(frozen=True)
class Profile:
    model: str
    effort: str


PROFILES = {
    "standard": Profile("claude-opus-5-6", "low"),
    "careful": Profile("claude-opus-5-6", "medium"),
    "light": Profile("claude-haiku-5-5", "low"),
}

OLDEST_PROGRAM = (2, 1, 354)            # the first Claude Code that knows the 5.6 models
NO_LINE, BUSY = 4, 6                    # tries of the program without an answer: after about 4 s, and after 18 s when Claude is busy
WARM_UP = "This is a connection check, not a request. Reply with exactly: done"


class BrainError(Exception):
    """Something the person has to know about.

    code: signed_out | limit | overloaded | network | refused | no_program | too_long | unknown
    """

    def __init__(self, code: str, message: str = "", resets_at: int | None = None):
        super().__init__(message or code)
        self.code, self.resets_at = code, resets_at


@dataclass
class Usage:
    pictures: int = 0                   # in this conversation
    tokens: int = 0                     # size of the conversation at the last answer
    limit: str = ""                     # five_hour | seven_day | ...
    used: float | None = None           # 0..1 of that limit, when the service says so
    resets_at: int | None = None
    warning: bool = False


class Brain(Protocol):
    usage: Usage

    async def start(self) -> None: ...
    def ask(self, text: str, pictures: Sequence[bytes] = ()) -> AsyncIterator[str]: ...
    async def interrupt(self) -> None: ...
    async def close(self) -> None: ...

    @property
    def healthy(self) -> bool: ...


# ---------------------------------------------------------------- finding the program


def _version(path: str) -> tuple[int, ...] | None:
    try:
        out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=15).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.match(r"\s*(\d+)\.(\d+)\.(\d+)", out)
    return tuple(int(x) for x in m.groups()) if m else None


def find_program() -> str:
    """The newest suitable Claude Code: the one named in TANDEM_CLAUDE, the SDK's own copy, or the installed one."""
    import claude_agent_sdk

    named = os.environ.get("TANDEM_CLAUDE")
    bundled = Path(claude_agent_sdk.__file__).parent / "_bundled" / "claude"
    found = [named] if named else []
    found += [str(bundled), shutil.which("claude") or "", str(Path.home() / ".local/bin/claude")]
    too_old = None
    for path in dict.fromkeys(p for p in found if p):
        if not os.access(path, os.X_OK):
            continue
        v = _version(path)
        if v and v >= OLDEST_PROGRAM:
            return path
        too_old = too_old or (v and ".".join(map(str, v)))
    raise BrainError("no_program", f"Claude Code {too_old} is too old" if too_old else "Claude Code was not found")


def sign_in(program: str) -> tuple[bool, float | None]:
    """Whether the person is signed in to Claude, and until when (seconds since 1970)."""
    try:
        out = subprocess.run([program, "auth", "status", "--json"], capture_output=True, text=True, timeout=20).stdout
        d = json.loads(out)
        ends = d.get("loginExpiresAt")
        return bool(d.get("loggedIn")), datetime.fromisoformat(ends).timestamp() if ends else None
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
        return True, None       # not able to tell; the first request will show


def clean_environment() -> None:
    """Forget settings inherited from another Claude session or a developer's shell.

    Tandem may be started from a terminal inside another Claude program. Its variables
    would change how our own session signs in, and a stray API key would be billed.
    """
    keep = {"CLAUDE_CONFIG_DIR", "CLAUDE_CODE_OAUTH_TOKEN"}
    for k in list(os.environ):
        if re.match(r"(CLAUDE|ANTHROPIC)", k) and k not in keep:
            del os.environ[k]


# ---------------------------------------------------------------- the real thing


@dataclass
class _Turn:
    pieces: asyncio.Queue = field(default_factory=asyncio.Queue)   # str, or None at the end
    ended: asyncio.Event = field(default_factory=asyncio.Event)
    error: BrainError | None = None
    interrupted: bool = False


class ClaudeBrain:
    def __init__(self, system: str, profile: str = "standard", *, on_usage: Callable[[Usage], None] | None = None,
                 warm_up: bool = True, cwd: Path | None = None):
        self.system, self.profile = system, PROFILES[profile]
        self.on_usage, self.warm_up = on_usage, warm_up
        self.usage = Usage()
        self.cwd = cwd
        self._client = None
        self._reader: asyncio.Task | None = None
        self._turn: _Turn | None = None
        self._dead: BrainError | None = None
        self._stderr: list[str] = []
        self._warming: asyncio.Task | None = None
        self._chores: set[asyncio.Task] = set()
        self.last_used = time.monotonic()

    @property
    def healthy(self) -> bool:
        return self._client is not None and self._dead is None

    async def start(self) -> None:
        from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient

        program = await asyncio.to_thread(find_program)
        cwd = self.cwd or cache_dir() / "empty"
        cwd.mkdir(parents=True, exist_ok=True)      # the session names its folder to the AI: give it a neutral one
        options = ClaudeAgentOptions(
            model=self.profile.model,
            effort=self.profile.effort,
            system_prompt=self.system,
            tools=[], allowed_tools=[], mcp_servers={}, strict_mcp_config=True,
            setting_sources=[], skills=[], plugins=[],
            permission_mode="dontAsk",
            include_partial_messages=True,
            verbatim_prompts=True,                  # "/clear" typed by the person is text, not a command
            cli_path=program,
            cwd=str(cwd),
            max_buffer_size=16 * 1024 * 1024,
            stderr=self._on_stderr,
            extra_args={"no-session-persistence": None},
            env={
                "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
                "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
                "ENABLE_CLAUDEAI_MCP_SERVERS": "false",         # none of the account's mail or files
                "ENABLE_TOOL_SEARCH": "false",
                "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",  # saves up to 0.8 s before the first request
                "DISABLE_AUTO_COMPACT": "1",                    # we start a fresh session ourselves
                "CLAUDE_AGENT_SDK_CLIENT_APP": "tandem-desktop/1.0",
            },
        )
        self._client = ClaudeSDKClient(options)
        try:
            await self._client.connect()
        except Exception as e:                      # when its program does not answer the SDK raises no error of its own kind
            self._client = None
            raise self._explain(str(e)) from e
        self._reader = asyncio.create_task(self._read(), name="brain-read")
        if self.warm_up:
            self._warming = asyncio.create_task(self._warm(), name="brain-warm")

    async def _warm(self) -> None:
        """One tiny exchange, so that the connection is open and the system prompt cached before the first request."""
        try:
            async for _ in self._ask(WARM_UP, ()):
                pass
        except BrainError:
            pass        # the real request will meet the same problem and report it

    def _on_stderr(self, line: str) -> None:
        self._stderr = (self._stderr + [line])[-20:]

    # ---- reading

    async def _read(self) -> None:
        from claude_agent_sdk import AssistantMessage, RateLimitEvent, ResultMessage, SystemMessage
        from claude_agent_sdk.types import StreamEvent

        error: BrainError | None = None
        try:
            async for m in self._client.receive_messages():
                t = self._turn
                if isinstance(m, StreamEvent):
                    e = m.event
                    if t and e.get("type") == "content_block_delta" and e["delta"].get("type") == "text_delta":
                        t.pieces.put_nowait(e["delta"]["text"])
                    elif e.get("type") == "message_start":
                        u = e["message"].get("usage") or {}
                        self.usage.tokens = sum(u.get(k) or 0 for k in (
                            "input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
                elif isinstance(m, AssistantMessage):
                    if m.error:
                        text = " ".join(getattr(b, "text", "") for b in m.content)
                        error = self._explain(f"{m.error}: {text}")
                elif isinstance(m, RateLimitEvent):
                    self._on_limit(m.rate_limit_info)
                elif isinstance(m, SystemMessage) and m.subtype == "api_retry":
                    # The program goes on trying for several minutes by itself. Nobody sits in front of a bar that long.
                    status = m.data.get("error_status")
                    if (m.data.get("attempt") or 0) >= (BUSY if status else NO_LINE):
                        self._fail(self._explain(f"{status}: {m.data.get('error')}") if status else BrainError("network", "no connection to Claude"))
                elif isinstance(m, ResultMessage):
                    if t:
                        if not t.interrupted:
                            if m.is_error or error:
                                t.error = error or self._explain(
                                    " ".join([str(m.api_error_status or ""), m.result or "", *(m.errors or [])]))
                            elif m.stop_reason == "refusal":
                                t.error = BrainError("refused")
                        self._end(t)
                    error = None
            self._fail(self._explain("the program ended " + " ".join(self._stderr[-3:])))
        except asyncio.CancelledError:
            raise
        except Exception as e:                      # a broken pipe or an unreadable message ends this session
            self._fail(self._explain(f"{e} " + " ".join(self._stderr[-3:])))

    def _end(self, t: _Turn) -> None:
        t.pieces.put_nowait(None)
        t.ended.set()
        if self._turn is t:
            self._turn = None

    def _fail(self, error: BrainError) -> None:
        self._dead = error
        if t := self._turn:
            t.error = t.error or error
            self._end(t)

    def _on_limit(self, info) -> None:
        u = self.usage
        u.limit, u.resets_at = info.rate_limit_type or "", info.resets_at
        u.used = info.utilization if info.utilization is not None else u.used
        u.warning = info.status != "allowed"
        if self.on_usage:
            self.on_usage(u)

    def _explain(self, text: str) -> BrainError:
        low = text.lower()
        code = "unknown"
        if re.search(r"authenticat|log ?in|login|logged|oauth|\b401\b|not signed", low):
            code = "signed_out"
        elif re.search(r"rate.?limit|usage limit|hit your|limit reached|\b429\b|billing|credit", low):
            code = "limit"
        elif re.search(r"overloaded|\b529\b|\b50[0234]\b|server_error|unavailable", low):
            code = "overloaded"
        elif re.search(r"prompt is too long|too many|context", low):
            code = "too_long"
        elif re.search(r"network|connect|timed? ?out|dns|socket|fetch|econn|enotfound|getaddrinfo", low):
            code = "network"
        elif re.search(r"not found|no such file|cli", low) and "claude" in low:
            code = "no_program"
        return BrainError(code, text.strip()[:400], self.usage.resets_at if code == "limit" else None)

    # ---- asking

    async def ask(self, text: str, pictures: Sequence[bytes] = ()) -> AsyncIterator[str]:
        """Send one message with JPEG pictures and yield the answer as it is written. Ends early, without error,
        when interrupted."""
        if self._warming and not self._warming.done() and self._turn:
            # Someone is already asking for real: do not let them wait for our own small talk.
            await self.interrupt()
        async for piece in self._ask(text, pictures):
            yield piece

    async def _ask(self, text: str, pictures: Sequence[bytes]) -> AsyncIterator[str]:
        if self._turn:
            await self._finish_previous()
        if self._dead or not self._client:
            raise self._dead or BrainError("unknown", "not started")
        content: list[dict] = [{"type": "text", "text": text}]
        for p in pictures:
            content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                        "data": base64.b64encode(p).decode()}})
            self.usage.pictures += 1
        turn = self._turn = _Turn()
        self.last_used = time.monotonic()

        async def one():
            yield {"type": "user", "message": {"role": "user", "content": content}, "parent_tool_use_id": None}

        try:
            try:
                await self._client.query(one())
            except Exception as e:
                self._fail(self._explain(str(e)))
            while (piece := await turn.pieces.get()) is not None:
                if turn.interrupted:
                    return
                yield piece
            if turn.error and not turn.interrupted:
                raise turn.error
        finally:
            # Whoever asked has gone away (a new instruction, a stop, the answer is complete enough): end the answer too.
            if not turn.ended.is_set() and not turn.interrupted:
                turn.interrupted = True
                self._chores.add(t := asyncio.create_task(self._send_interrupt()))
                t.add_done_callback(self._chores.discard)

    async def _finish_previous(self) -> None:
        """An answer is still running: stop it and wait until the program has closed it."""
        t = self._turn
        if t is None:
            return
        await self.interrupt()                      # does nothing when it is already on its way out
        try:
            await asyncio.wait_for(t.ended.wait(), 3)
        except asyncio.TimeoutError:
            self._fail(BrainError("unknown", "the program did not stop its last answer"))

    async def interrupt(self) -> None:
        """Stop the running answer. What was already yielded stays part of the conversation."""
        t = self._turn
        if t is None or t.interrupted or not self._client:
            return
        t.interrupted = True
        t.pieces.put_nowait("")                     # wake the reader of this answer
        await self._send_interrupt()

    async def _send_interrupt(self) -> None:
        try:
            await asyncio.wait_for(self._client.interrupt(), 3)
        except Exception as e:
            self._fail(self._explain(f"interrupt failed: {e}"))

    async def close(self) -> None:
        for task in (self._warming, self._reader):
            if task:
                task.cancel()
        if t := self._turn:                             # first of all: whoever waits for an answer need not wait until it has left
            t.interrupted = True
            self._end(t)
        if self._client:
            client, self._client = self._client, None
            try:
                await asyncio.wait_for(client.disconnect(), 4)
            except Exception:
                pass    # it is leaving either way


# ---------------------------------------------------------------- for tests


class ScriptedBrain:
    """Answers from a list or a function, at the speed of a real model, without any AI."""

    def __init__(self, answers, *, first_delay: float = 0.0, per_line: float = 0.0):
        self.answers, self.first_delay, self.per_line = answers, first_delay, per_line
        self.usage = Usage()
        self.asked: list[tuple[str, tuple[bytes, ...]]] = []
        self._stop = asyncio.Event()
        self.closed = False
        self.last_used = time.monotonic()

    healthy = True

    async def start(self) -> None:
        pass

    async def _nap(self, seconds: float) -> bool:
        """True when interrupted during the nap."""
        try:
            await asyncio.wait_for(self._stop.wait(), max(seconds, 0.0001))
            return True
        except asyncio.TimeoutError:
            return False

    async def ask(self, text: str, pictures: Sequence[bytes] = ()) -> AsyncIterator[str]:
        self._stop = asyncio.Event()
        self.asked.append((text, tuple(pictures)))
        self.usage.pictures += len(pictures)
        answer = self.answers(text) if callable(self.answers) else (self.answers.pop(0) if self.answers else "done\n")
        if isinstance(answer, BrainError):
            raise answer
        if await self._nap(self.first_delay):
            return
        for line in answer.splitlines(keepends=True):
            if await self._nap(self.per_line):
                return
            yield line

    async def interrupt(self) -> None:
        self._stop.set()

    async def close(self) -> None:
        self.closed = True
