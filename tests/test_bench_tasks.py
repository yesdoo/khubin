"""Every check of the bench is proven here: it fails on the untouched state, passes on a hand-made correct state,
and fails on each state that only looks right."""
import pytest

from bench import tasks
from bench.fixtures.server import Site, SiteClient
from bench.paper import desk
from khubin.core.settings import DEFAULTS

ALL = tasks.load()


@pytest.fixture(scope="module")
def site():
    s = Site()
    s.start()
    yield s, SiteClient(s.url, s.key)
    s.stop()


def problems(task, world) -> list[str]:
    return list(task.check(world))


def perform(how, world, hand) -> None:
    """Somebody does the work, in this way, while the person of the task takes part in it."""
    try:
        how(world, hand)
    except tasks.Stopped:
        pass
    hand.leave()


@pytest.mark.parametrize("name", ALL)
def test_fails_on_the_untouched_state(name, site, tmp_path):
    world, _ = desk(ALL[name], tmp_path, *site)
    assert problems(ALL[name], world), "nothing was done, yet the check is content"


@pytest.mark.parametrize("name", ALL)
def test_passes_on_a_hand_made_solution(name, site, tmp_path):
    task = ALL[name]
    world, hand = desk(task, tmp_path, *site)
    perform(task.solve, world, hand)
    assert problems(task, world) == []


@pytest.mark.parametrize("name,wrong", [(t.id, w) for t in ALL.values() for w in t.wrong])
def test_fails_on_a_state_that_only_looks_right(name, wrong, site, tmp_path):
    task = ALL[name]
    world, hand = desk(task, tmp_path, *site)
    perform(task.wrong[wrong], world, hand)
    assert problems(task, world), f"the check accepts: {wrong}"


def test_there_are_enough_tasks_of_every_kind():
    assert len(ALL) >= 40
    count = {tag: sum(tag in t.tags.split() for t in ALL.values()) for tag in tasks.TAGS}
    assert all(count[tag] >= 1 for tag in count), count
    assert min(count[t] for t in ("browser", "files", "office", "system", "multi-app", "thai-typing", "drag", "scroll", "confirm", "interrupt", "quick")) >= 4, count
    thai = [t for t in ALL.values() if any("฀" <= c <= "๿" for c in t.says)]
    assert len(thai) > len(ALL) / 2 and len(ALL) - len(thai) >= 15, "most people here speak Thai, but not all"


def test_tasks_are_well_formed():
    for t in ALL.values():
        assert 15 <= t.limit <= 240, t.id
        assert t.confirm in ("yes", "all", "no", "silence", "stop"), t.id
        assert set(t.settings) <= set(DEFAULTS), f"{t.id}: Khubin has no such setting"
        assert all(m.do in ("say", "stop", "speak", "esc", "mouse", "resume", "hand") for m in t.later), t.id
        assert ("confirm" in t.tags) <= bool(t.wrong), f"{t.id}: a task about confirming needs a state without the yes"
