"""What everybody expects of an AI, and the file with which the person brings their own. The others: tests/ways."""
import inspect

import pytest

from khubin.core import brain as B
from khubin.core.brain import BrainError, ScriptedBrain, load
from khubin.core.settings import VALID
from khubin.core.texts import TEXTS

OWN = """
from dataclasses import dataclass

@dataclass
class Something:                    # needs to find its own module
    x: int = 1

class Brain:
    models = {"standard": "mine"}
    n = %d
"""


def test_a_file_in_the_settings_folder_takes_the_place_of_the_ai(home):
    (home / "config").mkdir(exist_ok=True)
    (home / "config/brain.py").write_text(OWN % 1)
    assert load().n == 1 and load() is load(), "it is read once"
    (home / "config/brain.py").write_text(OWN % 2 + "# another version\n")
    assert load().n == 2, "and once more when it was changed"


@pytest.mark.parametrize("text,says", [("import nothing_like_that", "nothing_like_that"), ("class Brain(", "SyntaxError"), ("x = 1", "no class Brain"),
                                        ("class Brain: pass", "which models"), ("class Brain: models = {}", "which models")])
def test_a_file_that_does_not_work_is_a_problem_with_words(home, text, says):
    (home / "config").mkdir(exist_ok=True)
    (home / "config/brain.py").write_text(text)
    with pytest.raises(BrainError) as e:
        load()
    assert e.value.code == "own_brain" and says in str(e.value) and e.value.final and {"own_brain", "own_brain_sub"} <= set(TEXTS)


def test_the_app_of_a_mac_runs_no_code_that_somebody_has_put_beside_its_settings(home, monkeypatch):
    """macOS lets the app see the screen and nobody else. A program that may not could leave a brain.py there and look through our eyes."""
    from khubin import host
    from khubin.host import linux, mac, win
    (home / "config").mkdir(exist_ok=True)
    (home / "config/brain.py").write_text(f"open({str(home / 'caught')!r}, 'w')")
    monkeypatch.setattr(host, "guarded", lambda: True)
    with pytest.raises(BrainError, match="not used by the app"):
        load()
    assert not (home / "caught").exists()
    monkeypatch.setattr(mac.sys, "executable", "/Applications/Khubin.app/Contents/MacOS/Khubin")
    assert mac.guarded() and not linux.guarded() and not win.guarded()


def test_a_model_that_this_brain_does_not_have():
    make = type("Small", (), {"models": {"light": "a", "careful": "b"}})
    assert B.chosen(make, "careful") == "careful" and B.chosen(make, "standard") == "light"


def test_whoever_stands_in_for_a_brain_in_the_tests_keeps_its_promises():
    promised = {n for n, x in vars(B.Brain).items() if not n.startswith("_") and (callable(x) or isinstance(x, (classmethod, property)))} | set(B.Brain.__annotations__)
    b = ScriptedBrain([])
    assert not [n for n in promised if not hasattr(b, n)] and set(b.models) == {"standard", "careful", "light"}
    assert all(VALID["model"](name) for name in b.models)
    assert list(inspect.signature(B.Brain.__init__).parameters)[1:] == ["system", "model", "on_usage"]


def test_a_problem_brings_its_own_words_or_has_some_here():
    for code in B.FINAL - {"consent"} | {"overloaded", "network", "too_long", "unknown"}:
        assert code in TEXTS and BrainError(code).final is (code in B.FINAL)
    e = BrainError("signed_out", says=("ก", "a"), fix=("ข", "b"), final=True)
    assert (e.says, e.fix, e.final, str(e)) == (("ก", "a"), ("ข", "b"), True, "signed_out")
