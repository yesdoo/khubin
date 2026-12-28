"""The question with which a new connection is tried: twelve small buttons on a picture that is drawn here."""
import io

import pytest
from PIL import Image

from khubin.core.brain import BrainError
from khubin.core.ways import look_test
from khubin.core.ways.look_test import SIZE, check, draw

W, H = SIZE


def model(how, wrong=0, before="", after="done\n"):
    async def ask(text, pictures):
        _, spots = draw(3)
        assert pictures == [draw(3)[0]]
        yield before
        for i, (name, (x, y)) in enumerate(spots.items()):
            x, y = (x, y) if i >= wrong else (x + 200, y)
            yield how(x, y, name) + "\n"
        yield after
    return ask


PX = lambda x, y, n: f'click {x} {y} "{n}"'
GRID = lambda x, y, n: f'click {x * 1000 / W:.0f} {y * 1000 / H:.0f} "{n}"'


@pytest.mark.parametrize("ask,good,other_way", [
    (model(PX), True, False), (model(PX, wrong=2), True, False), (model(PX, wrong=3), False, False), (model(GRID), False, True),
    (model(lambda x, y, n: f"click {x} {y}"), True, False),                                        # in the order in which they were asked for
    (model(lambda x, y, n: f'click {x / W:.3f} {y / H:.3f} "{n}"'), False, False),                 # from 0 to 1: our lines cannot carry that
    (model(lambda x, y, n: f'click {y} {x} "{n}"'), False, False), (model(PX, before="<think>\nclick 5 5\n</think>\n"), False, False),
    (model(lambda x, y, n: f"I would press {n}."), False, False), (model(PX, before="Sure! Here you are:\n"), True, False)])
async def test_who_can_work_for_us(ask, good, other_way):
    v = await check(ask, 3)
    assert (v.good, v.other_way) == (good, other_way) and (v.says == ("", "")) is good and (good or all(v.says))


async def test_a_model_that_was_told_of_the_grid_and_writes_pixels():
    """Then what it writes reaches us once more as large as it should be."""
    v = await check(model(lambda x, y, n: f'click {x * W / 1000:.0f} {y * H / 1000:.0f} "{n}"'), 3)
    assert not v.good and v.other_way


async def test_errors_of_the_service_stay_what_they_are_and_nobody_waits_for_ever():
    async def broke(text, pictures):
        yield 'click 5 5 "a"\n'
        raise BrainError("limit")

    async def slow(text, pictures):
        import asyncio
        await asyncio.sleep(5)
        yield "done\n"
    with pytest.raises(BrainError):
        await check(broke, 3)
    v = await check(slow, 3, patience=0.05)
    assert not v.good and "slow" in v.says[1]


def test_the_picture():
    for seed in range(30):
        jpeg, spots = draw(seed)
        boxes = [(x - 56, y - 13, x + 56, y + 13) for x, y in spots.values()]
        assert len(spots) == 12 and all(40 < a and 40 < b and c < W - 40 and d < H - 40 for a, b, c, d in boxes)
        assert not [1 for i, a in enumerate(boxes) for b in boxes[i + 1:] if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]], "they do not overlap"
    assert Image.open(io.BytesIO(jpeg)).size == SIZE == look_test.SIZE and draw(1)[1] != draw(2)[1]
