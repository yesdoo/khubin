"""With the parts of the program that it has to work with: Mind (two sessions that act as one), the instructions, the reader of the lines."""
import asyncio
import time

import pytest

from khubin.core.ways import gemini as gb
from tests.ways.fake_gemini import BUSY, KEY, Answer, Fake, quota
from khubin.core.ways.gemini import GeminiBrain, Profile
from khubin.core.actions import LineReader, parse_line
from khubin.core.mind import Mind
from khubin.core.prompt import Said, Screen, Step, full_text, system_prompt, turn_text

JPEG = b"\xff\xd8\xff\xe0" + bytes(300)
SIZE = (1456, 819)


@pytest.fixture(autouse=True)
def new_day():
    gb._today.clear()


@pytest.fixture
async def g():
    async with Fake() as fake:
        yield fake
        assert not fake.wrong


def mind(g, made=None, profile="standard", free=None, **kw):
    def make():
        b = GeminiBrain(system_prompt(SIZE), KEY, SIZE, profile, base=g.base, free=free)
        if made is not None:
            made.append(b)
        return b
    return Mind(make, **kw)


async def turn(m, said, results=(), pictures=(JPEG,)):
    s = Screen(SIZE, {"title": "Mail", "app": "Chrome"}, [], (728, 410), [{"role": "button", "name": "ส่ง", "x": 1000, "y": 690, "w": 24, "h": 24}])
    said = [Said(said)] if said else []
    r, out = LineReader(), []
    async for piece in m.ask(lambda: turn_text(said, s, list(results), []), lambda: full_text(said, [], [], s, list(results), []), list(pictures)):
        out += r.feed(piece)
    if not m.cut_short:
        out += r.finish()
    return [parse_line(x) for x in out if x.strip()]


async def test_two_turns_as_the_program_does_them(g):
    m = mind(g)
    await m.start()
    g.next('click 500 500 "ตอบกลับ"\nlook\n', '!click 695 857 "ส่ง" "ส่งเมลถึงอนันต์"\ndone "ส่งแล้วครับ"')
    a = await turn(m, "ส่งเมลให้ที")
    assert [(x.verb, x.x, x.y) for x in a] == [("click", 728, 410), ("look", None, None)]
    b = await turn(m, "", [Step(x.raw, True) for x in a])
    assert (b[0].x, b[0].y, b[0].label, b[0].note, b[0].serious) == (1012, 702, "ส่ง", "ส่งเมลถึงอนันต์", True) and b[1].text == "ส่งแล้วครับ"
    first, second = (q["body"]["contents"] for q in g.asked)
    assert 'button "ส่ง" 695 857' in first[0]["parts"][-1]["text"] and "REQUEST (typed): ส่งเมลให้ที" in first[0]["parts"][-1]["text"]
    assert len(second) == 3 and "all 2 lines were carried out" in second[2]["parts"][-1]["text"] and "Go on with the request." in second[2]["parts"][-1]["text"]
    await m.close()


async def test_when_one_hangs_the_spare_answers(g):
    m = mind(g, second_ask=0.2)
    await m.start()
    g.next(Answer(["never\n"], first=30), "look\n")
    since = time.monotonic()
    assert [a.verb for a in await turn(m, "go")] == ["look"] and time.monotonic() - since < 2 and m.switches == 1
    await asyncio.sleep(0.05)
    assert g.hung_up == 1
    await m.close()


async def test_a_free_key_is_not_asked_twice(g):
    a = [getattr(GeminiBrain("s", KEY, SIZE, p, free=f), "second_ask", 4) for p, f in (("standard", True), ("standard", False), ("standard", None), ("careful", False))]
    assert a == [45, 4, 4, 20]
    m = mind(g, free=True)
    await m.start()
    g.next(Answer(["look\n"], first=0.5))
    await turn(m, "go")
    assert len(g.asked) == 1 and len(g.looked) >= 1     # the spare session is ready, and that has cost no request
    await m.close()


async def test_a_limit_reaches_the_person_at_once(g):
    m = mind(g, profile=Profile("gemini-3.5-flash-lite", "minimal"))
    await m.start()
    g.next(quota(True, 500, "3600s", model="gemini-3.5-flash-lite"))
    with pytest.raises(gb.GeminiError) as e:
        await asyncio.wait_for(turn(m, "go"), 2)
    assert e.value.code == "limit" and e.value.resets_at and len(g.asked) == 1
    await m.close()


async def test_overloaded_everywhere(g):
    m = mind(g)
    await m.start()
    g.next(*[BUSY] * 8)
    with pytest.raises(gb.GeminiError) as e:
        await asyncio.wait_for(turn(m, "go"), 5)
    assert e.value.code == "overloaded" and len(g.asked) == 4   # two sessions, two models each
    await m.close()


async def test_after_a_stop_in_mid_answer_the_next_turn_goes_on(g):
    m = mind(g)
    await m.start()
    g.next(Answer(['click 500 500 "A"\n'] * 100, pause=0.02), "done\n")
    t = asyncio.create_task(turn(m, "one"))
    await asyncio.sleep(0.2)
    t.cancel()                                          # that is how the program breaks off a turn
    await asyncio.sleep(0.05)
    assert [a.verb for a in await turn(m, "two")] == ["done"]
    c = g.asked[-1]["body"]["contents"]
    assert len(c) == 3 and c[1]["parts"][0]["text"].startswith('click 500 500 "A"') and g.hung_up == 1
    await m.close()
