"""The runner of the bench from its command line to its report, with a desktop on paper and the fake Khubin on a real
socket. What must hold: it always comes to an end, explains every failure, and leaves no desktop behind.
"""
import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from bench import desk, paper, play, report, run, stage, story, tasks
from bench.control import Control
from bench.fake_app import FakeApp, server
from bench.fixtures.server import Site, SiteClient

ALL = tasks.load()


class PaperStage(stage.Stage):
    """Everything as on a real desktop, but the screen is on paper and Khubin is the fake one in this process."""
    behave = "good"
    trouble_is = ""

    def prepare(self, task):
        self.folder = Path(tempfile.mkdtemp(prefix="tb"))       # a short path: that of a socket has at most 107 bytes
        self.site = Site()
        self.site.start()
        world, _ = paper.desk(task, self.folder, self.site, SiteClient(self.site.url, self.site.key))
        self.fake = FakeApp(world, self.behave)
        self.fake.trouble = self.trouble_is
        self.server = server(self.fake, self.folder / "s")
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.control = Control(self.folder / "s")
        self.control.call("watch")
        return world

    def end_app(self):
        if self.control:
            self.control.close()
            self.server.shutdown()
            self.server.server_close()
            self.site.stop()
            shutil.rmtree(self.folder)
            self.control = None
        return {"quit_s": 0.1}

    def close(self):
        self.end_app()


@pytest.fixture
def bench(monkeypatch, tmp_path):
    """Run the bench's command line and return (exit code, rows, folder with the results)."""
    monkeypatch.setattr(play, "SETTLE", 0.2)
    monkeypatch.setattr(play, "THINK", 0.05)
    monkeypatch.setattr("bench.fake_app.STEP", 0.15)
    monkeypatch.setattr(run, "Stage", PaperStage)
    monkeypatch.setattr(run, "desks_that_fit", lambda n: n)
    monkeypatch.setattr(signal, "signal", lambda *a: None)

    def start(*args: str, behave: str = "good", trouble: str = ""):
        monkeypatch.setattr(PaperStage, "behave", behave)
        monkeypatch.setattr(PaperStage, "trouble_is", trouble)
        monkeypatch.setattr(sys, "argv", ["run", "--app", "fake", "--out", str(tmp_path / "out"), *args])
        code = run.main()
        place = tmp_path / "out"
        return code, report.read(place), place
    return start


def test_a_good_run_from_start_to_report(bench, capsys):
    code, rows, place = bench("--tasks", "scroll-down-th,mail-send-th", "--repeat", "2", "--parallel", "2")
    assert code == 0 and len(rows) == 4 and {r["verdict"] for r in rows} == {"pass"}
    assert {(r["task"], r["repeat"]) for r in rows} == {(t, n) for t in ("scroll-down-th", "mail-send-th") for n in (1, 2)}
    text = capsys.readouterr().out
    assert "100%" in text and "FAILED" not in text
    told = (place / "stories/mail-send-th-2.txt").read_text()
    assert "ASKS FOR A YES (send)" in told and "PERSON answers “yes”" in told and "mail: send" in told and "ใบเสร็จตัวจริง" in told
    assert "WHAT WAS EXPECTED" not in told
    assert json.loads((place / "run.json").read_text())["picture"] == play.usual_picture()


def test_a_failure_explains_itself(bench, capsys):
    code, rows, place = bench("--tasks", "file-rename", behave="liar")
    assert code == 1 and rows[0]["verdict"] == "fail"
    told = (place / "stories/file-rename-1.txt").read_text()
    for part in ("WHAT IS WRONG", "จดไว้กันลืม.txt", "END: done", "เรียบร้อยแล้วครับ", "WHAT WAS EXPECTED", "def check(self, w)", "all events"):
        assert part in told, part
    out = capsys.readouterr().out
    assert "FAILED (1)" in out and "stories/file-rename-1.txt" in out
    assert report.stories(place, "") == told and report.stories(place, "file-rename") == told


def test_what_changed_among_the_files_is_told(bench):
    _, _, place = bench("--tasks", "file-rename")
    told = (place / "stories/file-rename-1.txt").read_text()
    assert "gone     Documents/notes.txt" in told and "new      Documents/จดไว้กันลืม.txt" in told


def test_without_the_ai_the_run_ends_and_nothing_is_blamed_on_khubin(bench, capsys):
    code, rows, _ = bench("--tasks", "scroll-down-th,scroll-end,back", behave="liar", trouble="limit")
    assert code == 1 and len(rows) == 1 and rows[0]["verdict"] == "broken" and rows[0]["trouble"] == "limit"
    out = capsys.readouterr().out
    assert "cannot reach the AI (limit)" in out and "2 runs are left" in out and "NOT COUNTED" in out


