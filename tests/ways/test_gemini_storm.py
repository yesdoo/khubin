"""Random weather: answers of every kind, stops at any moment, new questions on top of running ones; alone and inside Mind.
STORM=40 python -m pytest tests/test_storm.py takes two minutes and asks 1,400 questions."""
import asyncio
import os
import random

import pytest

from khubin.core.ways import gemini as gb
from tests.pace import SLOW
from tests.ways.fake_gemini import BAD_NEW_KEY, BUSY, KEY, NO_ROOM, Answer, Fake, error, quota
from khubin.core.ways.gemini import GeminiError, GeminiBrain, Profile
from khubin.core.actions import BadLine, LineReader, parse_line
from khubin.core.mind import Mind
from khubin.core.prompt import system_prompt

JPEG = b"\xff\xd8\xff\xe0" + bytes(300)
SIZE = (1456, 819)
GOOD = ['click 500 500 "ส่ง"', 'type "สวัสดี 😀 \\"ok\\""', "key enter", "look", 'drag 1 2 3 4 "x"', 'done "เรียบร้อยครับ"', "wait 200", 'click x=10 y=20 "B"']


def weather(r: random.Random) -> Answer:
    text = "".join(r.choice(GOOD) + "\n" for _ in range(r.randint(1, 6)))
    n = r.choice([1, 3, 9, 40])
    chunks = [text[i:i + n] for i in range(0, len(text), n)]
    kind = r.random()
    if kind < .45: return Answer(chunks, pause=r.choice([0, 0, .002, .01]), first=r.choice([0, 0, .02, .05]), cut=r.choice([0, 0, 1, 7, 100]), end=r.choice([b"\n\n", b"\r\n\r\n"]))
    if kind < .53: return Answer(chunks[:r.randint(0, len(chunks))], finish=None, pause=.001)
    if kind < .60: return Answer(chunks[:r.randint(0, len(chunks))], bare=error(503, "UNAVAILABLE", "x", in_list=r.random() < .5).body)
    if kind < .67: return Answer(chunks[:r.randint(0, len(chunks))], finish=r.choice(["MALFORMED_FUNCTION_CALL", "SAFETY", "SPII", "MAX_TOKENS", "OTHER", "RECITATION"]))
    if kind < .72: return Answer([{"promptFeedback": {"blockReason": r.choice(["OTHER", "SAFETY"])}}], finish="STOP")
    if kind < .76: return Answer([], finish="STOP")
    return r.choice([BUSY, NO_ROOM, error(500, "INTERNAL", "x"), quota(False, 5, "0.05s"), quota(False, 5, "40s"), BAD_NEW_KEY, error(400, "INVALID_ARGUMENT", "x"), Answer(status=502, body="<html>bad</html>")])


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    gb._today.clear()
    monkeypatch.setattr(gb, "SLOW", {"minimal": .03})


async def question(asker, r, seen, stopped=(), cut_short=lambda: False):
    """Read an answer as the program does; now and then go away or stop in the middle."""
    reader, lines = LineReader(), []
    try:
        async for p in asker():
            assert p
            lines += reader.feed(p)
        rest = list(reader.finish())
        if rest and not stopped and not cut_short():                        # whoever has stopped it does not look at the rest
            seen["unfinished"] += rest
    except GeminiError as e:
        assert e.code in ("bad_key", "no_key", "limit", "overloaded", "network", "refused", "too_long", "unknown") and KEY not in str(e)
        seen[e.code] = seen.get(e.code, 0) + 1
    for x in lines:
        try:
            a = parse_line(x)
        except BadLine as b:
            raise AssertionError(f"{x!r}: {b}")
        assert a, x
    seen["lines"] += len(lines)


@pytest.mark.parametrize("seed", range(int(os.environ.get("STORM", 6))))
async def test_alone(seed):
    r, seen = random.Random(seed), {"lines": 0, "unfinished": []}
    async with Fake() as g:
        g.answers = _Endless(r)
        b = GeminiBrain(system_prompt(SIZE), KEY, SIZE, Profile("gemini-helium", "minimal", "gemini-3.5-flash-lite"), base=g.base)
        await b.start()
        for i in range(25):
            if not b.healthy:
                await b.close()
                b = GeminiBrain(system_prompt(SIZE), KEY, SIZE, base=g.base)
                await b.start()
            how = r.random()
            t = asyncio.create_task(question(lambda: b.ask(f"q{i}", [JPEG] * r.randint(0, 2)), r, seen, how < .45))
            if how < .2:
                await asyncio.sleep(r.uniform(0, .06)); await b.interrupt()
            elif how < .35:
                await asyncio.sleep(r.uniform(0, .06)); t.cancel()
            elif how < .45:
                await asyncio.sleep(r.uniform(0, .03)); continue      # the next question comes on top
            await asyncio.wait_for(asyncio.gather(t, return_exceptions=False) if how >= .35 else _quiet(t), 5 * SLOW)
            assert b._turn is None or how < .35 or how < .45
        await asyncio.sleep(.1)
        assert not [c for c in b._chores if not c.done()] and not b._old
        await b.close()
        await asyncio.sleep(0)
        left = [t for t in asyncio.all_tasks() if t.get_name().startswith("gemini")]
        assert not left and not g.wrong, (left, g.wrong)
    assert not seen["unfinished"], seen


@pytest.mark.parametrize("seed", range(int(os.environ.get("STORM", 6)) // 2))
async def test_inside_mind(seed):
    r, seen = random.Random(1000 + seed), {"lines": 0, "unfinished": []}
    async with Fake() as g:
        g.answers = _Endless(r)
        free = r.choice([True, False, None])
        m = Mind(lambda: GeminiBrain(system_prompt(SIZE), KEY, SIZE, base=g.base, free=free), second_ask=r.choice([.03, .2]))
        await m.start()
        for i in range(20):
            t = asyncio.create_task(question(lambda: m.ask(lambda: f"s{i}", lambda: f"f{i}", [JPEG]), r, seen, cut_short=lambda: m.cut_short))
            if r.random() < .3:
                await asyncio.sleep(r.uniform(0, .08)); t.cancel()
                await _quiet(t)
            else:
                await asyncio.wait_for(t, 10 * SLOW)
        await m.close()
        assert not g.wrong, g.wrong
    assert not seen["unfinished"], seen


async def _quiet(t):
    try:
        await t
    except asyncio.CancelledError:
        pass


class _Endless(list):
    """The stand-in takes answers from here for ever."""
    def __init__(self, r): super().__init__([1]); self.r = r
    def pop(self, *_): return weather(self.r)
    def __bool__(self): return True
