"""The real session, turn, guard and mind, with ApiBrain and the stand-in for the API. Only the driver and the bar are faked."""
import asyncio
import time

import pytest

from khubin.core.ways.claude import ApiBrain, Line
from khubin.core.ways.purse import Purse
from khubin.core.mind import Mind
from khubin.core.prompt import system_prompt
from khubin.core.session import Session
from khubin.core.settings import Settings
from tests.pace import SLOW
from tests.ways.fake_claude import GOOD_KEY, Answer, FakeClaude, bad
from tests.fakes import FakeDriver, FakeUI
from tests.ways.test_claude import NO_MONEY, OVERLOADED, until


class Driver(FakeDriver):
    async def call(self, method, data=None, **k):
        r = await super().call(method, data, **k)
        if method == "look":
            await asyncio.sleep(0.03)                   # the real one needs more: until the screen is quiet, and for the picture
        if method in ("look", "zoom"):
            r.data = b"\xff\xd8\xff\xe0" + r.data
        return r


class World:
    def __init__(self, tmp_path, claude):
        self.driver, self.ui, self.events, self.purse = Driver(), FakeUI(), [], Purse(tmp_path / "spent.json")
        self.line = Line(GOOD_KEY, base=claude.url)
        settings = Settings(tmp_path / "settings.json")
        settings.set("language", "en")
        mind = Mind(lambda: ApiBrain(system_prompt((1456, 819)), line=self.line, purse=self.purse))
        self.s = Session(self.driver, self.ui, FakeUI(), mind, settings, emit=lambda e, **p: self.events.append((e, p)))

    async def ask(self, text):
        n = len(self.ends)
        self.s.submit(text)
        await until(lambda: len(self.ends) > n, 5)
        return self.ends[-1]

    @property
    def ends(self):
        return [p for e, p in self.events if e == "task"]


@pytest.fixture
async def world(tmp_path):
    async with FakeClaude() as claude:
        w = World(tmp_path, claude)
        w.claude = claude
        yield w
        w.s.stop()
        await w.s.mind.close()
        await w.line.close()


async def test_two_requests(world):
    c = world.claude
    c.script = [Answer('click 640 312 "Inbox"\nlook\n', pieces=3), Answer('done "Your inbox is open."\n'), Answer('done "Closed."\n')]
    assert (await world.ask("who has written to me today?"))["text"] == "Your inbox is open."
    assert (await world.ask("now leave it as it is"))["result"] == "done"
    assert world.driver.did == ["click 640 312"]
    a, b, d = c.asked
    assert [len(q.body["messages"]) for q in c.asked] == [1, 3, 5]                  # the second came soon: the same conversation
    assert "REQUEST (typed): who has written to me today?" in a.last_text and "RESULT: all 2 lines" in b.last_text and "REQUEST" not in b.last_text
    assert "REQUEST (typed): now leave it" in d.last_text
    assert b.read == a.read + a.written and d.read == b.read + b.written
    assert 0.03 < world.purse.today < 0.06                                          # dollars, with the instructions written down for an hour
    assert {q.port for q in c.asked} <= c.opened and len(c.opened) <= 2              # no question had to open a connection of its own


async def test_stop_hangs_up(world):
    c = world.claude
    c.script = [Answer('click 1 1 "a"\n' + "wait 20\n" * 300, pieces=20, pause=0.005)]
    world.s.submit("do something long")
    await until(lambda: world.driver.did)
    began = time.monotonic()
    world.s.stop()
    await until(lambda: c.asked[0].hung_up_at)
    assert c.asked[0].hung_up_at - began < 0.05 * SLOW
    assert (await world.ask("something else"))["result"] == "done" and len(c.asked[1].body["messages"]) == 3


async def test_something_new_while_it_works(world):
    c = world.claude
    c.script = [Answer('click 1 1 "a"\n' + "wait 20\n" * 300, pieces=20, pause=0.005), Answer('done "Blue it is."\n')]
    world.s.submit("paint it red")
    await until(lambda: world.driver.did)
    assert (await world.ask("no, blue"))["text"] == "Blue it is."
    sent = c.asked[1].body["messages"]
    assert [m["role"] for m in sent] == ["user", "assistant", "user"] and sent[1]["content"][0]["text"].startswith('click 1 1 "a"')
    assert "REQUEST (typed): no, blue" in c.asked[1].last_text and c.asked[1].read > 0


async def test_an_answer_that_breaks_off_goes_on_with_the_next_picture(world):
    """Half a line must not be carried out: this one would click at 910 6."""
    c = world.claude
    c.script = [Answer('click 1 1 "a"\nclick 910 640 "Save"\n', pieces=1, error=OVERLOADED, after=25), Answer('done "ok"\n')]
    assert (await world.ask("keep what I have written in this form"))["text"] == "ok"
    assert world.driver.did == ["click 1 1"] and len(c.asked) == 2


async def test_no_credit_is_said_in_the_bar(world):
    world.claude.script = [bad(NO_MONEY)] * 2
    await world.ask("anything")
    assert world.ui.last("state")["state"] == "error" and len(world.claude.asked) == 1
    world.claude.script = [Answer('done "ok"\n')]
    world.s.resume()                                                                # "Try again", after they have bought some
    await until(lambda: world.ends[-1]["text"] == "ok")


async def test_a_line_that_is_slow_to_answer_does_not_end_the_request(world):
    world.s.mind.second_ask = 0.1
    world.claude.script = [Answer(hang=True), Answer('done "the spare did it"\n')]
    assert (await world.ask("anything"))["text"] == "the spare did it"
    await asyncio.sleep(0.05)
    assert world.claude.asked[0].hung_up_at
