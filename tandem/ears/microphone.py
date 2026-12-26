"""The microphones of this computer, through PipeWire or PulseAudio.

A small recorder that comes with Ubuntu (`parec`, or else `pw-record`) writes the sound into a pipe. It is told not to
look for another source when its own goes away: left to itself, the sound server would quietly go on with whatever is
there, in the worst case with what the computer itself is playing.
"""
from __future__ import annotations

import json
import os
import select
import shutil
import subprocess
import threading
from typing import Callable, NamedTuple

RATE = 16000
ASK_TIMEOUT = 0.8           # `hello` has to be answered within 2 s even when the sound server hangs
STALLED = 4.0               # seconds without any data: the device is gone although nobody said so
PLAIN = {"LC_ALL": "C.UTF-8"}   # numbers in the answers with a point, whatever the person's language


class Mic(NamedTuple):
    id: str
    name: str


class NoMic(Exception):
    """There is no microphone, or no way to use it. The text says why, for the log."""


def _ask(*command: str) -> str:
    r = subprocess.run(command, capture_output=True, text=True, timeout=ASK_TIMEOUT, env={**os.environ, **PLAIN})
    if r.returncode:
        raise OSError(f"{command[0]}: {r.stderr.strip()[-200:] or r.returncode}")
    return r.stdout


def _from_pulse() -> tuple[list[Mic], str]:
    found = [Mic(s["name"], s.get("description") or s["name"]) for s in json.loads(_ask("pactl", "-f", "json", "list", "sources"))
             if not s.get("monitor_source") and (s.get("properties") or {}).get("device.class") != "monitor"]
    return found, _ask("pactl", "get-default-source").strip()


def _from_pipewire() -> tuple[list[Mic], str]:
    found, default = [], ""
    for thing in json.loads(_ask("pw-dump")):
        p = (thing.get("info") or {}).get("props") or {}
        if str(p.get("media.class", "")).startswith("Audio/Source"):
            found.append(Mic(p["node.name"], p.get("node.description") or p["node.name"]))
        for m in thing.get("metadata") or []:
            if m.get("key") == "default.audio.source" and isinstance(m.get("value"), dict):
                default = m["value"].get("name", "")
    return found, default


def microphones() -> tuple[list[Mic], str]:
    """Every real microphone, and the id of the one the system prefers ("" when it prefers none of them).

    What the computer plays can be recorded like a microphone; those sources are not in the list."""
    why = "neither pactl nor pw-dump is installed"
    for tool, read in (("pactl", _from_pulse), ("pw-dump", _from_pipewire)):
        if not shutil.which(tool):
            continue
        try:
            found, default = read()
        except subprocess.TimeoutExpired:
            raise NoMic("the sound server does not answer") from None      # and would not answer the other tool either
        except (OSError, ValueError, KeyError, TypeError) as e:
            why = str(e)
            continue
        found = [m for m in found if not m.id.startswith("auto_null") and not m.id.endswith(".monitor")]
        return found, default if any(m.id == default for m in found) else ""
    raise NoMic(why)


def choose(wanted: str) -> Mic:
    """The microphone the person picked; when it is not there (or none was picked), the system's own choice."""
    found, default = microphones()
    if not found:
        raise NoMic("no microphone is connected")
    by_id = {m.id: m for m in found}
    return by_id.get(wanted) or by_id.get(default) or found[0]


def _command(mic: Mic) -> list[str]:
    if shutil.which("parec"):
        return ["parec", "--raw", "--format=s16le", f"--rate={RATE}", "--channels=1", "--latency-msec=30", "--client-name=Tandem",
                "--stream-name=Tandem", "--property=node.dont-reconnect=true", f"--device={mic.id}"]
    if shutil.which("pw-record"):
        return ["pw-record", "--rate", str(RATE), "--channels", "1", "--format", "s16", "--latency", "30ms",
                "-P", "{ node.dont-reconnect = true application.name = Tandem }", "--target", mic.id, "-"]
    raise NoMic("neither parec nor pw-record is installed")


class Recorder:
    """Records until it is closed. `heard` gets every piece of sound, `lost` one call when the sound ends by itself:
    whether there had been any, and why. Both are called from the recorder's own thread."""

    def __init__(self, mic: Mic, heard: Callable[[bytes], None], lost: Callable[[bool, str], None]):
        self.mic, self._heard, self._lost = mic, heard, lost
        self._closed = threading.Event()
        try:
            self._proc = subprocess.Popen(_command(mic), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                          env={**os.environ, **PLAIN})
        except OSError as e:
            raise NoMic(str(e)) from e
        self._thread = threading.Thread(target=self._run, name="recorder", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        fd, any_sound, why = self._proc.stdout.fileno(), False, ""
        while not self._closed.is_set():
            if not select.select([fd], [], [], STALLED)[0]:
                why = f"no sound for {STALLED:g} s"
                break
            piece = os.read(fd, 8192)
            if not piece:
                break
            any_sound = True
            if not self._closed.is_set():
                self._heard(piece)
        self._proc.kill()
        said = self._proc.stderr.read().decode(errors="replace").strip()
        self._proc.wait()
        if not self._closed.is_set():
            self._lost(any_sound, why or said[-200:] or "the recorder ended")

    def close(self) -> None:
        """Nothing is heard any more once this has returned."""
        self._closed.set()
        self._proc.kill()
        if threading.current_thread() is not self._thread:
            self._thread.join(2)
