"""Who turns speech into words besides us: the finished code against the real programs that people run at home, in the place of the played ones
(tests/ways/fake_hearing.py). Each is started as its manual says and connected with nothing but its address. Then its model is put away, it gets two
sentences at once, and it is killed in the middle of one and comes back.

    KHUBIN_REAL_DESKTOP=yes python -m tests.real.hearers ollama llamacpp speaches whispercpp localai [--aloud]          Ubuntu, with Docker
    KHUBIN_REAL_DESKTOP=yes python -m tests.real.hearers recipe [--aloud]       Windows or a Mac: llama.cpp, word for word as we tell people to do it

--aloud: also from the sound to what the AI is told, with the real ears (their model in KHUBIN_MODELS) and the real core.
Only for throw-away machines: it installs programs and fetches 1 to 8 GB for each of them.
"""
from __future__ import annotations

import asyncio
import os
import socket
import subprocess
import sys
import tempfile
import time
import traceback
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable

import aiohttp
import numpy as np

HOME = Path(tempfile.mkdtemp(prefix="khubin-"))
os.environ |= {"KHUBIN_HOME": str(HOME), "PYTHONUTF8": "1"}

from khubin import host  # noqa: E402
from khubin.core.hearing import Hearing  # noqa: E402
from khubin.core.settings import Settings  # noqa: E402
from khubin.core.ways import hearers  # noqa: E402
from khubin.core.ways.transcribe import ENOUGH, SAYS, alike, length  # noqa: E402
from tests.test_ears_sounds import CLEAR_THE_CACHE, STOP_FIRST  # noqa: E402

WINDOWS, MAC = sys.platform == "win32", sys.platform == "darwin"
ALOUD = "--aloud" in sys.argv


@dataclass(frozen=True)
class Program:
    """One of them, in the words of a shell."""
    port: int
    get: str                            # fetches it, and starts it when there is no more to `start` than that
    fetch: str = ""                     # its model, when it has none by itself
    start: str = "docker start hears"
    stop: str = "docker kill hears"
    asleep: str = ""                    # puts its model away, as it does by itself after some minutes
    model: str = ""                     # to be chosen when it offers several
    welcome: str = ""                   # by itself it answers only its own computer. This lets others in
    listed: bool = True                 # it says of a model that this one hears: only then somebody is offered a program that runs already
    locked: str = ""                    # started like that it wants the key KEY
    log: str = "docker logs --tail 30 hears"


KEY = "a-word-of-our-own"
DOCKER = "docker rm -f hears >/dev/null 2>&1; docker run -d --name hears -p {0}:{0} "
RECIPE = "llama-server -hf ggml-org/Qwen3-ASR-1.7B-GGUF -c 4096 --host 0.0.0.0 --port 8080"
PROGRAMS = {
    "ollama": Program(11434, "curl -fsSL https://ollama.com/install.sh | sh", "ollama pull gemma4:e2b", "sudo systemctl start ollama", "sudo systemctl stop ollama", "ollama stop gemma4:e2b",
                      log="systemctl status ollama --no-pager; journalctl -u ollama --no-pager -n 60",
                      welcome="sudo mkdir -p /etc/systemd/system/ollama.service.d && printf '[Service]\\nEnvironment=OLLAMA_HOST=0.0.0.0\\n' | "
                              "sudo tee /etc/systemd/system/ollama.service.d/lan.conf && sudo systemctl daemon-reload && sudo systemctl restart ollama"),
    "llamacpp": Program(8080, DOCKER.format(8080) + "-v hub:/root/.cache ghcr.io/ggml-org/llama.cpp:server -hf ggml-org/Qwen3-ASR-0.6B-GGUF -c 4096 --host 0.0.0.0 --port 8080 "
                                                    "--sleep-idle-seconds 15", asleep="sleep 18", locked=f" --api-key {KEY}"),
    "speaches": Program(8000, DOCKER.format(8000) + "-e STT_MODEL_TTL=15 ghcr.io/speaches-ai/speaches:latest-cpu",
                        "curl -sS -X POST http://127.0.0.1:8000/v1/models/Systran/faster-whisper-small", asleep="sleep 18"),
    # A processor alone needs 5 seconds with "small" in these two, and then nobody is taken
    "whispercpp": Program(8080, "mkdir -p /tmp/hears && curl -sfL -o /tmp/hears/base.bin https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base-q5_1.bin && "
                                + DOCKER.format(8080) + "-v /tmp/hears:/models ghcr.io/ggml-org/whisper.cpp:main 'whisper-server --host 0.0.0.0 -m /models/base.bin'", listed=False),
    "localai": Program(8080, DOCKER.format(8080) + "localai/localai:latest run whisper-base-q5_1",
                       asleep="curl -sS -X POST http://127.0.0.1:8080/backend/shutdown -H 'Content-Type: application/json' -d '{\"model\": \"whisper-base-q5_1\"}'",
                       locked=f" --api-keys {KEY}"),
    "recipe": Program(8080, "winget install llama.cpp --source winget" if WINDOWS else "brew install llama.cpp", start=RECIPE, stop="taskkill /F /IM llama-server.exe" if WINDOWS else "killall -9 llama-server",
                      locked=f" --api-key {KEY}"),
}
failed: list[str] = []