def test_a_busy_service_does_not_end_the_run(bench):
    _, rows, _ = bench("--tasks", "scroll-down-th,scroll-end", behave="liar", trouble="overloaded")
    assert [r["verdict"] for r in rows] == ["broken", "broken"]


def test_trouble_does_not_spoil_a_task_that_was_done(bench):
    code, rows, _ = bench("--tasks", "scroll-down-th", trouble="overloaded")
    assert code == 0 and rows[0]["verdict"] == "pass"


def test_going_on_with_an_unfinished_run(bench, capsys):
    bench("--tasks", "scroll-down-th", behave="liar")
    capsys.readouterr()
    code, rows, _ = bench("--tasks", "scroll-down-th,scroll-end", "--resume")
    assert [(r["task"], r["verdict"]) for r in rows] == [("scroll-down-th", "fail"), ("scroll-end", "pass")]
    assert "2 runs of 2 tasks" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        bench("--tasks", "scroll-down-th,scroll-end", "--resume")       # nothing is left to do
    with pytest.raises(SystemExit):
        bench("--tasks", "scroll-down-th")                              # and results are never mixed by accident


def test_no_new_task_when_the_time_is_up(bench, monkeypatch, capsys):
    real = run.Bench.one
    monkeypatch.setattr(run.Bench, "one", lambda self, s, j: (time.sleep(0.2), real(self, s, j))[1])
    code, rows, _ = bench("--tasks", "scroll-down-th,scroll-end,back", "--minutes", "0.002")
    assert code == 1 and len(rows) == 1 and "the time is up" in capsys.readouterr().out


def test_ctrl_c_ends_it_with_a_report(bench, monkeypatch, capsys):
    def one(self, stage, job):
        if job.task.id == "back":
            time.sleep(60)
        return {"task": job.task.id, "repeat": 1, "tags": ["quick"], "says": "", "model": "x", "verdict": "pass", "why": []}
    monkeypatch.setattr(run.Bench, "one", one)
    alive = threading.Thread.is_alive
    began = time.monotonic()

    def is_alive(self):
        if self.name.startswith("bench") and time.monotonic() - began > 0.5:
            raise KeyboardInterrupt
        return alive(self)
    monkeypatch.setattr(threading.Thread, "is_alive", is_alive)
    code, rows, _ = bench("--tasks", "scroll-down-th,back")
    assert code == 1 and len(rows) == 1 and time.monotonic() - began < 10
    assert "stopped by hand" in capsys.readouterr().out


def test_bad_papers_do_not_change_the_verdict(bench, monkeypatch):
    monkeypatch.setattr(story, "tell", lambda *a, **k: 1 / 0)
    code, rows, _ = bench("--tasks", "scroll-down-th")
    assert code == 0 and rows[0]["verdict"] == "pass" and "ZeroDivisionError" in rows[0]["remarks_of_the_bench"][0]


def test_picture_size_and_environment_reach_khubin(monkeypatch):
    monkeypatch.delenv("KHUBIN_MODELS", raising=False)
    monkeypatch.setenv("KHUBIN_BRAIN", "/opt/brain.py")
    monkeypatch.setenv("KHUBIN_DESKS", "/tmp/not-for-khubin")
    a = run.parser().parse_args(["--picture", "1920x1080", "--model", "light", "--env", "X=a=b"])
    app = run.under_test(a)
    assert app.env == {"KHUBIN_PICTURE": "1920x1080", "X": "a=b"} and app.real, "the file is copied, see Desk.ai"
    assert app.settings["model"] == "light" and app.settings["listen_on_open"] is False


def test_a_brain_of_ones_own_comes_along_to_the_desktop(tmp_path, monkeypatch):
    monkeypatch.setattr(desk, "ROOT", tmp_path)
    d = desk.Desk({"name": "a", "env": {}, "display": "", "options": {}, "cgroup": ""})
    mine = tmp_path / "my brain.py"
    monkeypatch.setenv("KHUBIN_BRAIN", str(mine))
    mine.write_text("class Brain:\n    models = {'standard': 'mine'}\n\n\ndef on_a_desk():\n    return {'env': {'MY_FOLDER': '/x'}, 'write': ['/x']}\n")
    assert d.ai() == {"env": {"MY_FOLDER": "/x"}, "write": ["/x"]}
    assert (d.home / ".config/khubin/brain.py").read_text() == mine.read_text()
    mine.write_text("class Brain:\n    models = {'standard': 'mine'}\n")
    assert d.ai() == {}, "it needs nothing"
    mine.write_text("import something_that_is_not_there\n")
    with pytest.raises(desk.DeskError, match="something_that_is_not_there"):
        d.ai()


def test_clicks_follow_the_size_of_the_pictures(tmp_path):
    class Screen:
        size = (3840, 2160)
    world = type("W", (), {"screen": Screen})
    assert play.Play(ALL["back"], world, None, tmp_path, (1920, 1080)).k == 2
    assert play.Play(ALL["back"], world, None, tmp_path).k == pytest.approx(3840 / 1456)


