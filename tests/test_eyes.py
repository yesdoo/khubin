"""core/eyes.py: the process around the reader. A stand-in plays the reader here, so no model is needed."""
import asyncio
import inspect
import os
import sys
import time

import pytest

from khubin.core import eyes as E
from khubin.core.eyes import MODELS, Eyes, Reading, missing
from khubin.wire import Child

STUB = """
import os, time
from khubin.wire import Conn
conn = Conn()
if os.environ.get("STUB") == "broken": raise SystemExit("no onnxruntime here")
for m, data in conn.messages():
    if "id" not in m: continue
    if m["m"] == "hello":
        time.sleep(float(os.environ.get("STUB_LOADING", 0)))
        conn.answer(m["id"], {})
    elif data == b"die": os._exit(3)
    elif data == b"bad": conn.fail(m["id"], "bad", "cannot identify image file")
    else:
        if data == b"slow": time.sleep(0.4)
        late = time.monotonic() > m["p"]["until"]
        conn.answer(m["id"], {"at": "" if late else data.decode(), "near": repr(m["p"]["question"]), "complete": not late})
"""


@pytest.fixture(autouse=True)
def heard(monkeypatch):
    monkeypatch.setattr(E.log, "propagate", True)       # the app turns it off, and then caplog hears nothing


@pytest.fixture
def stub(monkeypatch):
    class Stand(Child):
        started = []

        def __init__(self, name, argv, **kw):
            assert argv[1:3] == ["-m", "khubin.core.eyes_worker"]
            super().__init__(name, [sys.executable, "-c", STUB], **kw)
            Stand.started.append(self)

    monkeypatch.setattr(E, "Child", Stand)
    monkeypatch.setattr(E, "missing", lambda folder: [])
    return Stand


@pytest.fixture
async def eyes(stub):
    e = Eyes()
    assert await e.start()
    yield e
    await e.close()
    assert not any(c.alive for c in stub.started)


async def back(e, seconds=5):
    for _ in range(seconds * 50):
        if e._child:
            return
        await asyncio.sleep(0.02)
    raise AssertionError("the reader did not come back")


def test_what_the_core_relies_on():
    assert inspect.signature(Eyes.read).parameters["budget_ms"].default == 250
    assert inspect.signature(Eyes.read).parameters["question"].default is False
    assert Reading() == Reading("", "", 0.0, True)


def test_the_files_are_named_exactly():
    assert len({m.name for m in MODELS}) == len(MODELS) == 5
    for m in MODELS:
        assert len(m.sha256) == 64 and len(m.revision) == 40 and m.size > 1000


async def test_without_models_it_says_so_and_never_raises(tmp_path, caplog):
    e = Eyes(tmp_path)
    assert await e.start() is False
    assert "find.onnx" in caplog.text and str(tmp_path) in caplog.text
    assert await e.read(b"x", (1, 1), 2) == Reading(complete=False)
    await e.close()


async def test_a_damaged_model_is_not_used(tmp_path, caplog):
    for m in MODELS:
        (tmp_path / m.name).write_bytes(b"\0" * m.size)     # the right size, but not the right file
    assert missing(tmp_path) == [m.name for m in MODELS]
    assert await Eyes(tmp_path).start() is False and "damaged" in caplog.text


async def test_a_reader_that_cannot_start_is_reported_with_its_reason(stub, monkeypatch, caplog):
    monkeypatch.setenv("STUB", "broken")
    e = Eyes()
    assert await e.start() is False
    assert "no onnxruntime here" in caplog.text and len(stub.started) == 1
    assert (await e.read(b"x", (1, 1), 2)).complete is False
    await e.close()


async def test_a_reading(eyes):
    r = await eyes.read(b"Send", (1, 1), 2)
    assert (r.at, r.near, r.complete) == ("Send", "False", True) and 0 < r.ms < 250
    assert (await eyes.read(b"Send", (1, 1), 2, question=True)).near == "True"


