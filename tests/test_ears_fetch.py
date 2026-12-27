"""Fetching the models (core/fetch.py, core/models.py) from a server on this computer that behaves badly in every way that counts."""
import asyncio
import hashlib
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from khubin.core import fetch, models

TOOLS = Path(__file__).resolve().parents[1] / "tools"
DATA = os.urandom(3_000_000)


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.asked, self.data = [], DATA
        self.breaks_after = []          # how many bytes each of the next answers gives before the line breaks
        self.errors = []                # codes of the next answers
        self.ranges = True
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def url(self, path="/file"):
        return f"http://127.0.0.1:{self.server_port}{path}"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        s = self.server
        if self.path == "/moved":
            self.send_response(302)
            self.send_header("Location", "/file")
            self.end_headers()
            return
        s.asked.append(self.headers.get("Range"))
        if s.errors:
            self.send_error(s.errors.pop(0))
            return
        data, start = s.data, 0
        if s.ranges and (r := self.headers.get("Range")):
            start = int(r.removeprefix("bytes=").rstrip("-"))
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{len(data) - 1}/{len(data)}")
        else:
            self.send_response(200)
        self.send_header("Content-Length", str(len(data) - start))
        self.end_headers()
        end = start + s.breaks_after.pop(0) if s.breaks_after else len(data)
        self.wfile.write(data[start:end])
        if end < len(data):
            self.wfile.flush()
            self.connection.close()


@pytest.fixture
def server(monkeypatch):
    s = Server()
    monkeypatch.setitem(fetch.download.__kwdefaults__, "nap", 0)
    yield s
    s.shutdown()


def main(files, folder):
    return models.in_a_terminal(files, folder, "Ready.", "Run this again later. / ลองใหม่ภายหลังได้")


def the_file(server, path="/file", data=DATA, size=None):
    return fetch.File("thing.onnx", server.url(path), size or len(data), hashlib.sha256(data).hexdigest())


def test_fetches_checks_and_does_not_fetch_again(server, tmp_path, capsys):
    f = the_file(server, "/moved")
    assert main((f,), tmp_path / "ears") == 0
    assert (tmp_path / "ears" / "thing.onnx").read_bytes() == DATA and not (tmp_path / "ears/thing.onnx.part").exists()
    assert "100 %" in capsys.readouterr().out
    assert main((f,), tmp_path / "ears") == 0
    assert len(server.asked) == 1


def test_goes_on_where_the_line_broke(server, tmp_path):
    server.breaks_after = [1_000_000, 700_000, 1]
    assert main((the_file(server),), tmp_path) == 0
    assert (tmp_path / "thing.onnx").read_bytes() == DATA
    starts = [int(a[6:-1]) for a in server.asked[1:]]                  # a little less than what the server gave: what was on its way is lost, on a Mac up to three quarters
    assert server.asked[0] is None and len(starts) == 3 and 0 < starts[0] <= 1_000_000 and starts == sorted(starts)


def test_goes_on_after_the_program_was_stopped(server, tmp_path):
    (tmp_path / "thing.onnx.part").write_bytes(DATA[:2_500_000])
    assert main((the_file(server),), tmp_path) == 0
    assert server.asked == ["bytes=2500000-"] and (tmp_path / "thing.onnx").read_bytes() == DATA


def test_a_server_that_cannot_go_on(server, tmp_path):
    server.ranges = False
    (tmp_path / "thing.onnx.part").write_bytes(DATA[:2_500_000])
    assert main((the_file(server),), tmp_path) == 0
    assert (tmp_path / "thing.onnx").read_bytes() == DATA


def test_a_piece_from_somewhere_else_is_thrown_away(server, tmp_path):
    (tmp_path / "thing.onnx.part").write_bytes(b"x" * 2_500_000)
    assert main((the_file(server),), tmp_path) == 0
    assert server.asked == ["bytes=2500000-", None] and (tmp_path / "thing.onnx").read_bytes() == DATA


def test_a_damaged_file_in_place_is_replaced(server, tmp_path):
    (tmp_path / "thing.onnx").write_bytes(DATA[:-1] + b"?")
    assert main((the_file(server),), tmp_path) == 0
    assert (tmp_path / "thing.onnx").read_bytes() == DATA


def test_another_file_under_the_same_address_is_refused(server, tmp_path, capsys):
    server.data = os.urandom(len(DATA))
    assert main((the_file(server),), tmp_path) == 1
    assert "damaged" in capsys.readouterr().err and not list(tmp_path.iterdir())
    server.data = DATA + b"more"
    assert main((the_file(server),), tmp_path) == 1
    assert not (tmp_path / "thing.onnx").exists()


def test_a_busy_server_is_asked_again(server, tmp_path):
    server.errors = [503, 500, 429]
    assert main((the_file(server),), tmp_path) == 0
    assert len(server.asked) == 4


def test_a_missing_file_is_not_asked_for_again_and_again(server, tmp_path, capsys):
    server.errors = [404]
    assert main((the_file(server),), tmp_path) == 1
    assert len(server.asked) == 1 and "404" in capsys.readouterr().err


def test_no_connection(tmp_path, monkeypatch, capsys):
    monkeypatch.setitem(fetch.download.__kwdefaults__, "nap", 0)
    f = fetch.File("thing.onnx", "http://127.0.0.1:9/nothing", 10, "0" * 64)
    assert main((f,), tmp_path) == 1
    said = capsys.readouterr().err
    assert "network" in said and "ลองใหม่" in said


