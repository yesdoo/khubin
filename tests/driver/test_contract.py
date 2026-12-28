"""Does a system bring along all that khubin/driver/system.py asks for, with the same names? And does the shared part keep to its side?

Asked of the desktop in pretend.py, so that it stays true to the contract, and of the folder of this computer."""
import ast
import importlib.util
import inspect
import subprocess
import sys
from pathlib import Path

import pytest

from khubin.driver import keys, own, system

DRIVER = Path(system.__file__).parent
SHARED = sorted(p.stem for p in DRIVER.glob("*.py") if p.stem not in ("__init__", "__main__"))
ONLY_WHEN_SEEN = {"without", "without_drawings", "hidden", "programs", "shape"}       # what own.Unseen has for everybody else


def asked(protocol) -> dict:
    """name -> what it is declared as: a function, or the text of its type."""
    out = {n: f for n, f in vars(protocol).items() if inspect.isfunction(f) and f.__module__ == system.__name__}
    return out | {n: t for n, t in protocol.__annotations__.items()}


def test_everything_is_there(here):
    for name, want in asked(system.System).items():
        assert hasattr(here, name), f"the system has no {name}"
        if callable(want):
            fits(getattr(here, name), want, name)
    for name in ("Screen", "Hand", "Keyboard", "Watch"):
        for method, want in asked(getattr(system, name)).items():
            made = getattr(here, name)
            assert hasattr(made, method), f"{name} has no {method}"
            if callable(want):
                fits(getattr(made, method), want, f"{name}.{method}")


def fits(have, want, name: str) -> None:
    """The same parameters under the same names, those without a name in a call in the same order. More of them have to have a default."""
    wanted, given = ({n: p for n, p in inspect.signature(f).parameters.items() if n != "self"} for f in (want, have))
    for n, p in wanted.items():
        assert n in given, f"{name}({', '.join(given)}) does not take {n}"
        assert p.default is p.empty or given[n].default is not p.empty, f"{name}: {n} may be left out"
    first = [n for n, p in wanted.items() if p.default is p.empty]
    assert list(given)[:len(first)] == first, f"{name}({', '.join(given)}) has another order than {', '.join(first)}"
    for n, p in given.items():
        assert n in wanted or p.default is not p.empty or p.kind in (p.VAR_KEYWORD, p.VAR_POSITIONAL), f"{name} asks for {n}, which nobody gives it"


def test_values_that_make_sense(here):
    assert here.COMMAND in ("ctrl", "super") and isinstance(here.Screen.sees_us, bool)
    assert here.Screen.sees_us or issubclass(here.Screen, own.Unseen) or all(n in vars(here.Screen) for n in ONLY_WHEN_SEEN)
    assert importlib.util.find_spec(here.READER), f"there is no module {here.READER}"
    assert not here.WATCHER or importlib.util.find_spec(here.WATCHER), f"there is no module {here.WATCHER}"
    for mods, key in here.CLOSES_WINDOW | here.MAY_CLOSE_WINDOW:
        assert all(m in keys.NAMES for m in mods) and (len(key) == 1 or key in keys.NAMES)
    assert here.CLOSES_WINDOW and not here.CLOSES_WINDOW & here.MAY_CLOSE_WINDOW


def test_the_main_thread_is_given_back_when_the_work_is_done(here):
    did = []
    here.run(lambda: did.append(1))
    assert did == [1]


def test_what_needs_no_screen_can_be_asked(here):
    allowed = here.allowed()
    assert set(allowed) == {"screen", "control"} and all(isinstance(v, bool) for v in allowed.values())
    assert here.keeps(keys.parse("super+d", here.COMMAND)[0]) in (True, False)
    there = here.programs()
    assert here.programs() is there, "the same object as long as nothing was installed"
    for id_, p in there.items():
        assert p.id == id_ and p.name and p.name in p.names and "" not in p.names
        assert all(isinstance(w, str) for w in (p.exec, *p.names, *p.kinds, *p.keywords, *p.categories, *p.technical))
        assert isinstance(p.hidden, bool) and isinstance(p.terminal, bool)
    assert isinstance(here.default_for("https"), str) and here.default_for("no-such-thing-at-all") == ""
    assert here.cpu_seconds(2**22 + 1) == 0


# ------------------------------------------------------------------ the other side


@pytest.mark.parametrize("name", SHARED)
def test_the_shared_part_knows_no_system(name):
    """It imports from no folder of a system, and asks nobody which one it runs on."""
    tree = ast.parse((DRIVER / f"{name}.py").read_text("utf-8"))
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom):
            what = {*(n.module or "").split("."), *(a.name for a in n.names)}
        elif isinstance(n, ast.Import):
            what = {part for a in n.names for part in a.name.split(".")}
        elif isinstance(n, ast.Attribute):
            assert name == "system" or (getattr(n.value, "id", ""), n.attr) not in (("sys", "platform"), ("os", "name"), ("platform", "system")), f"line {n.lineno}"
            continue
        else:
            continue
        assert not what & {*system.FOLDERS.values(), "gi", "ctypes", "winreg", "objc"}, f"line {n.lineno}"
        assert "here" not in what, f"line {n.lineno}: it is handed in, see __main__.py"


def test_the_shared_part_can_be_read_without_any_desktop():
    code = (f"import sys; sys.path.insert(0, {str(DRIVER.parents[1])!r})\nfor m in {SHARED}: __import__('khubin.driver.' + m)\n"
            f"print([m for m in sys.modules if m.startswith('khubin.driver.') and m.split('.')[2] in {list(system.FOLDERS.values())}])")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert r.stdout.strip() == "[]", r.stdout + r.stderr


def test_a_system_that_nobody_has_written_a_driver_for():
    with pytest.raises(system.NotHere):
        system.load("plan9")
