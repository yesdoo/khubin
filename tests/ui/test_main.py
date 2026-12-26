"""`python -m khubin.ui` from its first message to its end, on the system in memory."""
import io
import json

import pytest

from khubin import wire
from khubin.ui import __main__ as program

from . import pretend


@pytest.fixture
def run(monkeypatch):
    def with_core(*messages: dict | str) -> tuple[int, list[dict]]:
        out = io.BytesIO()
        lines = "".join((m if isinstance(m, str) else json.dumps(m)) + "\n" for m in messages)
        conn = wire.Conn(io.BytesIO(lines.encode()), out)
        monkeypatch.setattr(program.wire, "Conn", lambda: conn)
        monkeypatch.setattr(program, "load", lambda: pretend.system)
        code = program.main()
        return code, [json.loads(line) for line in out.getvalue().splitlines()]
    return with_core


def test_it_answers_and_leaves_when_the_core_is_gone(run):
    code, said = run({"id": 1, "m": "hello", "p": {}}, {"e": "show", "p": {"focus": False}}, {"id": 2, "m": "alive"})
    assert code == 0 and [m["id"] for m in said] == [1, 2] and said[0]["ok"] and not said[1]["ok"]      # in their order, up to the last


def test_a_broken_line_ends_it(run, capfd):
    code, _ = run({"id": 1, "m": "hello"}, "{nonsense")
    assert code == 0 and "broke off" in capfd.readouterr().err


def test_without_a_desktop_it_says_so(run, monkeypatch, capfd):
    def nowhere():
        raise RuntimeError("cannot open the display")
    monkeypatch.setattr(pretend.system, "Kit", nowhere)
    code, said = run()
    assert code == 1 and said == [] and "ui: cannot open the display" in capfd.readouterr().err


def test_what_fails_at_the_start_is_not_kept_quiet(run, monkeypatch):
    monkeypatch.setattr(pretend.system, "BarHost", None)
    with pytest.raises(TypeError):
        run()
