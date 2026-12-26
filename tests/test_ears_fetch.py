"""tools/fetch_ears_model.py against a server on this computer that behaves badly in every way that counts."""
import hashlib
import importlib.util
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("fetch_ears_model", Path(__file__).parents[1] / "tools" / "fetch_ears_model.py")
fetch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fetch)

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
    monkeypatch.setattr(fetch.time, "sleep", lambda _s: None)
    yield s
    s.shutdown()


def the_file(server, path="/file", data=DATA, size=None):
    return fetch.File("thing.onnx", server.url(path), size or len(data), hashlib.sha256(data).hexdigest())


def test_fetches_checks_and_does_not_fetch_again(server, tmp_path, capsys):
    f = the_file(server, "/moved")
    assert fetch.main((f,), tmp_path / "ears") == 0
    assert (tmp_path / "ears" / "thing.onnx").read_bytes() == DATA and os.listdir(tmp_path / "ears") == ["thing.onnx"]
    assert "100 %" in capsys.readouterr().out
    assert fetch.main((f,), tmp_path / "ears") == 0
    assert len(server.asked) == 1


def test_goes_on_where_the_line_broke(server, tmp_path):
    server.breaks_after = [1_000_000, 700_000, 1]
    assert fetch.main((the_file(server),), tmp_path) == 0
    assert (tmp_path / "thing.onnx").read_bytes() == DATA
    assert server.asked[0] is None and server.asked[1] == "bytes=1000000-" and len(server.asked) == 4


def test_goes_on_after_the_program_was_stopped(server, tmp_path):
    (tmp_path / "thing.onnx.part").write_bytes(DATA[:2_500_000])
    assert fetch.main((the_file(server),), tmp_path) == 0
    assert server.asked == ["bytes=2500000-"] and (tmp_path / "thing.onnx").read_bytes() == DATA


def test_a_server_that_cannot_go_on(server, tmp_path):
    server.ranges = False
    (tmp_path / "thing.onnx.part").write_bytes(DATA[:2_500_000])
    assert fetch.main((the_file(server),), tmp_path) == 0
    assert (tmp_path / "thing.onnx").read_bytes() == DATA


def test_a_piece_from_somewhere_else_is_thrown_away(server, tmp_path):
    (tmp_path / "thing.onnx.part").write_bytes(b"x" * 2_500_000)
    assert fetch.main((the_file(server),), tmp_path) == 0
    assert server.asked == ["bytes=2500000-", None] and (tmp_path / "thing.onnx").read_bytes() == DATA


def test_a_damaged_file_in_place_is_replaced(server, tmp_path):
    (tmp_path / "thing.onnx").write_bytes(DATA[:-1] + b"?")
    assert fetch.main((the_file(server),), tmp_path) == 0
    assert (tmp_path / "thing.onnx").read_bytes() == DATA


def test_another_file_under_the_same_address_is_refused(server, tmp_path, capsys):
    server.data = os.urandom(len(DATA))
    assert fetch.main((the_file(server),), tmp_path) == 1
    assert "checksum" in capsys.readouterr().err and not list(tmp_path.iterdir())
    server.data = DATA + b"more"
    assert fetch.main((the_file(server),), tmp_path) == 1
    assert not (tmp_path / "thing.onnx").exists()


def test_a_busy_server_is_asked_again(server, tmp_path):
    server.errors = [503, 500, 429]
    assert fetch.main((the_file(server),), tmp_path) == 0
    assert len(server.asked) == 4


def test_a_missing_file_is_not_asked_for_again_and_again(server, tmp_path, capsys):
    server.errors = [404]
    assert fetch.main((the_file(server),), tmp_path) == 1
    assert len(server.asked) == 1 and "404" in capsys.readouterr().err


def test_no_connection(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(fetch.time, "sleep", lambda _s: None)
    f = fetch.File("thing.onnx", "http://127.0.0.1:9/nothing", 10, "0" * 64)
    assert fetch.main((f,), tmp_path) == 1
    said = capsys.readouterr().err
    assert "no connection" in said and "ลองใหม่" in said


def test_no_room(server, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(fetch.shutil, "disk_usage", lambda _p: type("U", (), {"free": 1_000_000})())
    assert fetch.main((the_file(server),), tmp_path) == 1
    assert "not enough room" in capsys.readouterr().err and not server.asked


def test_a_folder_that_cannot_be_written(server, tmp_path, capsys):
    (tmp_path / "ears").write_text("a file, not a folder")
    assert fetch.main((the_file(server),), tmp_path / "ears") == 1
    assert "Cannot write" in capsys.readouterr().err


def test_the_list_names_exact_versions():
    """No "main" or "latest": what was measured is what is installed."""
    for f in fetch.FILES:
        assert f.url.startswith("https://") and any(len(p) == 40 for p in f.url.split("/")) and len(f.sha256) == 64
    from khubin.ears.recogniser import FILES
    from khubin.ears.service import VOICE
    assert {*FILES, VOICE} <= {f.name for f in fetch.FILES}
