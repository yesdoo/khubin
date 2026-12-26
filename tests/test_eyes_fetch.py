"""tools/fetch_eyes_model.py: the download itself is that of the ears and tested there."""
import hashlib
import importlib.util
import sys
from pathlib import Path

import pytest

from khubin.core.eyes import MODELS

TOOLS = Path(__file__).parents[1] / "tools"


@pytest.fixture
def tool(monkeypatch):
    monkeypatch.syspath_prepend(str(TOOLS))
    spec = importlib.util.spec_from_file_location("fetch_eyes_model", TOOLS / "fetch_eyes_model.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_it_fetches_what_the_reader_checks(tool):
    assert {(f.name, f.size, f.sha256) for f in tool.FILES if f.name != "NOTICE"} == {(m.name, m.size, m.sha256) for m in MODELS}
    for f in tool.FILES:                                # a commit in the address: the file can never change under us
        assert f.url.startswith("https://huggingface.co/") and any(f"/resolve/{m.revision}/" in f.url for m in MODELS)


def test_files_arrive_and_are_left_alone_the_second_time(tool, tmp_path, capsys):
    source, folder = tmp_path / "model", tmp_path / "models" / "eyes"
    source.write_bytes(b"weights" * 100)
    good = tool.File("m.onnx", source.as_uri(), 700, hashlib.sha256(source.read_bytes()).hexdigest())
    assert tool.main((good,), folder) == 0
    before = (folder / "m.onnx").stat().st_mtime_ns
    assert tool.main((good,), folder) == 0 and (folder / "m.onnx").stat().st_mtime_ns == before
    assert "Reading buttons is ready" in capsys.readouterr().out


def test_a_wrong_file_is_refused_and_explained(tool, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(sys.modules["fetch_ears_model"].time, "sleep", lambda s: None)
    source = tmp_path / "model"
    source.write_bytes(b"something else")
    wrong = tool.File("m.onnx", source.as_uri(), 14, "0" * 64)
    assert tool.main((wrong,), tmp_path / "eyes") == 1
    assert not (tmp_path / "eyes" / "m.onnx").exists() and "ลองใหม่ภายหลังได้" in capsys.readouterr().err
