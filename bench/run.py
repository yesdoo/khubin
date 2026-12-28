#!/usr/bin/env python3
"""Let Khubin do the bench's tasks on private virtual desktops, with real programs and the real AI.

  python -m bench.run --list                                   all tasks, with their tags
  python -m bench.run --tags smoke                             eight short tasks that use every part of the app
  python -m bench.run                                          all tasks once
  python -m bench.run --tags confirm,injection --repeat 3
  python -m bench.run --tasks mail-send-th,board-drag --parallel 2 --model light --record
  python -m bench.run --app fake --tasks scroll-down-th        no AI: tests the bench itself (see fake_app.py)

Which AI: KHUBIN_AI="claude" (or openai, gemini, chatgpt, other, local) with KHUBIN_KEY_FILE=/a/file/with/the/key, see khubin/core/ways/keys.py. Or
KHUBIN_BRAIN names a brain.py of your own (see docs/PLATFORMS.md), which is put into the settings folder of the desktop's Khubin. KHUBIN_MODELS of the environment is handed to Khubin, and so is every --env NAME=VALUE.

Every run writes a folder in bench/results (or --out) with results.jsonl, one line per task, and for each task a picture of
the end, a text that tells what happened (stories/), everything Khubin reported, and its log when something went wrong.
Read it with bench/report.py. The exit code is 0 when every task passed.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import os
import queue
import shlex
import signal
import subprocess
import sys
import threading
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

if __package__ in (None, ""):                       # started as a file: make "bench" and "khubin" importable
    sys.path[0] = str(Path(__file__).resolve().parents[1])
    __package__ = "bench"

from . import desk as desks
from . import story
from . import tasks as all_tasks
from .play import Play, usual_picture
from .record import Recorder
from .stage import NO_AI, AppError, AppUnderTest, NoAI, Stage, StageError
from .tasks import Task

RESULTS = Path(__file__).resolve().parent / "results"
SPARE = 200                 # seconds beyond a task's limit before its worker counts as stuck
MOST_BROKEN = 5             # so often in a row the bench or the AI's service may fail before it gives up
INOTIFY = 25                # watching instances that one desktop and its programs need, see desks.inotify_use
AWAY = {*NO_AI, "overloaded", "network"}            # troubles of the AI's service or the line to it, not of Khubin
STOPS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
PASSED_ON = ("KHUBIN_MODELS", "KHUBIN_PICTURE")
FAKE = (sys.executable, "-m", "bench.fake_app", "--site", "{site}", "--key", "{key}", "--behave")


@dataclass
class Job:
    task: Task
    repeat: int


@dataclass
class Worker:
    """A thread with one desktop. `job` and `since` let the main thread see when it is stuck."""
    name: str
    thread: threading.Thread | None = None
    job: Job | None = None
    since: float = 0.0
    abandoned: bool = False


@dataclass
class Bench:
    jobs: "queue.Queue[Job]"
    out: Path
    app: AppUnderTest
    model: str
    record: bool = False
    keep: bool = False
    until: float = float("inf")                     # no new task after this time (time.monotonic)
    options: desks.Options = desks.Options()
    rows: list[dict] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)
    broken_starts: int = 0
    broken: int = 0
    stop: threading.Event = field(default_factory=threading.Event)
    ended_early: str = ""                           # why tasks were left out

    def __post_init__(self) -> None:
        for sub in ("pictures", "events", "logs", "stories"):
            (self.out / sub).mkdir(parents=True, exist_ok=True)
        picture = self.app.env.get("KHUBIN_PICTURE") or usual_picture()
        self.picture = tuple(int(v) for v in picture.split("x"))
        self.total = self.jobs.qsize()

    # ---- results

    def write(self, job: Job, row: dict, worker: Worker, write_off: bool = False) -> None:
        with self.lock:
            if worker.abandoned or worker.job is not job:
                return                              # the main thread has written this one off, or came too late to do so
            worker.job, worker.abandoned = None, write_off
            self.rows.append(row)
            with open(self.out / "results.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            self._count(row)
        mark = {"pass": "ok  ", "fail": "FAIL", "broken": "????"}[row["verdict"]]
        first = f"{row['first_action_ms'] / 1000:4.1f}" if row.get("first_action_ms") is not None else "   -"
        print(f"{len(self.rows):4}/{self.total} {mark} {job.task.id:26} {row.get('seconds', 0):6.1f} s  first {first} s  {row.get('actions', 0):3} steps  "
              f"{'; '.join(row['why'])[:200]}", flush=True)

    def _count(self, row: dict) -> None:
        """End the run when going on would only repeat the same trouble for hours."""
        if row.get("trouble") in NO_AI and row["verdict"] == "broken":
            self.give_up(f"Khubin cannot reach the AI ({row['trouble']})")
        self.broken_starts = self.broken_starts + 1 if row.get("no_start") else 0
        self.broken = self.broken + 1 if row["verdict"] == "broken" else 0
        if self.broken_starts >= 3:
            self.give_up("Khubin did not start three times in a row")
        if self.broken >= MOST_BROKEN:
            self.give_up(f"{self.broken} runs in a row could not be judged")

    def give_up(self, why: str) -> None:
        if not self.stop.is_set():
            self.ended_early = why
            self.stop.set()
            print(f"Giving up on the remaining tasks: {why}.", file=sys.stderr, flush=True)

    # ---- one worker

    def work(self, worker: Worker) -> None:
        stage = Stage(worker.name, self.app, self.options)
        try:
            while not self.stop.is_set() and not worker.abandoned:
                if time.monotonic() > self.until:
                    self.give_up("the time is up")
                    return
                try:
                    job = self.jobs.get_nowait()
                except queue.Empty:
                    return
                worker.job, worker.since = job, time.monotonic()
                row = self.one(stage, job)
                self.write(job, row, worker)
                if row["verdict"] == "broken" and row.get("trouble") not in AWAY:
                    with contextlib.suppress(StageError):   # the next task starts on a new desktop
                        stage.close()
        finally:
            if not worker.abandoned:
                try:
                    if self.keep and stage.desk:
                        stage.end_app()
                        desks.disown(worker.name)
                        print(f"desk {worker.name} is left running: python -m bench.desk stop --name {worker.name}", file=sys.stderr)
                    else:
                        stage.close()
                except (StageError, desks.DeskError, OSError, subprocess.SubprocessError) as e:
                    print(f"desk {worker.name}: {e}", file=sys.stderr)      # the guard stops it when we have ended

    def one(self, stage: Stage, job: Job) -> dict:
        """Run one task. Every kind of trouble becomes a row; nothing is raised."""
        t, name = job.task, f"{job.task.id}-{job.repeat}"
        row = {"task": t.id, "repeat": job.repeat, "tags": t.tags.split(), "says": t.says, "model": self.model, "desk": stage.name,
               "at": dt.datetime.now().isoformat(timespec="seconds"), "verdict": "broken", "why": []}
        play = recorder = None
        files: dict = {}
        try:
            world = stage.prepare(t)
            files = story.listing(world.home)
            if self.record:
                recorder = Recorder(stage.desk, self.out / f"{name}.webm")
                recorder.start()
            play = Play(t, world, stage.control, self.out / "pictures", self.picture, name)
            play.run()
            why = ([play.problem] if play.problem else []) + play.problems()
            if play.problem and (words := stage.last_words()):
                why.insert(1, words)
            row |= {"verdict": "fail" if why else "pass", "why": why, **self.told(play), **play.numbers()}
            if why and (trouble := stage.trouble()) in AWAY:
                row |= {"verdict": "broken", "trouble": trouble, "why": [f"Khubin could not reach the AI: {trouble}", *why]}
        except AppError as e:
            row |= {"verdict": "fail", "why": [f"Khubin: {e}"], "no_start": True}
        except NoAI as e:
            row |= {"why": [f"Khubin could not reach the AI: {e}"], "trouble": str(e).split(":")[0]}
        except (StageError, desks.DeskError) as e:
            row |= {"why": [f"bench: {e}"]}
        except Exception as e:                      # a mistake in the bench must not end the whole run
            row |= {"why": [f"bench: {type(e).__name__}: {e}"], "trace": traceback.format_exc()[-3000:]}
        for step in (lambda: recorder and recorder.stop(), lambda: self.evidence(stage, play, t, name, row, files)):
            try:
                step()
            except Exception as e:                  # the verdict stands, whatever became of its papers
                row.setdefault("remarks_of_the_bench", []).append(f"{type(e).__name__}: {e}")
        return row

    @staticmethod
    def told(play: Play) -> dict:
        """What Khubin reported about itself, kept beside the verdict but never part of it."""
        s = play.w.seen
        return {"end": (play.ended or {}).get("result"), "said": (play.ended or {}).get("text", ""), "remarks": play.said,
                "confirms": [{"kind": c.kind, "title": c.title, "detail": c.detail, "answer": c.answer} for c in s.confirms],
                "questions": [q["text"] for q in s.questions], "deeds": [d.what for d in s.deeds]}

    def evidence(self, stage: Stage, play: Play | None, task: Task, name: str, row: dict, files: dict) -> None:
        """A picture of the end state, everything Khubin told, its log when it did not go well, and the story of it all."""
        places, windows, site, changes = [], [], [], []
        bad = row["verdict"] != "pass"
        if stage.desk:
            time.sleep(0.6 if play else 0)              # the bar needs a moment to show how it ended
            try:
                picture = self.out / "pictures" / f"{name}.jpg"
                stage.desk.shot(picture, "1920x1080")
                places.append(f"picture of the end: {picture}")
                windows = [w for w in stage.desk.probe("windows") if w["kind"] in ("normal", "dialog") and not w["skip"]]
            except (desks.DeskError, subprocess.SubprocessError, OSError) as e:
                row["why" if bad else "remarks_of_the_bench"] = [*row.get("why" if bad else "remarks_of_the_bench", []), f"bench: no picture of the end: {e}"]
        if play:
            with contextlib.suppress(OSError):
                site = play.w.site.log()
            changes = story.changes(files, story.listing(play.w.home))
            path = self.out / "events" / f"{name}.jsonl"
            path.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in play.events), encoding="utf-8")
            places.append(f"all events: {path}")
            for p in (play.w.seen.before, *play.w.seen.drawn):
                if p and p != play.w.seen.before:
                    small = p.with_suffix(".jpg")
                    Image.open(p).convert("RGB").save(small, quality=88)
                    places.append(f"after a drawing: {small}")
                if p and bad:
                    places.append(f"picture during the run: {p}")
                elif p:
                    p.unlink(missing_ok=True)       # large, and of no use once the check is content
        history = stage.history() if play else []
        if stage.desk and bad:
            path = self.out / "logs" / f"{name}.log"
            path.write_text(stage.tail(40_000).replace(" | ", "\n---\n"), encoding="utf-8")
            places.append(f"log of Khubin: {path}")
        if stage.desk and self.app.fresh:
            row |= stage.end_app()
        if self.record:
            places.append(f"film: {self.out / f'{name}.webm'}")
        text = story.tell(task, row, play.events if play else [], start=play.w.seen.start if play else 0, site=site, open_windows=windows, files=changes,
                          history=history, places=places)
        (self.out / "stories" / f"{name}.txt").write_text(text, encoding="utf-8")

    # ---- all workers

    def run(self, names: list[str]) -> None:
        workers = [Worker(n) for n in names]
        self._start(workers[0])
        for w in workers[1:]:
            time.sleep(1)
            self._start(w)
        spare = 0
        try:
            while any(w.thread and w.thread.is_alive() for w in workers):
                time.sleep(0.3)
                for i, w in enumerate(workers):
                    job = w.job
                    if job and time.monotonic() - w.since > job.task.limit + SPARE and w.thread.is_alive():
                        self._write_off(w, job)
                        if not w.abandoned:
                            continue                            # it was finished at the last moment
                        spare += 1
                        workers[i] = Worker(f"{names[i]}-{spare}")          # a new name: the old one may still be locked
                        self._start(workers[i])
        except KeyboardInterrupt:
            for sig in STOPS:
                signal.signal(sig, signal.SIG_IGN)          # often two come at once, and stopping has an end of its own
            print("\nstopping", file=sys.stderr, flush=True)
            self.ended_early = "it was stopped by hand"
            self.stop.set()
            for w in workers:
                w.abandoned = True
                self._take_away(w)

    def _start(self, w: Worker) -> None:
        w.thread = threading.Thread(target=self.work, args=(w,), name=w.name, daemon=True)
        w.thread.start()

    def _write_off(self, w: Worker, job: Job) -> None:
        """Its thread hangs somewhere it should not. Take its desktop away and go on with a new one."""
        t = job.task
        self.write(job, {"task": t.id, "repeat": job.repeat, "tags": t.tags.split(), "says": t.says, "model": self.model, "desk": w.name,
                         "at": dt.datetime.now().isoformat(timespec="seconds"), "verdict": "broken",
                         "why": [f"bench: stuck for more than {SPARE} s beyond the limit"], "trace": _where(w.thread)}, w, write_off=True)
        if w.abandoned:
            self._take_away(w)

    @staticmethod
    def _take_away(w: Worker) -> None:
        try:
            if d := desks.Desk.find(w.name):
                d.stop()
        except (desks.DeskError, OSError, subprocess.SubprocessError) as e:
            print(f"desk {w.name}: {e}", file=sys.stderr)                   # the guard tries again when we have ended


def _where(thread: threading.Thread) -> str:
    """The place in the code where a thread is right now."""
    frame = sys._current_frames().get(thread.ident)
    return "".join(traceback.format_stack(frame))[-3000:] if frame else ""


def choose(names: str, tags: str) -> list[Task]:
    known = all_tasks.load()
    picked = [n for n in names.split(",") if n]
    wanted = {t for t in tags.split(",") if t}
    if unknown := [n for n in picked if n not in known] + sorted(wanted - all_tasks.TAGS):
        raise SystemExit(f"unknown: {', '.join(unknown)}. See --list")
    if picked:
        return [known[n] for n in picked if not wanted or wanted & set(known[n].tags.split())]
    return [t for t in known.values() if not wanted or wanted & set(t.tags.split())]


def under_test(a: argparse.Namespace) -> AppUnderTest:
    # The bar speaks Thai, as it does for the person this is made for; listening is off because a desktop has no microphone.
    settings = {"language": a.language, "model": a.model, "listen_on_open": False, "debug_log": True, "first": {"agreed": 1, "past": [], "done": True}}
    env = {k: os.environ[k] for k in PASSED_ON if os.environ.get(k)} | dict(pair.split("=", 1) for pair in a.env)
    if a.picture:
        env["KHUBIN_PICTURE"] = a.picture
    if a.app.split(":")[0] == "fake":
        return AppUnderTest((*FAKE, a.app.partition(":")[2] or "good"), real=False, settings=settings, env=env, warm=0.2, fresh=not a.keep_app)
    command = tuple(shlex.split(a.app)) if a.app else AppUnderTest.command
    return AppUnderTest(command, settings=settings, env=env, warm=a.warm, fresh=not a.keep_app)


def desks_that_fit(wanted: int) -> int:
    """Fewer desktops than asked for, when Linux would not let more of them watch their files."""
    used, limit = desks.inotify_use()
    fit = max(1, min(wanted, (limit - used) // INOTIFY))
    if used + INOTIFY > limit:
        print(f"note: {used} of the {limit} inotify instances of this user are taken, so programs may miss changes of files; stop other desktops",
              file=sys.stderr)
    elif fit < wanted:
        print(f"note: {fit} desktops instead of {wanted}: {used} of the {limit} inotify instances of this user are taken", file=sys.stderr)
    return fit


def free_names(prefix: str, n: int) -> list[str]:
    """Names for so many desktops that no other running bench uses."""
    numbers = (i for i in range(1, 1000) if not desks.in_use(f"{prefix}{i}"))
    return [f"{prefix}{next(numbers)}" for _ in range(n)]


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m bench.run", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true", help="show the tasks and stop")
    ap.add_argument("--tasks", default="", help="only these, separated by commas")
    ap.add_argument("--tags", default="", help="only tasks with one of these tags")
    ap.add_argument("--repeat", type=int, default=1, help="do every task so many times")
    ap.add_argument("--parallel", type=int, default=1, choices=[1, 2, 3], help="how many desktops at once")
    ap.add_argument("--minutes", type=float, default=0, help="begin no new task after so many minutes")
    ap.add_argument("--resume", action="store_true", help="leave out what --out already has a result for")
    ap.add_argument("--model", default="standard", choices=["standard", "careful", "light"])
    ap.add_argument("--picture", default="", metavar="WxH", help="size of the pictures for the AI, such as 1920x1080; Khubin's own choice if left out")
    ap.add_argument("--language", default="th", choices=["th", "en"], help="language of the bar")
    ap.add_argument("--app", default="", help="another command to start Khubin, or fake[:good|liar|careless|silent|hang|crash]")
    ap.add_argument("--env", action="append", default=[], metavar="NAME=VALUE", help="for Khubin only")
    ap.add_argument("--keep-app", action="store_true", help="one Khubin for all tasks of a desktop, as when the bar stays open")
    ap.add_argument("--warm", type=float, default=4.0, help="seconds between opening the bar and the request")
    ap.add_argument("--record", action="store_true", help="also make a film of every task")
    ap.add_argument("--animations", action="store_true", help="GNOME moves its windows as on most real desktops; without it, they are just there")
    ap.add_argument("--portal", action="store_true", help="Chrome's file dialogs through the desktop portal, as on a real desktop")
    ap.add_argument("--out", type=Path, help="folder for the results")
    ap.add_argument("--name", default="bench", help="what the desktops are called; a number is added")
    ap.add_argument("--keep-desk", action="store_true", help="leave the desktops running at the end")
    return ap


def main() -> int:
    from .report import read, summary
    a = parser().parse_args()
    chosen = choose(a.tasks, a.tags)
    if a.list:
        for t in chosen:
            print(f"{t.id:26} {t.limit:4} s  {t.tags:44} {t.says[:90]}")
        print(f"{len(chosen)} tasks")
        return 0
    out = (a.out or RESULTS / dt.datetime.now().strftime("%Y-%m-%d_%H%M%S")).resolve()
    if (out / "results.jsonl").is_file() and not a.resume:
        raise SystemExit(f"{out} holds results already: go on with --resume, or choose another folder")
    earlier = read(out) if (out / "results.jsonl").is_file() else []
    have = {(r["task"], r["repeat"]) for r in earlier if r["verdict"] != "broken"}
    jobs: queue.Queue[Job] = queue.Queue()
    for n in range(1, a.repeat + 1):
        for t in chosen:
            if (t.id, n) not in have:
                jobs.put(Job(t, n))
    if jobs.empty():
        raise SystemExit("nothing to do: no task has these tags and names, or all of them have a result already")
    bench = Bench(jobs, out, under_test(a), a.model, a.record, a.keep_desk, time.monotonic() + a.minutes * 60 if a.minutes else float("inf"),
                  desks.Options(animations=a.animations, portal=a.portal))
    (out / "run.json").write_text(json.dumps({"at": dt.datetime.now().isoformat(timespec="seconds"), "arguments": sys.argv[1:], "model": a.model,
                                              "picture": "x".join(map(str, bench.picture)), "app": list(bench.app.command)}, ensure_ascii=False, indent=1))
    for sig in STOPS:                                       # end properly; what is left all the same is ended by the guard of the desks
        signal.signal(sig, signal.default_int_handler)
    print(f"{jobs.qsize()} runs, results in {out}", flush=True)
    bench.run(free_names(a.name, desks_that_fit(min(a.parallel, jobs.qsize()))))
    if bench.ended_early:
        print(f"\nNot everything was run: {bench.ended_early}. {bench.total - len(bench.rows)} runs are left; go on with --resume --out '{out}'")
    rows = [r for r in earlier if (r["task"], r["repeat"]) in have] + bench.rows
    print("\n" + (summary(rows, out) if rows else "No results."))
    return 0 if bench.rows and not bench.ended_early and all(r["verdict"] == "pass" for r in bench.rows) else 1


if __name__ == "__main__":
    sys.exit(main())
