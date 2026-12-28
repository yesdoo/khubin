"""The whole Khubin on a virtual desktop, and a yes that is given with the mouse while a menu of another program is open: one click, and it is done."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

from bench import desk as desks
from bench.ui_gallery import close_overview

PROJECT = Path(__file__).resolve().parents[3]


@pytest.mark.desk
def test_one_click_is_enough_and_it_is_only_for_what_they_saw(tmp_path):
    try:
        desk, _ = desks.start(os.environ.get("KHUBIN_TEST_DESK", "ui-tests"), desks.Options(animations=True), owner=os.getpid())
    except desks.DeskError as e:
        pytest.skip(f"no virtual desktop: {e}")
    close_overview(desk)
    env = {"KHUBIN_REAL_DESKTOP": "yes", "PYTHONPATH": str(PROJECT), "PYTHONDONTWRITEBYTECODE": "1", **{k: v for k, v in os.environ.items() if k == "KHUBIN_MODELS"}}
    command = desk.command([sys.executable, "-m", "tests.real.menus", tmp_path, "yes_once", "another_row_has_come"], env, write=[tmp_path])
    r = subprocess.run(command, cwd=PROJECT, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=200)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-1500:]
