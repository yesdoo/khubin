"""Microphones, with a sound server of our own: PipeWire in a private folder, on a private bus, without any real device.
Nothing here can reach the person's own sound."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from khubin.ears import linux as M
from khubin.ears.system import choose

NEEDED = ("pipewire", "pipewire-pulse", "wireplumber", "dbus-daemon", "pactl")
pytestmark = pytest.mark.skipif(any(not shutil.which(p) for p in NEEDED), reason="needs PipeWire")
BUS = """<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig><type>session</type><listen>unix:path={0}/bus</listen><policy context="default">
<allow send_destination="*" eavesdrop="true"/><allow eavesdrop="true"/><allow own="*"/></policy></busconfig>"""


class Sound:
    """The private sound server. Its microphones are pipes that we write sound into."""

    def __init__(self, folder: Path):
        self.folder, self.running, self.feeders = folder, [], {}
        run, wp = folder / "run", folder / "wp"
        run.mkdir(mode=0o700)
        shutil.copytree("/usr/share/wireplumber", wp)
        for f in (wp / "main.lua.d").iterdir():         # no search for real devices
            if any(kind in f.name for kind in ("alsa", "v4l2", "libcamera")):
                f.unlink()
        start = wp / "main.lua.d" / "90-enable-all.lua"
        start.write_text("\n".join(x for x in start.read_text().splitlines() if not x.startswith(("alsa_", "v4l2_", "libcamera_"))))
        main = wp / "wireplumber.conf"
        main.write_text("\n".join(x for x in main.read_text().splitlines() if "bluetooth.lua" not in x))
        (folder / "bus.conf").write_text(BUS.format(run))
        self.env = {"XDG_RUNTIME_DIR": str(run), "PIPEWIRE_RUNTIME_DIR": str(run), "PULSE_RUNTIME_PATH": f"{run}/pulse",
                    "PULSE_SERVER": f"unix:{run}/pulse/native", "XDG_STATE_HOME": f"{folder}/state", "XDG_CONFIG_HOME": f"{folder}/config",
                    "WIREPLUMBER_CONFIG_DIR": str(wp), "DBUS_SESSION_BUS_ADDRESS": f"unix:path={run}/bus",
                    "DBUS_SYSTEM_BUS_ADDRESS": f"unix:path={run}/none"}
        self.start("dbus-daemon", f"--config-file={folder}/bus.conf", "--nofork", "--nopidfile")
        self.wait(lambda: (run / "bus").exists())
        self.start("pipewire")
        self.wait(lambda: (run / "pipewire-0").exists())
        self.start("wireplumber")
        self.start("pipewire-pulse")
        self.wait(lambda: self.pactl("info", check=False).returncode == 0)
        self.wait(lambda: "auto_null" in self.pactl("list", "short", "sinks").stdout)

    def start(self, *command: str) -> None:
        env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY", "PIPEWIRE_REMOTE")}
        self.running.append(subprocess.Popen(command, env={**env, **self.env}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))

    @staticmethod
    def wait(done, seconds=8):
        end = time.monotonic() + seconds
        while not done():
            assert time.monotonic() < end, "the private sound server does not start"
            time.sleep(0.02)

    def pactl(self, *a, check=True):
        return subprocess.run(["pactl", *a], env={**os.environ, **self.env}, capture_output=True, text=True, check=check, timeout=5)

    def plug_in(self, name: str, title: str) -> str:
        fifo = self.folder / f"{name}.sound"
        module = self.pactl("load-module", "module-pipe-source", f"source_name={name}", f"file={fifo}", "format=s16le", "rate=16000",
                            "channels=1", f"source_properties=device.description={title}").stdout.strip()
        self.wait(lambda: name in self.pactl("list", "short", "sources").stdout)
        self.feeders[name] = Feeder(fifo)
        return module

    def unplug(self, module: str) -> None:
        self.pactl("unload-module", module)

    def stop(self) -> None:
        for f in self.feeders.values():
            f.stop()
        for p in reversed(self.running):
            p.terminate()
        for p in self.running:
            try:
                p.wait(3)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()


class Feeder(threading.Thread):
    """Keeps a pipe filled in real time: silence, or what `say` was given."""

    def __init__(self, fifo: Path):
        super().__init__(daemon=True)
        self.fd, self.queue, self.on = os.open(fifo, os.O_RDWR | os.O_NONBLOCK), [], True
        self.start()

    def run(self):
        at = time.monotonic()
        while self.on:
            try:
                os.write(self.fd, self.queue.pop(0) if self.queue else bytes(640))
            except BlockingIOError:
                pass
            at += 0.02
            time.sleep(max(0, at - time.monotonic()))

    def say(self, sound):
        raw = sound.astype("<i2").tobytes()
        self.queue += [raw[i:i + 640] for i in range(0, len(raw), 640)]

    def stop(self):
        self.on = False
        self.join(1)
        os.close(self.fd)


@pytest.fixture(scope="module")
def server():
    folder = Path(tempfile.mkdtemp(prefix="ears", dir="/tmp"))      # short: the path of a socket has at most 108 letters
    s = None
    try:
        s = Sound(folder)
        yield s
    finally:
        if s:
            s.stop()
        shutil.rmtree(folder, ignore_errors=True)


@pytest.fixture
def sound(server, monkeypatch):
    for k, v in server.env.items():
        monkeypatch.setenv(k, v)
    before = {line.split("\t")[0] for line in server.pactl("list", "short", "modules").stdout.splitlines()}
    yield server
    for line in server.pactl("list", "short", "modules").stdout.splitlines():
        if (module := line.split("\t")[0]) not in before:
            server.pactl("unload-module", module, check=False)


class Heard:
    def __init__(self):
        self.pieces, self.lost = [], []

    def recorder(self, mic):
        self.started = time.monotonic()
        return M.Recorder(mic, lambda b: self.pieces.append((time.monotonic(), b)), lambda *a: self.lost.append((time.monotonic(), *a)))

    @property
    def samples(self):
        return np.frombuffer(b"".join(b for _, b in self.pieces), "<i2")

    def until(self, done, seconds=5):
        Sound.wait(done, seconds)


@pytest.fixture(params=["parec", "pw-record"])
def recorder(request, monkeypatch):
    """Both programs that can record; either may be missing on some computer."""
    real = shutil.which
    if not real(request.param):
        pytest.skip(f"{request.param} is not installed")
    hidden = {"parec": "pw-record", "pw-record": "parec"}[request.param]
    monkeypatch.setattr(M.shutil, "which", lambda p: None if p == hidden else real(p))
    return request.param


@pytest.mark.parametrize("without", ["", "pactl", "pw-dump"])
def test_lists_only_real_microphones(sound, monkeypatch, without):
    real = shutil.which
    monkeypatch.setattr(M.shutil, "which", lambda p: None if p == without else real(p))
    assert M.microphones() == ([], ""), "what the computer plays is not a microphone"
    with pytest.raises(M.NoMic):
        choose("")
    sound.plug_in("mic_a", "Built-in")
    sound.plug_in("mic_b", "Headset")
    found, default = M.microphones()
    assert sorted(found) == [M.Mic("mic_a", "Built-in"), M.Mic("mic_b", "Headset")] and default in ("mic_a", "mic_b")
    assert choose("mic_b").id == "mic_b" and choose("mic_a").id == "mic_a"
    assert choose("").id == default and choose("unplugged").id == default


def test_no_way_to_ask(monkeypatch):
    monkeypatch.setattr(M.shutil, "which", lambda p: None)
    with pytest.raises(M.NoMic, match="installed"):
        M.microphones()


def test_a_sound_server_that_hangs_does_not_hold_us_up(monkeypatch, tmp_path):
    for tool in ("pactl", "pw-dump"):
        (tmp_path / tool).write_text("#!/bin/sh\nexec sleep 30\n")
        (tmp_path / tool).chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    t = time.monotonic()
    with pytest.raises(M.NoMic, match="does not answer"):
        M.microphones()
    assert time.monotonic() - t < 1.5


def test_records_what_is_said(sound, recorder):
    sound.plug_in("mic_a", "Built-in")
    h = Heard()
    r = h.recorder(choose("mic_a"))
    h.until(lambda: h.pieces)
    assert h.pieces[0][0] - h.started < 1
    tone = (12000 * np.sin(2 * np.pi * 440 * np.arange(8000) / 16000)).astype("<i2")
    sound.feeders["mic_a"].say(tone)
    h.until(lambda: (abs(h.samples) > 8000).sum() > 3000)
    time.sleep(0.4)
    n, seconds = len(h.samples), time.monotonic() - h.started
    assert abs(n / 16000 - seconds) < 0.5, "16 kHz, one channel, in real time"
    loud = h.samples[abs(h.samples) > 100]
    assert abs(len(loud) / 8000 - 1) < 0.1 and 11000 < abs(loud.astype(int)).max() < 13000
    r.close()
    n = len(h.pieces)
    time.sleep(0.2)
    assert len(h.pieces) == n and not h.lost


def test_a_microphone_that_is_pulled_out(sound, recorder):
    """Left to itself, the sound server would go on with another source: with what the computer plays."""
    module = sound.plug_in("mic_a", "Built-in")
    sound.plug_in("mic_b", "Headset")
    h = Heard()
    h.recorder(M.Mic("mic_a", "Built-in"))
    h.until(lambda: len(h.samples) > 8000)
    t = time.monotonic()
    sound.unplug(module)
    h.until(lambda: h.lost)
    at, any_sound, why = h.lost[0]
    assert at - t < 1.5 and any_sound and why
    n = len(h.pieces)
    time.sleep(0.3)
    assert len(h.pieces) == n and len(h.lost) == 1


def test_a_microphone_that_is_not_there(sound, recorder):
    sound.plug_in("mic_a", "Built-in")
    h = Heard()
    h.recorder(M.Mic("elsewhere", "Gone"))
    h.until(lambda: h.lost)
    if recorder == "parec":                 # pw-record listens to another one for a moment before it gives up
        assert h.lost[0][1] is False and not h.pieces


def test_a_device_that_falls_silent_for_good(monkeypatch, tmp_path):
    """The recorder runs but nothing comes: some devices do that when their battery is empty."""
    (tmp_path / "parec").write_text("#!/bin/sh\nhead -c 3200 /dev/zero\nexec sleep 30\n")
    (tmp_path / "parec").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    monkeypatch.setattr(M, "STALLED", 0.3)
    h = Heard()
    h.recorder(M.Mic("m", "Tired"))
    h.until(lambda: h.lost)
    assert h.lost[0][1] is True and "no sound" in h.lost[0][2]


def test_the_whole_way_from_a_microphone_to_the_core(sound, monkeypatch, tmp_path):
    """The real process, without a speech model: it finds the microphones and says what is missing."""
    sound.plug_in("mic_a", "Built-in")
    p = subprocess.Popen([sys.executable, "-m", "khubin.ears"], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env={**os.environ, "KHUBIN_MODELS": str(tmp_path)}, cwd=Path(__file__).parents[1])
    p.stdin.write(b'{"id":1,"m":"hello","p":{}}\n')
    p.stdin.flush()
    r = json.loads(p.stdout.readline())["r"]
    assert r["mics"] == [{"id": "mic_a", "name": "Built-in"}] and r["error"] == "engine"
    p.stdin.close()
    assert p.wait(3) == 0