async def test_when_the_time_is_over_the_reading_is_not_complete(eyes):
    t = time.monotonic()
    r = await eyes.read(b"slow", (1, 1), 2, budget_ms=100)
    assert (r.at, r.near, r.complete) == ("", "", False) and time.monotonic() - t < 0.35, "and not when it has read it all the same, after 0.4 s"
    assert (await eyes.read(b"next", (1, 1), 2, budget_ms=1000)).at == "next"       # not the late answer to the first


async def test_several_at_once_each_have_their_own_time(eyes):
    got = await asyncio.gather(*(eyes.read(w, (1, 1), 2, budget_ms=1200) for w in (b"slow", b"one", b"slow", b"slow", b"two", b"slow")))
    assert [r.at for r in got] == ["slow", "one", "slow", "slow", "two", "slow"] and all(r.complete for r in got)      # 0.4 s each, so 1.6 s for all of them


async def test_a_step_that_was_given_up_does_not_disturb_the_next(eyes):
    first = asyncio.create_task(eyes.read(b"slow", (1, 1), 2, budget_ms=1000))
    waiting = asyncio.create_task(eyes.read(b"never", (1, 1), 2))
    await asyncio.sleep(0.05)
    first.cancel()
    waiting.cancel()
    assert (await eyes.read(b"next", (1, 1), 2, budget_ms=1000)).at == "next"


async def test_a_picture_that_cannot_be_read(eyes, caplog):
    assert (await eyes.read(b"bad", (1, 1), 2)).complete is False and "cannot identify" in caplog.text
    assert (await eyes.read(b"fine", (1, 1), 2)).at == "fine"


async def test_a_reader_that_dies_comes_back(eyes):
    assert (await eyes.read(b"die", (1, 1), 2)).complete is False
    assert (await eyes.read(b"soon", (1, 1), 2)).complete is False          # it is still loading
    await back(eyes)
    assert (await eyes.read(b"again", (1, 1), 2)).at == "again"


async def test_a_reader_that_keeps_dying_is_given_up(eyes, stub):
    for _ in range(E.RESTARTS):
        await eyes.read(b"die", (1, 1), 2)
        await back(eyes)
    await eyes.read(b"die", (1, 1), 2)
    await asyncio.sleep(0.5)
    assert eyes._child is None and len(stub.started) == 1 + E.RESTARTS
    assert (await eyes.read(b"x", (1, 1), 2)).complete is False


async def test_a_reader_that_was_given_up_gets_another_chance_a_minute_later(eyes, stub, monkeypatch):
    """There was no memory left for a moment. For all the weeks until the next login no button was read any more."""
    monkeypatch.setattr(E, "RESTARTS", 0)
    await eyes.read(b"die", (1, 1), 2)
    await asyncio.sleep(0.1)
    await eyes.read(b"x", (1, 1), 2)
    assert len(stub.started) == 1
    eyes._deaths = [t - 61 for t in eyes._deaths]
    for _ in range(3):
        assert (await eyes.read(b"x", (1, 1), 2)).complete is False        # it does not wait for the models to load
    await back(eyes)
    assert (await eyes.read(b"again", (1, 1), 2)).at == "again" and len(stub.started) == 2


@pytest.mark.parametrize("later", [0, 0.001, 0.01, 0.05, 0.3])
async def test_closing_while_it_loads_leaves_nothing_behind(stub, monkeypatch, later):
    e = Eyes()
    assert await e.start()
    monkeypatch.setenv("STUB_LOADING", "20")
    await e.read(b"die", (1, 1), 2)
    await asyncio.sleep(later)                          # at every stage of the new start
    t = time.monotonic()
    await e.close()
    assert time.monotonic() - t < 3 and not any(c.alive for c in stub.started)
    assert (await e.read(b"x", (1, 1), 2)).complete is False


async def test_it_starts_from_any_folder(stub, tmp_path, monkeypatch):
    """The program is not installed as a package, so its folder has to be passed on."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PYTHONPATH", raising=False)
    e = Eyes()
    assert await e.start()
    assert str(E.ROOT) in stub.started[0].env["PYTHONPATH"].split(os.pathsep)
    await e.close()
