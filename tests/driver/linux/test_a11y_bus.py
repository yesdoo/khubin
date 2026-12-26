"""Requests that nobody answers, or too late: they end on time, with whatever there is."""
import time

import pytest
from gi.repository import GLib

from khubin.driver.linux.a11y_bus import MOST_SLACK, Job, Patient, Pause


class Bus:
    """Answers a call named "5" after 5 ms, and one named "never" never."""

    def __init__(self):
        self.slack, self.sent = {}, []

    def send(self, call, done):
        self.sent.append(call)
        if call != "never":
            GLib.timeout_add(int(call), lambda: (done(f"answer {call}"), False)[1])


def run(bus, work, seconds=0.1, more=0.0, kind=""):
    """(the result, how long it took in ms), after which the main loop goes on for a while."""
    loop, out, begun = GLib.MainLoop(), [], time.monotonic()

    def done(value):
        out.extend((value, (time.monotonic() - begun) * 1000))
        GLib.timeout_add(round(more * 1000), loop.quit)
    job = Job(bus, begun + seconds, done, kind)
    job.start(work(job))
    loop.run()
    return out[0], out[1]


def test_answers_come_in_the_order_of_the_questions():
    def work(job):
        first = yield ["20", "1"]
        assert (yield []) == []
        return first + (yield ["2"])
    assert run(Bus(), work)[0] == ["answer 20", "answer 1", "answer 2"]


def test_nobody_answers():
    def work(job):
        first = yield ["1", "never"]
        second = yield ["1"]                    # not even sent: the time is up
        return first, second, job.late
    bus = Bus()
    value, ms = run(bus, work)
    assert value == (["answer 1", None], [None], True) and 95 <= ms <= 130 and bus.sent == ["1", "never"]


def test_one_question_is_not_worth_waiting_for():
    kept = []

    def work(job):
        first = yield Patient(["40", "1"], 0.02, lambda i, value: kept.append((i, value)))
        assert kept == [(1, "answer 1")]
        yield Pause(0.01)
        return first, (yield ["1"])
    value, ms = run(Bus(), work, more=0.05)
    assert value == ([None, "answer 1"], ["answer 1"]) and ms < 60
    assert kept == [(1, "answer 1"), (0, "answer 40")]                      # it came later, and was not lost


def test_an_error_in_the_work_is_an_empty_answer(capfd):
    def work(job):
        yield ["1"]
        raise KeyError("oh")
    assert run(Bus(), work)[0] is None and "KeyError" in capfd.readouterr().err


def test_a_busy_computer_makes_it_stop_earlier():
    """Putting the answer together takes 25 ms here: the second time that is taken into account."""
    def work(job):
        yield ["never"]
        time.sleep(0.025)
        return "all"
    bus = Bus()
    (_, first), (_, second) = run(bus, work), run(bus, work)
    assert first > 120 and second < first - 15 and 0 < bus.slack[""] <= MOST_SLACK
    assert run(bus, work, kind="another")[1] > 120                          # each kind of request has its own
    for _ in range(12):
        run(bus, lambda job: iter_once())
    assert bus.slack[""] < 0.001


def iter_once():
    yield ["1"]
