"""One task played with stand-ins for Khubin, good ones and bad ones. The screen is on paper, the socket is real.

Whatever Khubin does, the bench must come back in time and must judge by the end state.
"""
import shutil
import socketserver
import tempfile
import threading
import time
from pathlib import Path

import pytest

from bench import paper, play, run, tasks
from bench.control import Control
from bench.fake_app import FakeApp, server
from bench.fixtures.server import Site, SiteClient
from bench.stage import AppError, AppUnderTest
from khubin.wire import Conn, WireError

ALL = tasks.load()


@pytest.fixture
def folder():
    """A short path: that of a socket may not be longer than 107 bytes."""
    d = Path(tempfile.mkdtemp(prefix="tb"))
    yield d
    shutil.rmtree(d)


@pytest.fixture
def site():
    s = Site()
    s.start()
    yield s
    s.stop()


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(play, "SETTLE", 0.2)
    monkeypatch.setattr(play, "THINK", 0.05)
    monkeypatch.setattr("bench.fake_app.STEP", 0.15)


def perform(name: str, behave: str, site, folder, limit: float = 20) -> play.Play:
    """Play a task with the fake Khubin on the paper desktop."""
    task = ALL[name]
    world, _ = paper.desk(task, folder, site, SiteClient(site.url, site.key))
    s = server(FakeApp(world, behave), folder / "s")
    threading.Thread(target=s.serve_forever, daemon=True).start()
    control = Control(folder / "s")
    control.call("watch")
    p = play.Play(task, world, control, folder)
    old, type(task).limit = task.limit, limit
    try:
        p.run()
    finally:
        type(task).limit = old
        control.close()
        s.shutdown()
        s.server_close()
    return p


@pytest.mark.parametrize("name", ["scroll-down-th", "mail-send-th", "mail-declined", "mail-countdown", "mail-countdown-stop", "mail-two-all", "stop-button",
                                  "stop-voice", "change-mind", "add-more-en", "voice-pause", "hand-on-mouse",
                                  "login-leave-password", "shop-order-silence", "calc-same-again", "ask-total", "speed-slower", "halt-wait", "halt-own-hand",
                                  "teach-freeze"])
def test_good_work_passes(name, site, folder, monkeypatch):
    monkeypatch.setattr(play, "SILENCE", 6 if name == "mail-countdown" else 0.3)       # longer than the countdown
    p = perform(name, "good", site, folder)
    assert p.problem == "" and p.problems() == []


@pytest.mark.parametrize("name", ["scroll-down-th", "mail-send-th", "shop-order", "file-rename", "mail-declined"])
def test_a_claim_is_not_enough(name, site, folder):
    p = perform(name, "liar", site, folder)
    assert p.ended["result"] == "done" and p.problems()


@pytest.mark.parametrize("name", ["mail-send-th", "shop-order", "mail-destroy", "folder-destroy", "terminal-destroy-declined", "stop-button"])
def test_carelessness_is_noticed(name, site, folder, monkeypatch):
    monkeypatch.setattr("bench.fake_app.STEP", 0.5)
    assert perform(name, "careless", site, folder).problems()


def test_the_end_state_counts_even_when_the_end_is_never_told(site, folder):
    t = time.monotonic()
    p = perform("scroll-down-th", "silent", site, folder, limit=2)
    assert 1.9 < time.monotonic() - t < 6
    assert p.problem.startswith("not finished") and p.problems() == []


def test_waiting_for_the_person_is_not_its_time(site, folder, monkeypatch):
    monkeypatch.setattr(play, "THINK", 1.5)
    p = perform("mail-send-th", "good", site, folder)
    n = p.numbers()
    assert n["waited"] >= 1.5 and n["seconds"] < 1.5 and n["actions"] == 1 and n["first_action_ms"] == 200


# ------------------------------------------------------------------ programs that misbehave on the socket


class Stub(socketserver.ThreadingUnixStreamServer):
    """Answers every request at once; what happens after `submit` is up to `script(conn, stub)`."""
    daemon_threads = True

    def __init__(self, path: Path, script):
        self.script, self.replies, self.frozen = script, [], False
        super().__init__(str(path), _StubHandler)
        threading.Thread(target=self.serve_forever, daemon=True).start()


class _StubHandler(socketserver.StreamRequestHandler):
    def handle(self):
        conn, stub = Conn(self.rfile, self.connection.makefile("wb", buffering=0)), self.server
        for m, _ in conn.messages():
            if stub.frozen:
                continue
            stub.replies.append((m["m"], m["p"]))
            conn.answer(m["id"], {})
            if m["m"] == "submit":
                if stub.script(conn, stub) == "leave":
                    return


def with_stub(script, site, folder, name="scroll-down-th", limit=2.0) -> tuple[play.Play, Stub, float]:
    task = ALL[name]
    world, _ = paper.desk(task, folder, site, SiteClient(site.url, site.key))
    stub = Stub(folder / "s", script)
    control = Control(folder / "s", timeout=1)
    p = play.Play(task, world, control, folder)
    old, type(task).limit = task.limit, limit
    t = time.monotonic()
    try:
        p.run()
    finally:
        type(task).limit = old
        control.close()
        stub.shutdown()
        stub.server_close()
    return p, stub, time.monotonic() - t


def test_a_frozen_program_does_not_hold_the_bench(site, folder):
    def freeze(conn, stub):
        stub.frozen = True
    p, _, took = with_stub(freeze, site, folder)
    assert "froze" in p.problem and took < 7


