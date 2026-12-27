"""The watch over the person in a process of its own (lookout.py), with the whole driver around it, on the desktop of pretend.py."""
import os
import subprocess
import sys
import threading
import time

import pytest

from khubin.driver import lookout
from khubin.driver.keys import parse
from khubin.driver.stop import Refused

from .pretend import Desk, until


@pytest.fixture
def desk():
    return Desk(asks_ui=True, sees_us=False, watched_apart=True)


@pytest.fixture
def page(desk):
    p = desk.open("Inbox", app="Mail")
    p.add("Send", 40, 60)
    return p


@pytest.fixture
def t(desk, page, talk):
    t = talk(desk)
    t.cast("awake", on=True)
    t.cast("arm", on=True)
    until(t.service.watch.sees)
    return t


@pytest.mark.parametrize("does, kind", [(lambda p: p.moves(40), "move"), (lambda p: p.clicks(), "button"), (lambda p: p.turns_the_wheel(), "scroll"),
                                        (lambda p: p.presses("a"), "key"), (lambda p: p.touches(), "button")])
def test_the_person_wins(t, desk, page, does, kind):
    typing = t.acting("type", text="x" * 2000)
    until(lambda: page.typed)
    does(desk.person)
    assert t.refusal(typing) == "person" and len(page.typed) < 2000
    assert t.until(lambda: t.of("takeover")) == [{"kind": kind}]
    until(lambda: not t.service.person.armed)
    assert t.refusal(lambda: t.act("key", text="b")) == "person"
    t.new_gen()
    assert t.refusal(lambda: t.act("key", text="b")) == ""


def test_the_hands_stop_although_the_driver_computes(t, desk, page):
    """Three threads that never rest: what goes through the pipe waits for its turn, the page of memory does not."""
    over, took = threading.Event(), []

    def compute():
        while not over.is_set():
            sum(range(1000))
    busy = [threading.Thread(target=compute, daemon=True) for _ in range(3)]
    for b in busy:
        b.start()
    try:
        for _ in range(5):
            t.new_gen()
            t.cast("arm", on=True)
            t.call("hello")
            t.look()
            holding = t.acting("hold", text="a", n=20000)
            until(lambda: desk.held, 10)
            time.sleep(0.1)
            begun = time.monotonic()
            desk.person.moves(40)
            until(lambda: not desk.held, 10)
            took.append(time.monotonic() - begun)
            assert t.refusal(holding) == "person"
    finally:
        over.set()
        for b in busy:
            b.join()
    # On Windows and on GitHub's Macs, which have three slow processors, we ourselves come too late: this clock runs beside the three threads. What counts there
    # is measured in tests/real, on the real driver.
    assert sorted(took)[2] < (0.25 if sys.platform.startswith("linux") else 1), took


def test_our_own_hands_are_not_the_person(t, desk, page):
    t.look()
    t.act("click", **t.at(page.middle("Send")))
    t.act("type", text="Dear Hans")
    t.act("scroll", direction="down", n=3)
    time.sleep(0.2)
    assert t.of("takeover") == [] and t.service.person.armed and page.typed == "Dear Hans"
    assert t.service.person.typed == {} and t.service.person.moved_at == 0


def test_esc_twice_and_a_tremor(t, desk):
    desk.person.moves(2)
    desk.person.moves(2)
    desk.person.presses("Shift_L")
    until(lambda: t.service.person.modifier_at > 0)
    assert t.of("takeover") == [] and 0 < time.monotonic() - t.service.person.modifier_at < 2 and t.service.person.moved_at > 0
    t.cast("arm", on=False)
    t.call("hello")
    time.sleep(0.1)
    desk.person.presses("Escape")
    desk.person.presses("Escape")
    t.until(lambda: t.of("esc2"))
    assert t.refusal(lambda: t.act("key", text="b")) == "person"


def test_what_they_type_is_counted_and_who_had_the_keyboard_is_known(t, desk, page):
    t.cast("arm", on=False)
    t.call("hello")
    for c in "ls":
        desk.person.presses(c)
    until(lambda: t.service.person.typed == {page.id: 2})
    first = t.call("focused")["typed"]
    until(lambda: t.service.own.last_front == page.id)
    t.cast("awake", on=False)
    t.call("hello")
    t.service._rest()                                   # two minutes later: work and clicks are over, too
    until(lambda: not t.service.watch.sees())
    desk.person.presses("rm")                           # nobody has heard this
    desk.tell(True, "monitor")
    t.until(lambda: t.of("monitor"))                    # but it is over
    t.cast("awake", on=True)
    until(t.service.watch.sees)
    assert t.call("focused")["typed"] == first + 1, "they may have typed something: it is another number than before"