def test_no_room(server, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(fetch.shutil, "disk_usage", lambda _p: type("U", (), {"free": 1_000_000})())
    assert main((the_file(server),), tmp_path) == 1
    assert "no_room" in capsys.readouterr().err and not server.asked


def test_a_folder_that_cannot_be_written(server, tmp_path, capsys):
    (tmp_path / "ears").write_text("a file, not a folder")
    assert main((the_file(server),), tmp_path / "ears") == 1
    assert "Cannot write" in capsys.readouterr().err


def test_the_lists_name_exact_versions():
    """No "main" or "latest": what was measured is what is installed."""
    for f in (*models.EARS, *models.EYES):
        assert f.url.startswith("https://") and any(len(p) == 40 for p in f.url.split("/")) and len(f.sha256) == 64
    from khubin.core.eyes import MODELS
    from khubin.ears.recogniser import FILES
    from khubin.ears.service import VOICE
    assert {*FILES, VOICE} <= {f.name for f in models.EARS} and {m.name for m in MODELS} <= {f.name for f in models.EYES}


@pytest.mark.parametrize("tool, kind", [("fetch_ears_model", "ears"), ("fetch_eyes_model", "eyes")])
def test_the_installer_has_a_command_for_each(tool, kind, tmp_path):
    """In a process of its own, as install.sh starts it. The way out leads nowhere: nothing is really fetched here."""
    env = {**os.environ, "KHUBIN_MODELS": str(tmp_path), "HTTPS_PROXY": "http://127.0.0.1:9"}
    code = f"import runpy; from khubin.core import fetch; fetch.download.__kwdefaults__['nap'] = 0; runpy.run_path({str(TOOLS / tool) + '.py'!r}, run_name='__main__')"
    r = subprocess.run([sys.executable, "-c", code], env=env, cwd=TOOLS.parent, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 1 and "network" in r.stderr and "ภายหลัง" in r.stderr, r
    assert (tmp_path / kind).is_dir()


# ---------------------------------------------------------------- in the program, while the person goes on


class Watched:
    def __init__(self, server, monkeypatch, folder):
        monkeypatch.setenv("KHUBIN_MODELS", str(folder))
        monkeypatch.setitem(fetch.download.__kwdefaults__, "nap", 0)
        monkeypatch.setattr(models, "AGAIN", 0.05)
        for kind in ("ears", "eyes"):
            monkeypatch.setattr(models, kind.upper(), (fetch.File(f"{kind}.onnx", server.url(), len(DATA), hashlib.sha256(DATA).hexdigest()),))
        self.seen, self.came, self.jobs = [], [], []
        self.m = models.Models(self.later, lambda: self.seen.append((self.m.state, self.m.share, self.m.why)), self.came.append)

    def later(self, work):
        self.jobs.append(asyncio.create_task(work))
        return self.jobs[-1]

    async def until(self, true, seconds=5):
        for _ in range(int(seconds * 100)):
            if true():
                return
            await asyncio.sleep(0.01)
        raise AssertionError((self.seen[-5:], self.came))


async def test_the_small_ones_come_first_and_the_share_only_grows(server, monkeypatch, tmp_path):
    w = Watched(server, monkeypatch, tmp_path)
    assert w.m.told() == {"state": "off", "share": 0.0, "why": "", "mb": 3}
    w.m.fetch()
    assert w.m.state == "fetching"
    await w.until(lambda: w.came == ["eyes", "ears"])
    assert w.m.state == "here" and [s for _, s, _ in w.seen] == sorted(s for _, s, _ in w.seen)
    again = Watched(server, monkeypatch, tmp_path)
    assert again.m.state == "here"
    again.m.fetch()
    assert not again.jobs, "nothing is missing"


async def test_it_can_be_put_off_and_goes_on_where_it_was(server, monkeypatch, tmp_path):
    w = Watched(server, monkeypatch, tmp_path)
    part = tmp_path / "ears/ears.onnx.part"
    part.parent.mkdir()
    part.write_bytes(DATA[:1_000_000])
    w.m.fetch()
    w.m.fetch(ears=False)
    assert w.m.state == "off"
    await w.until(lambda: w.came == ["eyes"])
    await asyncio.sleep(0.1)
    assert w.m.state == "off" and part.stat().st_size == 1_000_000
    w.m.fetch()
    await w.until(lambda: w.came == ["eyes", "ears"])
    assert "bytes=1000000-" in server.asked


async def test_without_internet_it_says_so_and_tries_again_by_itself(server, monkeypatch, tmp_path):
    w = Watched(server, monkeypatch, tmp_path)
    monkeypatch.setattr(models, "there", lambda files, folder: "eyes" in str(folder) or (folder / "ears.onnx").exists())
    server.errors = [503] * 9
    w.m.fetch()
    await w.until(lambda: w.m.state == "failed")
    assert w.m.why == "network"
    await w.until(lambda: w.came == ["ears"])
    assert w.m.state == "here"


async def test_eyes_that_nobody_has_any_more_do_not_hold_up_the_ears(server, monkeypatch, tmp_path):
    w = Watched(server, monkeypatch, tmp_path)
    monkeypatch.setattr(models, "EYES", (fetch.File("eyes.onnx", server.url(), len(DATA), "0" * 64),))
    w.m.fetch()
    await w.until(lambda: w.came == ["ears"])


async def test_a_full_disk_is_named(server, monkeypatch, tmp_path):
    w = Watched(server, monkeypatch, tmp_path)
    monkeypatch.setattr(fetch.shutil, "disk_usage", lambda _p: type("U", (), {"free": 1_000_000})())
    w.m.fetch()
    await w.until(lambda: w.m.state == "failed")
    assert w.m.why == "no_room" and not server.asked
    for j in w.jobs:
        j.cancel()
