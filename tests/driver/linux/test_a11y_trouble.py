"""Programs that hang, a reader that dies, and no accessibility at all: quickly empty, never late, and back again after it."""
import time

import pytest

from . import a11y_kit as kit
from .a11y_kit import item, middle

pytestmark = pytest.mark.desk
TITLE = "GTK 4 widgets"


@pytest.fixture(scope="module")
def on():
    b = kit.on(2).fresh()
    b.window4 = b.show(TITLE, "/usr/bin/python3", kit.HERE / "a11y_window.py", 4)
    yield b


def test_a_program_that_hangs(on):
    x, y = middle(item(on.items(TITLE), "Bold"))
    pid = on.window4["pid"]
    on.signal(pid, "SIGSTOP")
    try:
        slow = [on.snapshot(title=TITLE, budget=140), on.at(x=x, y=y, budget=80), on.focused(budget=80)]
        time.sleep(1.2)
        # By now it is known that nobody answers there: a short look is enough.
        quick = [on.snapshot(title=TITLE, budget=140), on.at(x=x, y=y, budget=80), on.focused(budget=80)]
        print("hanging:", [round(r["ms"]) for r in slow + quick], "ms")
        assert slow[0]["ms"] <= 160 and slow[1]["ms"] <= 100 and slow[2]["ms"] <= 100
        # Its title bar is drawn by GNOME, so one can still close it.
        assert [i["name"] for i in quick[0]["value"]] == ["Minimize", "Maximize", "Close"] and not slow[0]["value"]
        assert all(r["value"] == {} for r in slow[1:] + quick[1:]) and max(r["ms"] for r in quick) < 80
        # The others are not affected.
        assert "Files" in [i["name"] for i in on.items()]
    finally:
        on.signal(pid, "SIGCONT")
    time.sleep(0.5)
    assert "Bold" in [i["name"] for i in on.items(TITLE)] and on.at(x=x, y=y)["value"]["name"] == "Bold"


def test_the_reader_dies(on):
    x, y = middle(item(on.items(TITLE), "Bold"))
    for _ in range(2):                              # a third death so soon would mean a rest of ten seconds
        old = on.worker()
        on.signal(old, "SIGKILL")
        r = on.at(x=x, y=y, budget=80)
        assert r["ms"] <= 100
        until = time.monotonic() + 5
        while (on.at(x=x, y=y)["value"] or {}).get("name") != "Bold":
            assert time.monotonic() < until, "no new reader"
        assert on.worker() != old
        time.sleep(5)


def test_the_reader_hangs(on):
    """Nothing in it moves any more: after a moment it is replaced."""
    x, y = middle(item(on.items(TITLE), "Bold"))
    old = on.worker()
    on.signal(old, "SIGSTOP")
    r = [on.at(x=x, y=y, budget=80), on.snapshot(title=TITLE, budget=140), on.focused(budget=80)]
    print("stuck reader:", [round(v["ms"]) for v in r], "ms")
    assert r[0]["ms"] <= 100 and r[1]["ms"] <= 160 and r[2]["ms"] <= 100 and all(v["value"] in ([], {}) for v in r)
    until = time.monotonic() + 6
    while (on.at(x=x, y=y)["value"] or {}).get("name") != "Bold":
        assert time.monotonic() < until, "the stuck reader was not replaced"
    assert on.worker() != old


def test_stop_and_start_again(on):
    on.stop()
    assert on.at(x=500, y=500)["value"] == {} and on.items(TITLE) == [] and not on.available()
    assert on.start() and "Bold" in [i["name"] for i in on.items(TITLE)] and on.available()


def test_the_accessibility_bus_ends_and_comes_back():
    b = kit.on(1).fresh()
    b.show(TITLE, "/usr/bin/python3", kit.HERE / "a11y_window.py", 4)
    assert b.items(TITLE)
    old = b.worker()
    b.end("at-spi-bus-launcher", "at-spi2-registryd")
    r = [b.snapshot(title=TITLE, budget=140), b.at(x=300, y=300, budget=80), b.focused(budget=80)]
    print("without:", [round(v["ms"]) for v in r], "ms")
    assert r[0]["ms"] <= 160 and r[1]["ms"] <= 100 and r[2]["ms"] <= 100 and all(v["value"] in ([], {}) for v in r)
    # The reader begins anew, and with it the bus. What was running before has lost it for good, which is GTK's affair.
    until = time.monotonic() + 8
    while b.worker() in (None, old) or not b.available():
        assert time.monotonic() < until, "no new reader"
        time.sleep(0.05)
    b.show("GTK 3 widgets", "/usr/bin/python3", kit.HERE / "a11y_window.py", 3)
    assert "Bold" in [i["name"] for i in b.items("GTK 3 widgets")]
    assert b.items(TITLE) == [] and b.snapshot(title=TITLE, budget=140)["ms"] <= 160
    kit.off()                                       # nobody else can use this desk any more