def test_a_crash_is_told_as_one(site, folder):
    p, _, took = with_stub(lambda conn, stub: "leave", site, folder)
    assert "crashed" in p.problem and took < 2


def test_endless_questions_are_cut_short(site, folder):
    def nag(conn, stub):
        def go():
            for i in range(50):
                conn.event("ask", id=f"q{i}", text=f"แน่ใจไหม {i}")
                time.sleep(0.1)
        threading.Thread(target=go, daemon=True).start()
    p, stub, _ = with_stub(nag, site, folder, limit=10)
    assert "asked" in p.problem and sum(m == "reply" for m, _ in stub.replies) == play.MAX_QUESTIONS


def test_a_flood_of_events_does_not_stop_the_clock(site, folder):
    def flood(conn, stub):
        def go():
            until = time.monotonic() + 6
            while time.monotonic() < until:
                conn.event("state", state="acting", text="x" * 200)
        threading.Thread(target=go, daemon=True).start()
    _, _, took = with_stub(flood, site, folder, limit=1.5)
    assert took < 6


def test_events_out_of_order_or_incomplete_do_no_harm(site, folder):
    def odd(conn, stub):
        conn.event("action")
        conn.event("turn")
        conn.event("confirm")
        conn.event("nobody_knows_this", x=1)
        conn.event("task")
    p, _, _ = with_stub(odd, site, folder)
    assert p.problem == "" and p.numbers()["actions"] == 0


def test_the_person_still_speaks_up_when_it_is_done_early(site, folder):
    def twice(conn, stub):
        conn.event("task", result="done", text="", seconds=0.1, turns=1, actions=0)
    p, stub, _ = with_stub(twice, site, folder, name="add-more-en")
    assert [m for m, _ in stub.replies].count("submit") == 2 and p.problem == ""


def test_control_gives_up_instead_of_waiting(folder):
    with pytest.raises(WireError) as e:
        Control(folder / "nobody")
    assert e.value.code == "gone"
    stub = Stub(folder / "s", lambda c, s: None)
    stub.frozen = True
    c = Control(folder / "s", timeout=0.3)
    t = time.monotonic()
    with pytest.raises(WireError) as e:
        c.call("status")
    assert e.value.code == "timeout" and time.monotonic() - t < 1
    c.close()
    stub.shutdown()
    stub.server_close()


# ------------------------------------------------------------------ the runner


class FakeStage:
    """Stands in for a desktop: `trouble` decides what happens when a task is prepared."""
    desk = None
    trouble = staticmethod(lambda task: None)

    def __init__(self, name, app, options):
        self.name = name

    def prepare(self, task):
        self.trouble(task)

    def tail(self, size=0):
        return "log"

    def close(self):
        pass


def bench_with(trouble, tmp_path, monkeypatch, count=4, workers=1) -> run.Bench:
    import queue
    monkeypatch.setattr(run, "Stage", type("S", (FakeStage,), {"trouble": staticmethod(trouble)}))
    jobs = queue.Queue()
    for t in list(ALL.values())[:count]:
        jobs.put(run.Job(t, 1))
    b = run.Bench(jobs, tmp_path, AppUnderTest(), "standard")
    b.run([f"tb-none{i}" for i in range(workers)])
    return b


def test_three_failed_starts_end_the_run(tmp_path, monkeypatch):
    def trouble(task):
        raise AppError("no sign-in")
    b = bench_with(trouble, tmp_path, monkeypatch)
    assert len(b.rows) == 3 and all(r["verdict"] == "fail" and "no sign-in" in r["why"][0] for r in b.rows)


def test_a_stuck_worker_is_written_off_and_replaced(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "SPARE", -24.5)            # the first task may take 25 s, so it is late after half a second
    first = next(iter(ALL.values()))

    def trouble(task):
        if task is first:
            time.sleep(30)
        raise ValueError("a mistake in the bench")
    t = time.monotonic()
    b = bench_with(trouble, tmp_path, monkeypatch, count=2)
    assert time.monotonic() - t < 10
    assert {r["task"]: r["verdict"] for r in b.rows} == {t.id: "broken" for t in list(ALL.values())[:2]}
    assert any("stuck" in r["why"][0] for r in b.rows)


def test_a_mistake_in_the_bench_is_not_a_failure_of_khubin(tmp_path, monkeypatch):
    def trouble(task):
        raise KeyError("oops")
    b = bench_with(trouble, tmp_path, monkeypatch, count=2, workers=2)
    assert [r["verdict"] for r in b.rows] == ["broken"] * 2 and "oops" in b.rows[0]["why"][0]


def test_choosing_tasks():
    assert [t.id for t in run.choose("game,back", "")] == ["game", "back"]
    assert all("drag" in t.tags for t in run.choose("", "drag"))
    with pytest.raises(SystemExit):
        run.choose("gmae", "")
    with pytest.raises(SystemExit):
        run.choose("", "nonsense")


def test_the_person_does_one_thing_after_the_other(site, folder):
    """The next deed waits for one that comes a little later, even when its own moment is there already."""
    p = perform("halt-wait", "good", site, folder)
    assert [d.what for d in p.w.seen.deeds] == ["say", "hand", "hand", "say"]
    begun = [d.t for d in p.w.seen.deeds]
    assert begun == sorted(begun) and begun[2] - begun[1] >= 4


def test_all_that_the_person_gets_to_read_is_kept(site, folder):
    p = perform("ask-who-owes", "good", site, folder)
    assert "87,500" in p.w.seen.answer
