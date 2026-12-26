"""`khubin doctor`: what it says has to be of use, in both languages."""
import os
import re

import pytest

from khubin import doctor, host
from khubin.core.brain import BrainError, Check, ScriptedBrain
from khubin.core.texts import TEXTS


def said(check, thai):
    return "\n".join(check.lines(thai))


@pytest.mark.parametrize("code", ["no_key", "bad_key"])
def test_without_a_way_to_the_ai_the_advice_is_that_of_the_bar(home, monkeypatch, code):
    def nothing():
        raise BrainError(code, "nobody has entered one")
    monkeypatch.setattr(doctor, "load", nothing)
    check, = doctor.ai()
    for thai in (True, False):
        assert TEXTS[code][0 if thai else 1] in said(check, thai) and TEXTS[code + "_sub"][0 if thai else 1] in said(check, thai)


@pytest.mark.parametrize("env", [{}, {"DISPLAY": ":7", "XDG_SESSION_TYPE": "wayland"}, {"DISPLAY": ":7"}])
@pytest.mark.skipif(host.NAME != "linux", reason="what can be wrong with a session of Linux")
def test_the_session_is_explained_in_both_languages(monkeypatch, env):
    for name in ("DISPLAY", "XDG_SESSION_TYPE"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    check = doctor.session()
    for line in check.lines(thai=True):
        assert re.search("[ก-ฮ]", line), line
    assert not re.search("[ก-ฮ]", said(check, thai=False))
    assert len(check.lines(True)) == (1 if check.ok else 2), "what is wrong comes with what to do"


async def test_the_reason_why_a_part_does_not_work_is_told_in_both_languages(monkeypatch):
    async def broken(name):
        return None, f"{name} stopped: no such file"
    monkeypatch.setattr(doctor, "helper", broken)
    checks = await doctor.helpers()
    assert [c.ok for c in checks] == [False, False]
    for check in checks:
        assert "stopped: no such file" in said(check, True) and "stopped: no such file" in said(check, False)


@pytest.mark.parametrize("allowed", [{}, {"screen": True, "control": True}, {"screen": False, "control": True}, {"screen": False, "control": False}])
async def test_what_the_system_does_not_allow_yet_is_told(monkeypatch, allowed):
    """{}: a driver that does not even know the question."""
    async def fine(name):
        return ({"screen": [1920, 1080], "scale": 1, "a11y": True, "allowed": allowed} if name == "driver" else {"mics": [], "engine": "x", "error": None}), ""
    monkeypatch.setattr(doctor, "helper", fine)
    bad = [c for c in await doctor.helpers() if c.ok is False]
    assert [c.en for c in bad] == [TEXTS[f"not_allowed_{what}"][1] for what in ("screen", "control") if allowed.get(what) is False]
    assert all(len(c.lines(True)) == 2 for c in bad)


def test_a_file_of_ones_own_is_named_and_what_it_says_is_believed(home, monkeypatch):
    (home / "config").mkdir(exist_ok=True)
    file = home / "config/brain.py"
    file.write_text("from khubin.core.brain import Check\n"
                    "class Brain:\n    models = {'standard': 'mine'}\n"
                    "    @classmethod\n    def check(cls): return [Check(True, 'ต่อแล้ว', 'connected')]\n")
    assert [c.en for c in doctor.ai()] == [f"Reaches the AI through a file of your own ({file})", "connected"]
    file.write_text("class Brain:\n    models = {'standard': 'mine'}\n    def check(): return 1 / 0\n")
    os.utime(file, (1, 1))                      # quicker than any person, and than the clock of Windows: it would count as the same file
    assert [c.ok for c in doctor.ai()] == [True, False] and "ZeroDivisionError" in doctor.ai()[1].en
    for n, broken in enumerate(("this is no Python", "import a_module_that_is_not_here", "x = 1"), 2):
        file.write_text(broken)
        os.utime(file, (n, n))
        check, = doctor.ai()
        assert not check.ok and "brain.py" in check.en and "brain.py" in check.th and len(check.lines(True)) == 1


def test_all_in_all(home, monkeypatch, capsys):
    """The last line is what somebody reads who is in a hurry."""
    async def fine():
        return [Check(None, "ไม่มีไมโครโฟน", "no microphone")]
    monkeypatch.setattr(doctor, "session", lambda: Check(True, "จอ", "screen"))
    monkeypatch.setattr(doctor, "helpers", fine)
    monkeypatch.setattr(doctor, "eyes", lambda: Check(True, "ตา", "eyes"))
    monkeypatch.setattr(doctor, "phone", lambda: Check(None, "มือถือ", "phone"))
    monkeypatch.setattr(doctor, "load", lambda: ScriptedBrain)
    assert doctor.main() == 0 and capsys.readouterr().out.strip().endswith("พร้อมใช้งาน (scripted)")
    monkeypatch.setattr(doctor, "eyes", lambda: Check(False, "ตา", "eyes", TEXTS["models_fix"]))
    assert doctor.main() == 1 and capsys.readouterr().out.strip().endswith("ต้องแก้ 1 อย่าง")
    monkeypatch.setattr(doctor, "session", lambda: Check(False, "จอ", "screen", "log in"))
    assert doctor.main() == 1 and "eyes" not in capsys.readouterr().out, "without a screen the rest says nothing"
