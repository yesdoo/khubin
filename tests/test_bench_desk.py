"""The bench on a real virtual desktop, with real programs and the fake Khubin: nothing of the AI, everything of the rest.

    pytest tests/test_bench_desk.py        about three minutes
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from bench import desk, report

pytestmark = pytest.mark.desk
PROJECT = Path(__file__).resolve().parents[1]
NAME = os.environ.get("KHUBIN_TEST_DESK", "benchtest")


def bench(out: Path, *args: str, seconds: float = 240) -> tuple[int, list[dict], str]:
    r = subprocess.run([sys.executable, "-m", "bench.run", "--name", NAME, "--out", str(out), *args], cwd=PROJECT, capture_output=True, text=True,
                       timeout=seconds)
    assert (out / "results.jsonl").exists(), r.stdout + r.stderr
    return r.returncode, report.read(out), r.stdout + r.stderr


def nothing_left() -> bool:
    units = subprocess.run(["systemctl", "--user", "list-units", f"{desk._unit(NAME)}*", "--no-legend", "--plain"], capture_output=True, text=True).stdout
    return not [d for d in desk.ROOT.glob(f"{NAME}*")] and "scope" not in units


def test_the_smoke_tasks_pass_and_leave_nothing_behind(tmp_path):
    code, rows, text = bench(tmp_path, "--app", "fake", "--tags", "smoke")
    assert code == 0, text
    assert len(rows) == 8 and nothing_left()
    for r in rows:
        name = f"{r['task']}-{r['repeat']}"
        assert (tmp_path / "pictures" / f"{name}.jpg").stat().st_size > 50_000 and "END: " in (tmp_path / "stories" / f"{name}.txt").read_text(), name


def test_settings_reach_the_app_and_a_film_is_made(tmp_path):
    code, rows, text = bench(tmp_path, "--app", "fake", "--tasks", "mail-countdown,theme-light,scroll-down-th", "--keep-app", "--record")
    assert code == 0, text
    assert [r["task"] for r in rows] == ["mail-countdown", "theme-light", "scroll-down-th"]
    for r in rows:
        assert "remarks_of_the_bench" not in r and (tmp_path / f"{r['task']}-1.webm").stat().st_size > 20_000
    assert nothing_left()


def test_a_freeze_and_a_crash_do_not_stop_it(tmp_path):
    code, rows, text = bench(tmp_path / "hang", "--app", "fake:hang", "--tasks", "scroll-down-th")
    assert code == 1 and "froze" in rows[0]["why"][0], text
    code, rows, text = bench(tmp_path / "crash", "--app", "fake:crash", "--tasks", "stop-button")
    assert code == 1 and "crashed" in rows[0]["why"][0] and "code 3" in rows[0]["why"][1], text
    assert nothing_left()


def test_a_desk_is_reused_only_as_long_as_it_fits():
    try:
        d, reused = desk.start(NAME, desk.Options(wm="openbox"))
        assert not reused and d.alive() and json.loads((d.dir / "state.json").read_text())["display"] == d.display
        assert desk.start(NAME, desk.Options(wm="openbox"))[1]
        assert not desk.start(NAME, desk.Options(wm="openbox", scale=1))[1]
        assert desk.Desk.load(NAME).memory() > 1_000_000
    finally:
        desk.Desk.load(NAME).stop()
    assert not (desk.ROOT / NAME).exists()