def test_our_bar_with_the_keyboard_is_no_takeover(t, desk, page):
    bar = desk.our_bar()
    t.own(bar)
    desk.keys_at = bar.id
    t.cast("keyboard", on=True)
    t.call("hello")
    time.sleep(0.1)
    desk.person.presses("a")
    desk.person.presses("b")
    time.sleep(0.2)
    assert t.of("takeover") == [] and t.service.person.typed == {}
    t.act("type", text="for the program")
    assert page.typed == "for the program" and desk.passing[:2] == [True, False], "our ui was asked to give the keyboard back"
    time.sleep(0.1)
    desk.person.presses("c")
    assert t.until(lambda: t.of("takeover")) == [{"kind": "key"}]


def test_the_shortcut(t, desk):
    assert t.call("hotkey", open="super+j") == {}
    assert t.refusal(lambda: t.call("hotkey", open="j")) == "bad"
    assert t.service.lookout._orders["hotkey"]["key"] == "j" and t.service.lookout._orders["hotkey"]["mods"] == ["Super_L"], "the one that it had stays"
    desk.person.presses("Super_L", "j")
    t.until(lambda: t.of("hotkey"))


def test_one_that_dies_gets_a_successor_that_knows_everything(t, desk, page):
    bar = desk.our_bar()
    t.own(bar, scale=2)
    t.call("hotkey", open="super+j")
    t.call("hello")
    old = t.service.lookout._process
    before = t.call("focused")["typed"]
    desk.tell(True, "dies")
    old.wait(5)
    until(lambda: t.service.lookout._process is not old and t.service.watch.sees(), 10)
    assert t.refusal(lambda: t.act("key", text="b")) == "", "it only had to wait a little"
    desk.person.presses("Super_L", "j")
    t.until(lambda: t.of("hotkey"))
    assert t.call("focused")["typed"] != before, "nobody knows what they have typed meanwhile"
    t.until(lambda: t.of("takeover") or desk.person.moves(40))
    assert t.service.person.scale == 2


def test_nothing_is_done_while_nobody_would_notice_them(t, desk, page):
    desk.tell(True, "deaf")
    until(lambda: not t.service.watch.sees())
    assert t.refusal(lambda: t.act("type", text="rm")) == "blind" and page.typed == ""


def test_a_step_wakes_it(desk, page, talk):
    t = talk(desk)
    time.sleep(0.5)
    assert not t.service.watch.sees(), "nobody has asked for anything yet"
    assert t.refusal(lambda: t.act("type", text="hi")) == "" and page.typed == "hi" and t.service.watch.sees()


def test_it_leaves_with_the_driver_and_its_page_is_removed(desk, page, talk):
    t = talk(desk)
    process, file = t.service.lookout._process or until(lambda: t.service.lookout._process), t.service.lookout._board.path
    assert os.path.exists(file)
    t.close()
    assert process.wait(3) is not None and not os.path.exists(file)
    t.close = lambda: None


def test_it_leaves_when_the_driver_is_killed(tmp_path):
    (tmp_path / "watch").touch()
    file = tmp_path / "page"
    file.write_bytes(bytes(64))
    env = {**os.environ, "KHUBIN_PRETEND_WATCH": str(tmp_path / "watch"), "PYTHONPATH": str(lookout.PROJECT)}
    p = subprocess.Popen([sys.executable, "-m", "tests.driver.pretend_watcher", str(file), "1"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env)
    page = lookout.Board(str(file))
    until(lambda: page[lookout.SEEN], 10)
    page._numbers.release()                             # we are the driver, and gone
    page._page.close()
    p.stdin.close()
    assert p.wait(5) == 0 and not file.exists()


def test_the_stop_that_another_process_pulls():
    page = lookout.Board()
    try:
        stop = lookout.QuickStop(page)
        stop.newer(1)
        stop.check(1)
        page[lookout.TOOK] = 1
        stop.newer(2)
        stop.check(2)                                   # it was meant for the one before
        with pytest.raises(Refused) as e:
            stop.check(1)
        assert e.value.code == "cancelled" and not stop.ended_by_person
        threading.Timer(0.1, page.__setitem__, (lookout.TOOK, 1)).start()
        begun = time.monotonic()
        with pytest.raises(Refused) as e:
            stop.wait(5, 2)
        assert e.value.code == "person" and time.monotonic() - begun < 1 and stop.ended_by_person and page[lookout.TOOK] == 0
        stop.newer(3)
        stop.wait(0.05, 3)
        assert parse("super+j")
    finally:
        page.close()
    assert not os.path.exists(page.path) and page[lookout.TOOK] == 0, "a thread that comes too late does not fail"
