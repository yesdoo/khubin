"""Which AI is used: the one with a key, or a file of the person's own."""
import inspect
import sys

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
    (home / "config").mkdir()
    (home / "config/brain.py").write_text(OWN % 1)
    assert load().n == 1 and load() is load(), "it is read once"
    (home / "config/brain.py").write_text(OWN % 2 + "# another version\n")
    assert load().n == 2, "and once more when it was changed"


@pytest.mark.parametrize("text,says", [("import nothing_like_that", "nothing_like_that"), ("class Brain(", "SyntaxError"), ("x = 1", "no class Brain"),
                                        ("class Brain: pass", "which models"), ("class Brain: models = {}", "which models")])
def test_a_file_that_does_not_work_is_a_problem_with_words(home, text, says):
    (home / "config").mkdir()
    (home / "config/brain.py").write_text(text)
    with pytest.raises(BrainError) as e:
        load()
    assert e.value.code == "own_brain" and says in str(e.value) and e.value.final and {"own_brain", "own_brain_sub"} <= set(TEXTS)


def test_without_it_everybody_gets_the_one_with_a_key(home, monkeypatch):
    class ApiBrain(ScriptedBrain):
        pass
    monkeypatch.setitem(sys.modules, "khubin.core.brain_api", type(sys)("khubin.core.brain_api"))
    sys.modules["khubin.core.brain_api"].ApiBrain = ApiBrain
    assert load() is ApiBrain
    monkeypatch.setitem(sys.modules, "khubin.core.brain_api", type(sys)("khubin.core.brain_api"))
    with pytest.raises(ImportError):
        load()                                          # a mistake in it is not "you have no key"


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
    for code in B.FINAL | {"overloaded", "network", "too_long", "unknown"}:
        assert code in TEXTS and BrainError(code).final is (code in B.FINAL)
    e = BrainError("signed_out", says=("ก", "a"), fix=("ข", "b"), final=True)
    assert (e.says, e.fix, e.final, str(e)) == (("ก", "a"), ("ข", "b"), True, "signed_out")
