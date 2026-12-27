"""The names that the parts of the Windows package have to agree on: khubin.c, khubin.iss and khubin/host/win.py. Whether the installer works is
seen on real machines only, by tests/real/win_setup.py."""
import re
import sys
from pathlib import Path

import pytest

from khubin.host import win

ROOT = Path(__file__).parents[1]
C, ISS = ((ROOT / "packaging/win" / name).read_text("utf-8-sig") for name in ("khubin.c", "khubin.iss"))


def in_c(name: str) -> str:
    return re.search(rf'^#define {name} L"([^"]+)"', C, re.M)[1].replace("\\\\", "\\")


def test_the_installer_finds_and_ends_the_program_by_the_names_that_it_uses():
    assert f"Alive = '{in_c('ALIVE')}';" in ISS and f"Leave = '{in_c('LEAVE')}';" in ISS
    assert f'#define AppUserModelId "{in_c("APP_ID")}"' in ISS


def test_the_uninstaller_removes_the_folders_that_khubin_makes(monkeypatch):
    for name in ("KHUBIN_HOME", "KHUBIN_MODELS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LOCALAPPDATA", "/local")
    monkeypatch.setenv("APPDATA", "/roaming")
    assert r"RemoveFolder(ExpandConstant('{localappdata}\Khubin'))" in ISS and r"RemoveFolder(ExpandConstant('{userappdata}\Khubin'))" in ISS
    assert win.config_dir() == Path("/roaming/Khubin")                  # the only one that it asks about
    assert all(f().is_relative_to("/local/Khubin") for f in (win.state_dir, win.cache_dir, win.models_dir, win.runtime_dir))


def test_the_oldest_windows_is_the_same_for_both():
    assert f"MinVersion=10.0.{win.OLDEST}" in ISS


@pytest.mark.parametrize("runs, helper", [("bin/khubin.exe", "khubinw.exe"), ("khubinw.exe", "khubinw.exe"), ("python.exe", "python.exe")])
def test_helpers_are_never_the_program_for_a_terminal(monkeypatch, tmp_path, runs, helper):
    monkeypatch.setattr(sys, "executable", str(tmp_path / runs))
    assert win.python() == str(tmp_path / helper)
