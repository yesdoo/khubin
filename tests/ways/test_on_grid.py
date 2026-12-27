"""A service whose model counts from 0 to 1000 across and down."""
import asyncio

import pytest

from khubin.core.ways.other import WAY
from tests.ways.fake_openai import Answer, StandIn
from khubin.core.mind import Mind
from khubin.core.prompt import system_prompt

SIZE = (1456, 819)


def model(s: StandIn):
    """That it counts so is known by its name."""
    return WAY.brain({"address": s.address, "model": "qwen3-vl"})(system_prompt(SIZE))


@pytest.mark.parametrize("size", [1, 3, 200])
async def test_the_program_stays_in_pixels_and_the_model_in_its_own_numbers(size):
    async with StandIn(["done\n", Answer('click 750 250 "Save 750 250"\ndrag 0 0 1000 1000\nlook', size=size), "done\n"], key="") as s:
        m = Mind(lambda: model(s))
        await m.start()
        await asyncio.wait(m._main._chores)             # the model has been loaded
        text = "SCREEN: a. Mouse at 728 410."
        got = "".join([p async for p in m.ask(lambda: text, lambda: text, [b"\xff\xd8"])])
        assert got == 'click 1092 205 "Save 750 250"\ndrag 0 0 1455 818\nlook'
        assert "".join([p async for p in m.ask(lambda: "RESULT: click 1092 205", lambda: "", [])]) == "done\n"
        said = s.asked[2].body["messages"]
        assert "0 to 1000" in said[0]["content"] and "1456" not in said[0]["content"]
        assert "Mouse at 500 501." in str(said[1]["content"])
        assert said[2]["content"].startswith("click 750 250 "), "what it has written itself it sees again as it was"
        await m.close()


async def test_half_a_line_of_a_stopped_answer_is_not_handed_on():
    async with StandIn(["done\n", Answer("look\nclick 75", end="hang")], key="") as s:
        b = model(s)
        await b.start()
        await asyncio.wait(b._chores)
        got = []
        async for p in b.ask("go", [b"\xff\xd8"]):
            got.append(p)
            if "".join(got).endswith("look\n"):
                asyncio.get_running_loop().call_later(0.1, lambda: asyncio.ensure_future(b.interrupt()))
        assert "".join(got) == "look\n"
        await b.close()
        assert not b.healthy
