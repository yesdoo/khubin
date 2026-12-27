"""The driver's end of the reader, with stand-ins for the process: whatever that does, no call raises or comes late."""
import sys
import threading
import time

import pytest

from khubin.driver import a11y

from ..pace import SLOW

ANSWERS = """import json, sys
print(json.dumps({"e": "ready", "p": {"bus": True}}), flush=True)
for line in sys.stdin:
    m = json.loads(line)
    print(json.dumps({"id": m["id"], "ok": True, "r": {"bus": True, "value": VALUE}}), flush=True)
"""
SILENT = """import sys, time
print('{"e":"ready","p":{"bus":true}}', flush=True)
time.sleep(60)
"""


@pytest.fixture
def reader():
    """A reader whose process runs the given lines of Python."""
    made = []

    def make(code, wait=True):
        r = a11y.A11y([sys.executable, "-c", code])
        made.append(r)
        r.start()
        if wait:
            assert r.wait_ready(10)
        return r
    yield make
    for r in made:
        r.stop()


def timed(call, *a):
    t = time.monotonic()
    value = call(*a)
    return value, (time.monotonic() - t) * 1000


def test_before_it_is_started_and_after_it_is_stopped(reader):
    r = a11y.A11y([sys.executable])
    assert r.snapshot(None) == [] and r.at(1, 1) == {} and r.focused() == {} and not r.available
    r.stop()
    r = reader(ANSWERS.replace("VALUE", "{'name': 'x'}"))
    assert r.available and r.at(1, 1) == {"name": "x"}
    r.stop()
    r.stop()
    assert r.at(1, 1) == {} and not r.available
    r.start()
    assert r.wait_ready(10) and r.focused() == {"name": "x"}


def test_start_does_not_wait(reader):
    _, ms = timed(lambda: reader("import time; time.sleep(5)", wait=False))
    assert ms < 50


def test_whether_there_is_accessibility_is_known_right_after_the_start(reader, monkeypatch):
    """The program's self-check asks at once, and must not be told "no" only because the reader is still starting."""
    slow = "import time; time.sleep(0.4)\n"
    assert reader(slow + ANSWERS.replace("VALUE", "{}"), wait=False).available
    assert not reader(slow + ANSWERS.replace("VALUE", "{}").replace('"bus": True', '"bus": False'), wait=False).available
    monkeypatch.setattr(a11y, "START", 0.6)
    never = reader("import time; time.sleep(9)", wait=False)
    (first, ms), (again, more) = timed(lambda: never.available), timed(lambda: never.available)
    assert not first and not again and 400 < ms < 900 * SLOW and more < 50 * SLOW


@pytest.mark.parametrize("value", ["None", "17", "'text'", "[1, 2]", "{}"])
def test_an_answer_of_the_wrong_kind_is_no_answer(reader, value):
    r = reader(ANSWERS.replace("VALUE", value))
    assert isinstance(r.snapshot({"xid": 1}), list) and isinstance(r.at(1, 1), dict) and isinstance(r.focused(), dict)


def test_nonsense_on_the_line_does_not_end_it(reader):
    r = reader("print('hello'); print('[]'); print('{\"id\": 99}', flush=True)\n" + ANSWERS.replace("VALUE", "{'name': 'x'}"))
    assert r.at(1, 1) == {"name": "x"}


def test_silence_costs_no_more_than_the_budget(reader, capfd):
    r = reader(SILENT)
    first = r._worker
    for call, budget in ((r.snapshot, 140), (r.at, 80), (r.focused, 80), (r.at, 5)):
        question = (call, 1, 1, budget) if call == r.at else (call, None, budget) if call == r.snapshot else (call, budget)
        answers = [timed(*question) for _ in range(3)]
        # What a wait of this length takes here: on GitHub's Macs one of 140 ms lasts 170 to 290, now this and now that.
        plain = max(timed(threading.Event().wait, budget / 1000)[1] for _ in range(3))
        assert all(value in ([], {}) for value, _ in answers) and min(ms for _, ms in answers) <= plain + 40 * SLOW, (budget, plain, answers)
    until = time.monotonic() + 5
    while r._worker is first:                   # nothing came for a while: another one takes its place
        assert time.monotonic() < until
        time.sleep(0.02)
    assert first.proc.poll() is not None or first.proc.wait(2) is not None


def test_one_that_dies_at_once_is_not_started_for_ever(reader, monkeypatch, tmp_path):
    monkeypatch.setattr(a11y, "PAUSE", 1.5)
    log = tmp_path / "starts"
    r = reader(f"open({str(log)!r}, 'a').write('x')", wait=False)
    time.sleep(1.2)
    starts = len(log.read_text())
    assert starts == a11y.QUICK_DEATHS and r.at(1, 1) == {}
    until = time.monotonic() + 5
    while len(log.read_text()) == starts:       # and after a rest it is tried again
        assert time.monotonic() < until
        time.sleep(0.05)


def test_one_that_cannot_be_started(capfd):
    r = a11y.A11y(["/nowhere/python"])
    r.start()
    time.sleep(0.2)
    assert r.at(1, 1) == {} and not r.wait_ready(0.1)
    r.stop()
    assert "cannot start the reader" in capfd.readouterr().err


def test_waiting_calls_are_let_go_when_it_dies(reader):
    r = reader("import sys\nprint('{\"e\":\"ready\",\"p\":{\"bus\":true}}', flush=True)\nsys.stdin.readline()\nsys.exit(3)")
    value, ms = timed(r.snapshot, None, 5000)
    assert value == [] and ms < 2000


def test_our_own_windows_go_with_every_question(reader):
    r = reader("""import json, sys
print(json.dumps({"e": "ready", "p": {"bus": True}}), flush=True)
for line in sys.stdin:
    m = json.loads(line)
    print(json.dumps({"id": m["id"], "ok": True, "r": {"value": {"name": json.dumps(m)}}}), flush=True)
""")
    r.ignore([5, 6])
    for call in (lambda: r.at(1.6, 2), r.focused):
        assert '"skip": [5, 6]' in call()["name"]
    assert '"x": 2, "y": 2' in r.at(1.6, 2)["name"]


def test_a_reader_that_rests_hears_when_somebody_uses_us(reader):
    listens = """import json, sys
print(json.dumps({"e": "ready", "p": {"bus": True, "rests": RESTS}}), flush=True)
heard = []
for line in sys.stdin:
    m = json.loads(line)
    if "e" in m:
        heard.append([m["e"], m["p"]["on"]])
    else:
        print(json.dumps({"id": m["id"], "ok": True, "r": {"bus": True, "value": {"heard": heard}}}), flush=True)
"""
    r = reader(listens.replace("RESTS", "True"))
    for on in (True, True, False):
        r.in_use(on)
    assert r.focused(1000) == {"heard": [["in_use", False], ["in_use", True], ["in_use", False]]}
    r.in_use(True)
    r.stop()
    r.start()
    assert r.wait_ready(10) and r.focused(1000) == {"heard": [["in_use", True]]}, "one that comes later is told as well"
    quiet = reader(listens.replace("RESTS", "False"))
    quiet.in_use(True)
    assert quiet.focused(1000) == {"heard": []}, "the others are not bothered"