def check(what: str, good: Any, more: Any = "") -> bool:
    print(f"{'ok  ' if good else 'FAIL'} {what}{f': {more}' if more != '' else ''}", flush=True)
    if not good:
        failed.append(what)
    return bool(good)


def note(what: str, more: Any) -> None:
    print(f"     {what}: {more}", flush=True)


def sh(line: str, seconds: float = 900) -> str:
    """As somebody types it. Its last words."""
    print(f"$ {line}", flush=True)
    r = subprocess.run(line, shell=True, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=seconds)
    said = r.stdout.decode("utf-8", "replace").strip()[-6000:]
    if r.returncode:
        print(f"  ended with {r.returncode}: {said}", flush=True)
    return said


def start(p: Program) -> None:
    """The recipe's program stays in its terminal, the others come back at once."""
    if p.start.startswith("llama-server"):
        print(f"$ {p.start}", flush=True)
        with open("hearer.log", "ab") as f:
            subprocess.Popen(p.start, shell=True, stdin=subprocess.DEVNULL, stdout=f, stderr=f, env=new_terminal())
    else:
        sh(p.start)


def new_terminal() -> dict[str, str]:
    """What a terminal has that is opened now: winget has changed the PATH, but not that of whoever runs already."""
    if not WINDOWS:
        return dict(os.environ)
    import winreg
    places = (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"), (winreg.HKEY_CURRENT_USER, "Environment")
    paths = []
    for root, key in places:
        with winreg.OpenKey(root, key) as k:
            paths.append(os.path.expandvars(winreg.QueryValueEx(k, "Path")[0]))
    return {**os.environ, "PATH": ";".join(paths)}


def in_the_network() -> str:
    """The address of this computer for the others in its network. Nothing is sent."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("10.255.255.255", 9))
        return s.getsockname()[0]


async def until(true: Callable[[], Any], seconds: float) -> bool:
    end = time.monotonic() + seconds
    while not true() and time.monotonic() < end:
        await asyncio.sleep(0.02)
    return bool(true())


async def answers(p: Program, seconds: float) -> float:
    """Until somebody answers there at all, whatever they say. Seconds, or 0."""
    t = time.monotonic()
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=3)) as s:
        while time.monotonic() - t < seconds:
            try:
                async with s.get(f"http://127.0.0.1:{p.port}/v1/models") as r:
                    await r.read()
                    return time.monotonic() - t
            except (aiohttp.ClientError, asyncio.TimeoutError):
                await asyncio.sleep(0.3)
    return 0.0


def quiet(seconds: float) -> np.ndarray:
    """The faint noise of a room."""
    return (np.random.default_rng(1).standard_normal(int(seconds * 16000)) * 30).astype("<i2")


STOP = "หยุดก่อน"
LONG = np.concatenate([CLEAR_THE_CACHE, quiet(0.35), CLEAR_THE_CACHE, quiet(0.35), CLEAR_THE_CACHE])
SENTENCES = {"the test sentence": (CLEAR_THE_CACHE, SAYS), "a short one": (STOP_FIRST, STOP), "a long one": (LONG, " ".join([SAYS] * 3)),
             "the test sentence again": (np.concatenate([quiet(0.1), CLEAR_THE_CACHE]), SAYS)}         # not the very same sound: llama.cpp knows that by heart


class Person:
    """Somebody who has the settings open: what they do, and what they read."""

    def __init__(self) -> None:
        self.settings, self.steps, self.said, self.jobs = Settings(), [], [], set()                # steps: on the page, said: in the bar
        self.settings.set("language", "th")
        self.hearing = Hearing(self.settings, self._reads, self.settings.set, self._later, self.said.append)

    def _reads(self, **_told: Any) -> None:
        if (step := self.hearing.facts()["ai_says"]) and step not in self.steps[-1:]:
            self.steps.append(step)

    def _later(self, work: Any) -> asyncio.Task:
        t = asyncio.create_task(work)
        self.jobs.add(t)
        t.add_done_callback(self.jobs.discard)
        return t

    async def does(self, seconds: float = 200, **wish: Any) -> dict:
        """One press on the page. How it ended."""
        self.hearing.do(wish)
        await until(lambda: not self.jobs, seconds)
        return self.hearing.told()["said"] or {}

    async def connects(self, address: str, model: str = "", key: str = "") -> dict:
        """Types the address, and presses the model when it is asked for one."""
        self.steps.clear()
        said = await self.does(do="connect", way="other", address=address, key=key, model="")
        if said.get("code") == "model":
            offered = self.hearing.facts()["choices"]
            note("it offers", offered)
            said = await self.does(do="connect", way="other", address=address, key=key, model=model or offered[0])
        return said

    @property
    def trouble(self) -> str:
        return self.hearing.told()["trouble"]

    @property
    def slow(self) -> bool:
        """It needs so long for a sentence that ours count now and then, as on GitHub's Macs, where nothing helps the processor. That is as it should be."""
        return self.settings["hearing"]["of"]["other"]["seconds"] > 1.7

    async def asks(self, sound: np.ndarray, own: str) -> tuple[str | None, float]:
        """What counts of its answer, and how long that took."""
        t = time.monotonic()
        return await self.hearing.ask(sound.tobytes(), own), time.monotonic() - t

    async def is_heard_again(self) -> None:
        """After a sentence that came too late it is woken, and then all is well."""
        if self.trouble:
            use = self.hearing._in_use()
            await until(lambda: not use.waking, 95)
            words, took = await self.asks(*SENTENCES["the test sentence"])
            check("after a sentence that came too late it hears again", words, f"{took:.2f} s, {self.trouble}")


# ---------------------------------------------------------------- the parts


async def without_a_model(p: Program, me: Person) -> None:
    """As it is right after it was installed."""
    if p.fetch:
        said = await me.connects(f"127.0.0.1:{p.port}")
        check("without a model the page says what it lacks", (said["says"], said["fix"]) == tuple(x[0] for x in hearers.NO_MODEL), said)
        sh(p.fetch)


async def connected(p: Program, me: Person) -> bool:
    """Nothing but the address, while it may still be fetching its model."""
    t = time.monotonic()
    said = {}
    while not said.get("ok") and time.monotonic() - t < 300:
        said = await me.connects(f"127.0.0.1:{p.port}", p.model)
        note(f"after {time.monotonic() - t:.1f} s they read", [*me.steps, said.get("says"), said.get("fix")])
        if p.start == RECIPE and said.get("fix") == hearers.QUICKER[0]:
            note("without a graphics card that is what they shall read", "on with the smaller one")
            sh(p.stop)
            p = PROGRAMS["recipe"] = replace(p, start=RECIPE.replace("1.7B", "0.6B"))
            start(p)
        await asyncio.sleep(5)
    about = me.settings["hearing"]["of"].get("other", {})
    if not check("connected with nothing but the address", said.get("ok"), about or said):
        return False
    check("it has heard Thai", alike(said["says"].partition("“")[2].partition("”")[0]) >= ENOUGH, said["says"])
    offered = [(a, m) for a, _name, m in await hearers.nearby()]
    check("on this computer it is found by itself" if p.listed else "it does not say what it can do, so nobody is offered it",
          ((about["address"], about["model"]) in offered) == p.listed, offered)
    return True


async def asked(p: Program, me: Person) -> None:
    for name, (sound, own) in SENTENCES.items():
        words, took = await me.asks(sound, own)
        most = hearers.patience(length(sound.tobytes()), me.settings["hearing"]["of"]["other"]["seconds"])
        # What has lost a part of a sentence does not count: a small Whisper says this one once, and not three times
        check(f"{name} ({length(sound.tobytes()):.1f} s): in time, and to be believed", words or sound is LONG and not me.trouble or me.slow and took < most + 0.3,
              f"{took:.2f} s of {most:.1f}: {words!r} {me.trouble}")
        await me.is_heard_again()
    for name, sound, own in (("the noise of a room", quiet(2), "ฮัลโหล"), ("nothing at all", np.zeros(16000, "<i2"), "ครับ")):
        words, took = await me.asks(sound, own)
        note(f"{name}, in which ours has heard {own!r}", f"{took:.2f} s: {words!r}")
    await asyncio.sleep(6)                              # it has hung up by now, and told nobody
    words, took = await me.asks(*SENTENCES["the test sentence"])
    check("after a silence in which it has hung up", words, f"{took:.2f} s: {words!r}")


async def put_away(p: Program, me: Person) -> None:
    """The first sentence after some minutes: with wake(), as the microphone opens, and without."""
    if not p.asleep:
        return
    use = me.hearing._in_use()
    for wakes in (True, False):
        sh(p.asleep)
        me.said.clear()
        if wakes:
            use.tried_at = 0
            t = time.monotonic()
            me.hearing.wake()
            words, took = await me.asks(*SENTENCES["the test sentence"])
            check("who speaks before it is awake does not wait for it", words is None and took < 0.1, f"{took:.2f} s")
            check("it wakes up", await until(lambda: not use.waking, 95) and not use.trouble, f"{time.monotonic() - t:.1f} s {me.trouble}")
        words, took = await me.asks(*SENTENCES["the test sentence"])
        if wakes:
            check("and then the first sentence is quick", words, f"{took:.2f} s: {words!r}")
        else:
            note("without that the first sentence takes", f"{took:.2f} s: {words!r}, and they hear {me.said}")
            await until(lambda: not use.waking, 95)
            words, took = await me.asks(*SENTENCES["the test sentence"])
            check("the next one is heard again", words, f"{took:.2f} s: {words!r} {me.trouble}")


async def two_at_once(p: Program, me: Person) -> None:
    t = time.monotonic()
    first = asyncio.create_task(me.asks(*SENTENCES["a long one"]))
    await asyncio.sleep(0.2)
    second = asyncio.create_task(me.asks(*SENTENCES["a short one"]))
    (one, _), (two, _) = await asyncio.gather(first, second)
    check("a second sentence while the first is still being heard", two or me.slow, f"{time.monotonic() - t:.2f} s: {one!r}, {two!r} {me.trouble}")
    await me.is_heard_again()
    given_up = asyncio.create_task(me.asks(*SENTENCES["a long one"]))
    await asyncio.sleep(0.3)
    given_up.cancel()                                   # they have gone on speaking: that question is over, but not for the program
    words, took = await me.asks(*SENTENCES["the test sentence again"])
    check("one right after another that nobody waits for any more", words or me.slow, f"{took:.2f} s: {words!r} {me.trouble}")
    await me.is_heard_again()


async def lost(p: Program, me: Person) -> None:
    """It dies in the middle of a sentence. And it comes back, once by itself and once with a press on "Connect again"."""
    for by_hand in (False, True):
        me.said.clear()
        t = asyncio.create_task(me.asks(*SENTENCES["a long one"]))
        await asyncio.sleep(0.1)
        await asyncio.to_thread(sh, p.stop)
        words, took = await t
        note("killed in the middle", f"{took:.2f} s: {words!r}")
        waited = [round((await me.asks(*SENTENCES["the test sentence"]))[1], 2) for _ in range(4)]
        check("nobody waits for somebody who is gone", max(waited) < 3 and waited[-1] < 0.1 and not me.hearing.elsewhere, waited)        # Windows knocks for 2 s
        check("and they hear of it once", len(me.said) == 1 or by_hand and not me.said, me.said)       # the second time comes within the same hour
        note("the settings say", me.trouble)
        begin = time.monotonic()
        start(p)
        there = await answers(p, 120)
        if by_hand:
            said = await me.does(do="choose", way="other")
            check("\"Connect again\"", said.get("ok") or me.slow and said["fix"] == hearers.QUICKER[0], f"{time.monotonic() - begin:.1f} s after it was started again: {said}")
        else:
            words = None
            while not words and time.monotonic() - begin < 150:             # they go on talking
                words, _ = await me.asks(*SENTENCES["the test sentence again"])
                await asyncio.sleep(1)
            check("it is found again by itself", words, f"{time.monotonic() - begin:.0f} s after it was started, it answers since {there:.0f} s: {words!r}")


async def from_another_computer(p: Program, me: Person) -> None:
    """With the address that another one in the network would use."""
    address = f"{in_the_network()}:{p.port}"
    said = await me.connects(address, p.model)
    if p.welcome:
        check("as it is installed it lets nobody else in, and the page says what to do", not said.get("ok") and said.get("fix") == hearers.LET_US_IN[0], [said.get("says"), said.get("fix")])
        sh(p.welcome)
        await answers(p, 60)
        said = await me.connects(address, p.model)
    check("by its address in the network", said.get("ok"), said)
    nobody = await me.connects(f"{in_the_network()}:1", p.model)
    note("a port at which nobody is", [nobody.get("says"), nobody.get("fix")])


async def aloud(p: Program, me: Person) -> None:
    """From the sound to what the AI is told: the real ears and the real core, spoken as into a phone. When do they see what? And a "stop" while the program takes
    all of the processor."""
    from khubin.core import app as A
    from khubin.core import models
    from khubin.core.brain import ScriptedBrain
    from khubin.core.mind import Mind
    log = HOME / "log"
    os.environ |= {"STUB_LOG": str(log), "PYTHONPATH": os.getcwd()}
    host.desktop_is_gone = lambda: False                # there is no screen here
    models.there = lambda files, folder: True

    class NoEyes:
        ready = False
        seconds = 0.0

        def __init__(self, *a: Any, **k: Any) -> None:
            pass

        def __getattr__(self, name: str) -> Any:
            async def nothing(*a: Any, **k: Any) -> list:
                return []
            return nothing
    A.Eyes, A.brain.load = NoEyes, lambda: ScriptedBrain
    A.App.helper_command = lambda self, name: [sys.executable, *(["-m", "khubin.ears"] if name == "ears" else ["tests/stub_helper.py", name])]
    app, answers_ = A.App(), ['done "ok"\n'] * 50
    app.mind = app.session.mind = Mind(lambda: ScriptedBrain(answers_))
    task = asyncio.create_task(app.run())
    await until(lambda: app.ready.is_set() and app.ears_ready, 60)
    seen: list[tuple[float, str, str]] = []
    hear, cast = app.second.hear, app.ui.cast

    def heard(kind: str, sound: bytes | None = None, /, **p: Any) -> None:
        if kind in ("pause", "final"):
            seen.append((time.monotonic(), f"ears {kind}", p.get("text", "")))
        hear(kind, sound, **p)

    def told(event: str, data: Any = None, /, **p: Any) -> Any:
        if event == "transcript" and (p.get("wait") or p.get("final")):
            seen.append((time.monotonic(), "bar, with dots" if p.get("wait") else "bar", p.get("text", "")))
        return cast(event, **p) if data is None else cast(event, data, **p)
    app.second.hear, app.ui.cast = heard, told
    phone = A.RemoteHub(app)

    async def speaks(sound: np.ndarray, over: Callable[[], Any]) -> float:
        """Until that is over, or for 9 s more. When the sound has ended."""
        x, begin = np.concatenate([quiet(0.4), sound, quiet(9)]), time.monotonic()
        for i in range(0, len(x), 320):
            phone.pcm(x[i:i + 320].tobytes())
            await asyncio.sleep(max(0, begin + (i + 320) / 16000 - time.monotonic()))
            if over():
                break
        return begin + 0.4 + len(sound) / 16000
    try:
        for name, sound in (("the test sentence", CLEAR_THE_CACHE), ("a long one, with two short silences in it", LONG), ("the test sentence once more", CLEAR_THE_CACHE)):
            phone.listen(True)
            await asyncio.sleep(0.2)
            await until(lambda: not (use := app.hearing._in_use()) or not use.waking, 95)            # the first sentence would be heard by ours alone
            app.session.log.clear()
            seen.clear()
            end = await speaks(sound, lambda: app.session.log)
            phone.stop()
            print(f"     {name}, from its end on:", flush=True)
            for at, what, text in seen:
                print(f"       {at - end:6.2f} s  {what:15} {text}", flush=True)
            check(f"{name}: the AI is told", app.session.log, f"{app.session.log[-1]['asked']!r}" if app.session.log else "")
            await asyncio.sleep(0.5)
        for busy in (False, True):
            answers_[:] = ["wait 30000\n"] * 9
            app.session.submit("do something long, please")
            await until(lambda: app.session.busy, 5)
            phone.listen(True)
            await asyncio.sleep(1)
            work = [asyncio.create_task(app.hearing.ask(LONG.tobytes(), SAYS)) for _ in range(3 * busy)]                # one after the other
            end = await speaks(STOP_FIRST, lambda: not app.session.busy)
            check(f"\"stop\" stops at once{', also while the program is at work on a long sentence' * busy}", not app.session.busy and time.monotonic() - end < 2.5,
                  f"{time.monotonic() - end:.2f} s after its end")
            app.session.stop()
            await asyncio.gather(*work)
    finally:
        app.quitting.set()
        await asyncio.wait_for(task, 20)


async def with_a_key(p: Program, me: Person) -> None:
    """Started so that it wants one, as docs/speech-at-home.md says."""
    if not p.locked:
        return
    sh(p.stop)
    start(replace(p, start=p.start + p.locked)) if p.start.startswith("llama-server") else sh(p.get + p.locked)
    await answers(p, 120)
    for key, code in (("", "no_key"), ("another-word", "bad_key"), (KEY, "")):
        said = await me.connects(f"127.0.0.1:{p.port}", p.model, key)
        check(f"it wants a key, and they type {key or 'none'!r}", said.get("code") == code and said.get("ok") is not bool(code), said)
    words, took = await me.asks(*SENTENCES["the test sentence"])
    check("with the key it hears", words or me.slow, f"{took:.2f} s: {words!r} {me.trouble}")


async def main(names: list[str]) -> int:
    for name in names:
        me, p = Person(), PROGRAMS[name]
        print(f"\n================ {name}", flush=True)
        t = time.monotonic()
        sh(p.get)
        if name == "recipe":
            start(p)
        note("fetched and started", f"{time.monotonic() - t:.0f} s, it answers after {await answers(p, 600):.0f} s more")
        await asyncio.sleep(5)
        if not await answers(p, 60):                    # after its installer Ollama has gone again now and then
            start(p)
            await answers(p, 60)
        for part in (without_a_model, connected, asked, put_away, two_at_once, lost, from_another_computer, *([aloud] if ALOUD else []), with_a_key):
            print(f"\n--- {part.__name__}", flush=True)
            try:
                if await asyncio.wait_for(part(PROGRAMS[name], me), 700) is False:
                    break
            except Exception:
                check(f"{name}, {part.__name__}", False, traceback.format_exc())
        await me.hearing.close()
        if failed and p.start != RECIPE:
            print(sh(p.log), flush=True)
        sh(p.stop)
    print(f"\n{len(failed)} failed" + "".join(f"\n  - {x}" for x in failed), flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main([a for a in sys.argv[1:] if not a.startswith("--")])))
