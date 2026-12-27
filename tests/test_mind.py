import asyncio
import time

import pytest

from khubin.core.brain import BrainError, ScriptedBrain
from khubin.core.mind import STALE, Mind


class Hanging(ScriptedBrain):
    """Says nothing, like the one request in a hundred that hangs."""

    async def ask(self, text, pictures=()):
        self.asked.append((text, pictures))
        self._stop = asyncio.Event()
        await self._stop.wait()
        return
        yield


class HalfWay(ScriptedBrain):
    async def ask(self, text, pictures=()):
        self.asked.append((text, pictures))
        self._stop = asyncio.Event()
        yield "click 1 2\n"
        await self._stop.wait()


def factory(*brains):
    made = []

    def make():
        b = brains[len(made)] if len(made) < len(brains) else ScriptedBrain(lambda t: "done\n")
        made.append(b)
        return b

    make.made = made
    return make


async def collect(m):
    return "".join([p async for p in m.ask(lambda: "short", lambda: "full", [b"pic"])])


async def test_first_question_gets_the_full_text_later_ones_the_short():
    a = ScriptedBrain(["one\n", "two\n"])
    m = Mind(factory(a))
    await m.start()
    assert await collect(m) == "one\n"
    assert await collect(m) == "two\n"
    assert [t for t, _ in a.asked] == ["full", "short"]
    await m.close()


async def test_spare_answers_when_the_first_hangs():
    a, b = Hanging([]), ScriptedBrain(["rescued\n", "next\n"])
    slow = []
    m = Mind(factory(a, b), second_ask=0.05, on_slow=lambda: slow.append(1))
    await m.start()
    assert await collect(m) == "rescued\n"
    assert slow and m.switches == 1
    assert [t for t, _ in b.asked] == ["full"]
    assert await collect(m) == "next\n"             # the rescuer is now the session in use
    assert [t for t, _ in b.asked] == ["full", "short"]
    await asyncio.sleep(0.01)
    assert a.closed
    await m.close()


async def test_who_may_stay_silent_for_long_leaves_nobody_without_a_word():
    """A model that thinks, or a free key that cannot afford a second question: the spare waits, but the person hears that it takes longer."""
    a, slow = ScriptedBrain(["mine\n", "quick\n"], first_delay=0.15), []
    a.second_ask, a.slow_after = 5.0, 0.05
    m = Mind(factory(a), second_ask=0.02, on_slow=lambda: slow.append(1))
    await m.start()
    assert await collect(m) == "mine\n" and slow == [1] and m.switches == 0
    a.first_delay = 0.0
    a.answers, a.per_line, a.slow_after = ["quick\nand long\n"], 0.6, 1.0         # the first line after 0.6 s, the end after 1.2
    assert await collect(m) == "quick\nand long\n"
    assert slow == [1], "it has begun in time"
    await m.close()


async def test_slow_first_answer_still_wins_when_it_comes_before_the_spare():
    a, b = ScriptedBrain(["mine\n"], first_delay=0.08), ScriptedBrain(["late\n"], first_delay=5)
    m = Mind(factory(a, b), second_ask=0.04)
    await m.start()
    assert await collect(m) == "mine\n"
    assert m.switches == 0
    await m.close()


async def test_an_answer_that_stops_half_way_ends_instead_of_hanging(monkeypatch):
    a, b = HalfWay([]), ScriptedBrain(["again\n"])
    m = Mind(factory(a, b), second_ask=0.05)
    await m.start()
    real = asyncio.wait_for
    monkeypatch.setattr("khubin.core.mind.asyncio.wait_for", lambda aw, t: real(aw, min(t, 0.05)))
    assert await collect(m) == "click 1 2\n"
    assert await collect(m) == "again\n"
    assert b.asked[0][0] == "full"                  # the new session has to be told everything
    await m.close()


async def test_dead_session_is_replaced():
    a, b = ScriptedBrain([BrainError("network", "broke")]), ScriptedBrain(["fine\n"])
    m = Mind(factory(a, b), second_ask=0.05)
    await m.start()
    assert await collect(m) == "fine\n"
    await m.close()


@pytest.mark.parametrize("problem", [BrainError("no_key"), BrainError("bad_key"), BrainError("limit"), BrainError("refused"), BrainError("signed_out", final=True)], ids=str)
async def test_problems_that_a_second_try_cannot_fix_are_reported_at_once(problem):
    a, b = ScriptedBrain([problem]), ScriptedBrain(["never\n"])
    m = Mind(factory(a, b), second_ask=0.05)
    await m.start()
    with pytest.raises(BrainError) as e:
        await collect(m)
    assert e.value is problem
    assert not b.asked
    await m.close()


async def test_gives_up_when_nobody_answers():
    m = Mind(factory(Hanging([]), Hanging([]), Hanging([])), second_ask=0.03, give_up=0.2)
    await m.start()
    with pytest.raises(BrainError) as e:
        await asyncio.wait_for(collect(m), 5)
    assert e.value.code == "overloaded"
    await m.close()


async def test_the_answer_ends_when_nobody_listens_any_more():
    a = ScriptedBrain(["a\n" * 100], per_line=0.02)
    m = Mind(factory(a))
    await m.start()
    got = []

    async def go():
        async for p in m.ask(lambda: "s", lambda: "f"):
            got.append(p)

    t = asyncio.create_task(go())
    async with asyncio.timeout(5):
        while len(got) < 3:
            await asyncio.sleep(0.01)
    t.cancel()
    await asyncio.sleep(0.05)
    n = len(got)
    await asyncio.sleep(0.1)
    assert t.cancelled() and len(got) == n < 100
    await m.close()


async def test_a_worn_out_session_is_exchanged():
    a, b = ScriptedBrain(["x\n"] * 3), ScriptedBrain(["y\n"])
    m = Mind(factory(a, b))
    await m.start()
    await collect(m)
    a.usage.pictures = 999
    assert await collect(m) == "y\n"
    assert b.asked[0][0] == "full"
    await m.close()


async def test_after_a_long_rest_a_new_session_is_ready_before_the_question():
    """The bar opens after lunch. That was the time to replace the old sessions, but it happened only with the question, which
    then waited until a new one had started."""
    a, b = ScriptedBrain(["morning\n"]), ScriptedBrain([])
    make = factory(a, b)
    m = Mind(make)
    await m.start()
    assert await collect(m) == "morning\n"
    a.last_used = b.last_used = time.monotonic() - STALE - 1
    await m.start()                                 # as whenever the bar opens
    await asyncio.sleep(0.01)
    ready = len(make.made)
    assert await collect(m) == "done\n" and len(make.made) == ready == 4 and a.closed and b.closed
    await m.close()