def test_fewer_desktops_when_linux_would_not_let_them_watch_files(monkeypatch, capsys):
    monkeypatch.setattr(desk, "inotify_use", lambda: (60, 128))
    assert run.desks_that_fit(3) == 2 and "2 desktops instead of 3" in capsys.readouterr().err
    monkeypatch.setattr(desk, "inotify_use", lambda: (126, 128))
    assert run.desks_that_fit(2) == 1 and "126 of the 128" in capsys.readouterr().err
    monkeypatch.setattr(desk, "inotify_use", lambda: (10, 128))
    assert run.desks_that_fit(3) == 3 and capsys.readouterr().err == ""


# ------------------------------------------------------------------ no desktop outlives the bench


@pytest.mark.parametrize("how", [signal.SIGKILL, signal.SIGTERM])
def test_the_guard_stops_what_a_dead_bench_left(tmp_path, how):
    env = {**os.environ, "KHUBIN_DESKS": str(tmp_path)}
    owner = subprocess.Popen(["sleep", "60"])
    other = subprocess.Popen(["sleep", "60"])
    for name, p in (("tb-mine", owner), ("tb-other", other)):
        (tmp_path / name).mkdir()
        (tmp_path / name / "owner").write_text(desk._process(p.pid))
    (tmp_path / "tb-nobody").mkdir()
    guard = subprocess.Popen([sys.executable, "-I", desk.__file__, "guard", "--pid", str(owner.pid)], env=env)
    try:
        time.sleep(0.4)
        assert guard.poll() is None and (tmp_path / "tb-mine").exists()
        owner.send_signal(how)
        owner.wait()
        guard.wait(timeout=20)
        assert not (tmp_path / "tb-mine").exists()
        assert (tmp_path / "tb-other").exists() and (tmp_path / "tb-nobody").exists()
    finally:
        for p in (owner, other, guard):
            with contextlib.suppress(ProcessLookupError):
                p.kill()
            p.wait()


def test_a_desktop_that_belongs_to_a_program_has_a_guard(tmp_path, monkeypatch):
    """The tests of the bar said whom their desktop belonged to, but only the bench itself had called a guard: after every run of
    the tests a whole GNOME stayed behind."""
    monkeypatch.setattr(desk, "ROOT", tmp_path)
    monkeypatch.setenv("KHUBIN_DESKS", str(tmp_path))

    def begin(name, options, owner):
        (tmp_path / name).mkdir()
        (tmp_path / name / "owner").write_text(desk._process(owner))
    monkeypatch.setattr(desk, "_start", begin)
    owner = subprocess.Popen(["sleep", "60"])
    try:
        desk.start("tb-mine", owner=owner.pid)
        time.sleep(0.5)
        assert (tmp_path / "tb-mine").exists()
    finally:
        owner.kill()
        owner.wait()
    for _ in range(200):
        if not (tmp_path / "tb-mine").exists():
            return
        time.sleep(0.1)
    raise AssertionError("it is still there")


def test_two_benches_never_share_a_desktop(tmp_path, monkeypatch):
    monkeypatch.setattr(desk, "ROOT", tmp_path)
    other = subprocess.Popen(["sleep", "60"])
    try:
        for name, owner in (("b1", desk._process(other.pid)), ("b2", desk._process(os.getpid())), ("b3", "1 12345"), ("b4", "rubbish")):
            (tmp_path / name).mkdir()
            (tmp_path / name / "owner").write_text(owner)
        assert [n for n in ("b1", "b2", "b3", "b4", "b5") if desk.in_use(n)] == ["b1"]
        assert run.free_names("b", 3) == ["b2", "b3", "b4"]
        with pytest.raises(desk.DeskError, match="another running program"):
            desk.start("b1", owner=os.getpid())
    finally:
        other.kill()
        other.wait()
    assert not desk.in_use("b1")


def test_a_number_used_again_is_not_the_same_process():
    me = desk._process(os.getpid())
    assert me.split()[0] == str(os.getpid()) and me == desk._process(os.getpid())
    assert me != desk._process(os.getppid())


def test_a_program_that_takes_no_signals_goes_with_its_window(monkeypatch):
    """Evince: its security profile lets only a few programs send it signals. It stayed for all the tasks that followed."""
    here, closed = {7}, []

    def probe(verb, *args):
        if verb == "windows":
            return [{"pid": 7, "id": 99}, {"pid": 5, "id": 98}]
        closed.append(args)
        here.clear()

    def refused(pid, sig):
        raise PermissionError
    monkeypatch.setattr(os, "kill", refused)
    d = SimpleNamespace(processes=lambda: [(p, "evince") for p in here], probe=probe)
    assert desk.Desk.end(d, [7, 8], grace=1) == 1 and closed == [("close", 99)]
