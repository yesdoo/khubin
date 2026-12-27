"""local_brain.py against servers that play llama.cpp, Ollama and LM Studio, and below the program's own Mind."""
from __future__ import annotations

import asyncio
import base64
import json
import time

import pytest
from aiohttp import web

from khubin.core import actions, prompt
from khubin.core.brain import BrainError
from khubin.core.mind import Mind
from khubin.core.ways import local_brain as brain_local
from khubin.core.ways.grid import Grid
from khubin.core.ways.local_brain import AS_TEXT, HAND, LocalBrain, Place, hear, instructions
from tests.pace import SLOW
from tests.ways.fake_local import Stand, js, lmstudio, ollama

JPEG = b"\xff\xd8picture\xff\xd9"
WANT = 'click 728 410 "บันทึก"\nlook\n'


@pytest.fixture(autouse=True)
def nothing_loaded():
    brain_local._read_at.clear()


def run(coro):
    return asyncio.run(coro)


async def said(brain, text="REQUEST (typed): save", pictures=(JPEG,)) -> str:
    return "".join([p async for p in brain.ask(text, pictures)])


class Talk:
    """Answers questions in the way of one of the three."""

    def __init__(self, kind: str, answers=None, *, gap=0.0, status=200, error=None, cut=0):
        self.kind, self.answers, self.gap, self.status, self.error, self.cut = kind, list(answers or []), gap, status, error, cut
        self.asked: list[dict] = []
        self.left = asyncio.Event()             # somebody has closed the line in the middle
        self.written = 0

    async def __call__(self, request):
        body = await request.json()
        self.asked.append(body)
        warm = not any(m["role"] == "user" and "REQUEST (typed): Reply" not in json.dumps(m, ensure_ascii=False) for m in body["messages"][-1:])
        if self.status != 200 and not warm:
            return web.Response(status=self.status, text=self.error or "")
        pieces = ["look"] if warm else self.answers.pop(0) if self.answers else called(self.kind, CLICK)
        r = web.StreamResponse(headers={"Content-Type": "application/x-ndjson" if self.kind == "ollama" else "text/event-stream"})
        await r.prepare(request)

        async def send(d):
            data = (json.dumps(d, ensure_ascii=False) + "\n").encode() if self.kind == "ollama" else f"data: {json.dumps(d, ensure_ascii=False)}\n\n".encode()
            if self.cut:
                for i in range(0, len(data), self.cut):
                    await r.write(data[i:i + self.cut])
                    await asyncio.sleep(0)
            else:
                await r.write(data)
        try:
            for p in pieces:
                if self.gap:
                    await asyncio.sleep(self.gap)
                if isinstance(p, dict):
                    await send(p)
                    continue
                await send({"message": {"role": "assistant", "content": p}, "done": False} if self.kind == "ollama" else {"choices": [{"index": 0, "delta": {"content": p}}]})
                self.written += 1
            await send({"message": {"role": "assistant", "content": ""}, "done": True, "prompt_eval_count": 1800, "eval_count": 40} if self.kind == "ollama"
                       else {"choices": [], "usage": {"prompt_tokens": 1800, "completion_tokens": 40}})
            if self.kind != "ollama":
                await r.write(b"data: [DONE]\n\n")
        except (ConnectionError, asyncio.CancelledError):
            self.left.set()
            raise
        return r


def server(talk: Talk):
    if talk.kind == "ollama":
        return ollama(chat=talk)
    if talk.kind == "lmstudio":
        return lmstudio(chat=talk)
    return lambda self: [("POST", "/v1/chat/completions", talk), ("GET", "/health", js({"status": "ok"}))]


KINDS = ("llamacpp", "ollama", "lmstudio", "other")


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("cut", [0, 7])
def test_question_and_answer(kind, cut):
    async def go():
        t = Talk(kind, cut=cut)
        async with Stand(server(t), token="k" if kind == "lmstudio" else "") as s:
            b = LocalBrain(Place(kind, s.base, "m", "k" if kind == "lmstudio" else ""))
            assert not b.healthy
            await b.start()
            assert b.healthy and await said(b) == WANT
            assert b.usage.tokens == 1840 and b.usage.pictures == 1 and b.seconds["first"] <= b.seconds["line"] <= b.seconds["all"]
            q = t.asked[-1]
            assert q["messages"][0]["content"].startswith(b.system) and q["model"] == "m" and q["stream"] is True
            last = q["messages"][-1]
            if kind == "ollama":
                assert base64.b64decode(last["images"][0]) == JPEG and q["options"] == {"num_ctx": 8192, "num_predict": 500, "temperature": 0} and q["think"] is False
            else:
                assert last["content"][0]["type"] == "image_url" and last["content"][1]["type"] == "text"         # the picture first
                assert base64.b64decode(last["content"][0]["image_url"]["url"].split(",")[1]) == JPEG and q["temperature"] == 0
            assert kind != "llamacpp" or q["chat_template_kwargs"] == {"enable_thinking": False}
            assert kind != "lmstudio" or q["reasoning_effort"] == "none"
            await b.close()
            assert not b.healthy
    run(go())


@pytest.mark.parametrize("kind", KINDS)
def test_stop_closes_the_line_at_once(kind):
    async def go():
        t = Talk(kind, [["well "] * 500], gap=0.01)
        async with Stand(server(t)) as s:
            b = LocalBrain(Place(kind, s.base, "m"))
            await b.start()
            task = asyncio.create_task(said(b))
            await asyncio.sleep(0.1)
            t0 = time.monotonic()
            await b.interrupt()
            assert await task == "" and time.monotonic() - t0 < 0.1 * SLOW
            await asyncio.wait_for(t.left.wait(), 1)
            assert t.written < 30                       # it did not go on writing for nobody
            assert b.healthy and await said(b) == WANT
            await b.close()
    run(go())


def test_whoever_asks_goes_away_or_asks_anew():
    async def go():
        t = Talk("llamacpp", [[*called("llamacpp", CLICK), *["well "] * 300], ["well "] * 300], gap=0.01)
        async with Stand(server(t)) as s:
            b = LocalBrain(Place("llamacpp", s.base, "m"))
            await b.start()
            gen = b.ask("REQUEST (typed): x")
            assert await anext(gen) == WANT
            await gen.aclose()
            await asyncio.wait_for(t.left.wait(), 1)
            one = asyncio.create_task(said(b, "REQUEST (typed): x"))
            await asyncio.sleep(0.05)
            assert await said(b) == WANT                # the new question wins, the old one ends without an error
            assert await one == ""
            await b.close()
    run(go())


@pytest.mark.parametrize("status, text, code", [(401, "Invalid API Key", "bad_key"), (404, '{"error":"model \'x\' not found"}', "unknown"), (503, "Loading model", "overloaded"),
                                                (400, "the request exceeds the available context size", "too_long"), (500, "failed to allocate buffer", "overloaded"), (500, "odd", "unknown")])
def test_errors(status, text, code):
    async def go():
        t = Talk("llamacpp", status=status, error=text)
        async with Stand(server(t)) as s:
            b = LocalBrain(Place("llamacpp", s.base, "m"))
            await b.start()
            with pytest.raises(BrainError) as e:
                await said(b)
            assert e.value.code == code and b.healthy
            await b.close()
    run(go())


def test_an_error_in_the_middle_and_a_server_that_is_gone(monkeypatch):
    async def go():
        t = Talk("ollama", [["well ", {"error": "llama runner process no longer running: out of memory"}]])
        async with Stand(server(t)) as s:
            b = LocalBrain(Place("ollama", s.base, "m"))
            await b.start()
            with pytest.raises(BrainError) as e:
                await said(b)
            assert e.value.code == "overloaded"
        for _ in range(2):                          # the line of the last answer may still seem to be open: then it breaks, and only the next one finds nobody there
            with pytest.raises(BrainError) as e:
                await said(b)
            assert e.value.code == "network"
            if not b.healthy:
                break
        assert not b.healthy
        await b.close()
        b = LocalBrain(Place("llamacpp", "http://127.0.0.1:1", "m"))
        with pytest.raises(BrainError) as e:
            await b.start()
        assert e.value.code == "network"
        monkeypatch.setattr(brain_local, "SILENCE", 0.1)
        slow = Talk("llamacpp", [["a", "b", "c"]])
        async with Stand(server(slow)) as s:
            b = LocalBrain(Place("llamacpp", s.base, "m"))
            await b.start()
            slow.gap = 0.3
            with pytest.raises(BrainError) as e:
                await said(b)
            assert e.value.code == "overloaded"
            await b.close()
    run(go())


def test_thoughts_are_left_out():
    h = brain_local._Hidden
    for text in ("<think>\nThe button is at 5 5.\n</think>\n\nclick 1 2\nlook", "click 1 2\nlook", "<think></think>click 1 2\nlook"):
        for n in (1, 2, 3, 5, 100):
            x = h()
            assert "".join(x.feed(text[i:i + n]) for i in range(0, len(text), n)).lstrip("\n") == "click 1 2\nlook"
    x = h()
    assert "".join(map(x.feed, ["a < b", " and <thin", "g"])) == "a < b and <thing"


def test_instructions():
    c = instructions("Mac", "พิมพ์ภาษาไทยเสมอ")
    assert c.startswith("You operate the Mac computer") and c.rstrip().endswith("พิมพ์ภาษาไทยเสมอ") and "{" not in c and len(c) < 1500


def test_below_the_programs_own_mind():
    """Mind asks a spare session when the first is silent for some seconds. At home that would only make both slower. And the model is loaded once."""
    async def go():
        t = Talk("llamacpp", gap=0.02)
        async with Stand(server(t)) as s:
            m = Mind(lambda: LocalBrain(Place("llamacpp", s.base, "m")), second_ask=0.05, give_up=0.2)
            await m.start()
            for _ in range(3):
                assert "".join([p async for p in m.ask(lambda: "REQUEST (typed): save", lambda: "REQUEST (typed): save", [JPEG])]) == WANT
            await m.wake()
            assert m.switches == 0 and len(t.asked) == 4
            await m.close()
    run(go())


# ------------------------------------------------------------------ calls


SAVE = 'Action: Click the "บันทึก" button.'


def called(kind: str, args: dict, words: str = SAVE, index: int = 0) -> list:
    """An answer with a call, as each of the programs sends it."""
    if kind == "ollama":
        return [words[:9], words[9:], {"message": {"role": "assistant", "content": "", "tool_calls": [{"function": {"index": index, "name": "computer_use", "arguments": args}}]}, "done": False}]
    if kind == "other":
        text = f"{words}\n<tool_call>\n{json.dumps({'name': 'computer_use', 'arguments': args}, ensure_ascii=False)}\n</tool_call>"
        return [text[i:i + 5] for i in range(0, len(text), 5)]
    raw = json.dumps(args, ensure_ascii=False)
    call = [{"choices": [{"index": 0, "delta": {"tool_calls": [{"index": index, "id": "x", "type": "function", "function": {"name": "computer_use", "arguments": ""}}]}}]}]
    call += [{"choices": [{"index": 0, "delta": {"tool_calls": [{"index": index, "function": {"arguments": raw[i:i + 4]}}]}}]} for i in range(0, len(raw), 4)]
    return [words[:9], words[9:], *call]


CLICK = {"action": "left_click", "coordinate": [500, 500]}
SCREEN = 'SCREEN: "Mail" (Chrome) is in front. Mouse at 700 420.'


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("cut", [0, 5])
def test_a_call_becomes_a_line(kind, cut):
    async def go():
        t = Talk(kind, [called(kind, CLICK), called(kind, {"action": "type", "text": 'a "b"\nค'}, "Action: Type it."), called(kind, {"action": "terminate", "status": "success"}, "Action: The end.")], cut=cut)
        async with Stand(server(t)) as s:
            b = LocalBrain(Place(kind, s.base, "m"), system="Mac")
            await b.start()
            assert await said(b, "REQUEST (typed): บันทึก\n" + SCREEN) == 'click 728 410 "บันทึก"\nlook\n'
            assert b.seconds["first"] <= b.seconds["line"] <= b.seconds["all"]
            q = t.asked[-1]
            system, user = q["messages"][0]["content"], q["messages"][-1]
            words = user["content"] if kind == "ollama" else user["content"][1]["text"]
            assert len(q["messages"]) == 2 and ("tools" in q) == (kind != "other") == ("<tools>" not in system)
            assert "Instruction: บันทึก\n" in words and words.endswith("Previous actions:\nNone") and 'Windows: "Mail" (Chrome) is in front.' in words
            assert await said(b, "RESULT: all 2 lines were carried out.\n" + SCREEN + "\nGo on with the request.") == 'type "a \\"b\\"\\nค"\nlook\n'
            words = json.dumps(t.asked[-1]["messages"][-1], ensure_ascii=False)
            assert "Instruction: บันทึก" in words and "Step 1: Click the" in words and "Step 2" not in words
            assert await said(b, "RESULT: 0 of 2 lines were carried out. Not done: type \"a\" — this is a password field: only the person types there.\n" + SCREEN) == 'done "เสร็จแล้วครับ"\n'
            assert "Step 2: Type it. (this was not carried out: this is a password field: only the person types there)" in json.dumps(t.asked[-1]["messages"][-1], ensure_ascii=False)
            t.answers = [called(kind, CLICK, "Action: x")]
            await said(b, "REQUEST (typed): now this\n" + SCREEN)          # the one before is over: a new list
            words = json.dumps(t.asked[-1]["messages"][-1], ensure_ascii=False)
            assert "Instruction: now this" in words and "บันทึก" not in words and "Step 1" not in words
            await b.close()
    run(go())


def test_what_belongs_to_the_same_request():
    async def go():
        t = Talk("llamacpp")
        async with Stand(server(t)) as s:
            b = LocalBrain(Place("llamacpp", s.base, "m"))
            await b.start()

            async def asked(text, *answer) -> str:
                t.answers = [called("llamacpp", *(answer or (CLICK,)))]
                await said(b, text)
                return t.asked[-1]["messages"][-1]["content"][1]["text"]
            assert "Instruction: one\n" in await asked("REQUEST (typed): one")
            words = await asked("RESULT: all 2 lines were carried out.\nREQUEST (typed): and two")                      # said while it is at work
            assert "Instruction: one\nand two\n" in words and "Step 1:" in words
            words = await asked("REQUEST (typed): three", {"action": "interact", "text": "which?"}, "Action: ask")      # they have stopped the one before
            assert "Instruction: three\n" in words and "Step 1:" not in words
            words = await asked("RESULT: the line was carried out.\nREQUEST (typed): (answer to your question) the red one")
            assert "Instruction: three\nThe person answers: the red one\n" in words and words.endswith("Step 1: Ask the person: which?")
            await b.close()
    run(go())


def do(args, words=SAVE, *, thai=True, mouse=(700, 420), before=()):
    c = brain_local._Calls(Grid((1456, 819)), thai, mouse, list(before))
    c.words = words
    return c.call(0, args) + c.end()


@pytest.mark.parametrize("args, words, want", [
    ({"action": "double_click", "coordinate": [100, 100]}, "Action: Double-click on the folder 'Photos'.", 'double 146 82 "Photos"\nlook\n'),
    ({"action": "right_click", "coordinate": "(100, 100)"}, "Action: Right-click the trash can icon.", 'right 146 82 "trash can icon"\nlook\n'),
    ({"action": "left_click", "coordinate": [80, 90, 120, 110]}, "คลิกที่ปุ่มหัวใจ", 'click 146 82 "ปุ่มหัวใจ"\nlook\n'),
    ({"action": "left_click", "coordinate": [1000, 1000]}, "", 'click 1455 818 ""\nlook\n'),
    ({"action": "left_click_drag", "start_coordinate": [100, 100], "coordinate": [500, 500]}, 'Drag the card "A"', 'drag 146 82 728 410 "A"\nlook\n'),
    ({"action": "left_click_drag", "coordinate": [500, 500]}, 'Drag it', 'drag 700 420 728 410 "it"\nlook\n'),
    ({"action": "scroll", "pixels": -500}, "Scroll down", 'scroll 700 420 down 5\nlook\n'),
    ({"action": "scroll", "pixels": 5000, "coordinate": [500, 500]}, "Scroll up", 'scroll 728 410 up 15\nlook\n'),
    ({"action": "scroll", "pixels": -4}, "Scroll down", 'scroll 700 420 down 5\nlook\n'),
    ({"action": "hscroll", "pixels": 300}, "", 'scroll 700 420 right 3\nlook\n'),
    ({"action": "key", "keys": ["Control", "a"]}, "", "key ctrl+a\nlook\n"),
    ({"action": "key", "text": "Return"}, "", "key enter\nlook\n"),
    ({"action": "key", "keys": ["cmd", "Space"]}, "", "key super+space\nlook\n"),
    ({"action": "key", "keys": [" "]}, "", "key space\nlook\n"),
    ({"action": "open_program", "text": "Files"}, "", 'open "Files"\nlook\n'),
    ({"action": "open_address", "text": "https://example.org"}, "", 'url "https://example.org"\nlook\n'),
    ({"action": "wait", "time": 2}, "", "wait 1000\nlook\n"),
    ({"action": "interact", "text": "เล่มไหนครับ"}, "", 'ask "เล่มไหนครับ"\n'),
    ({"action": "answer", "text": "38 บาท"}, "", 'done "38 บาท"\n'),
    ({"action": "terminate", "status": "failure"}, "", f'fail "{brain_local.OVER["failure"][0]}"\n'),
    ({"action": "left_click"}, "Click", "look\n"),                                 # it has forgotten the place
    ({"action": "type"}, "", "look\n"),
    ({"action": "key", "keys": ["a b"]}, "", "look\n"),
    ({"action": "fly", "coordinate": [1, 1]}, "", "look\n"),
    ({"action": "left_click", "coordinate": ["a"]}, "", "look\n"),
])
def test_every_action(args, words, want):
    assert do(args, words) == want
    lines_ = [x for x in want.split("\n") if x]
    for x in lines_:
        assert actions.parse_line(x)                                                # and the program understands every line of it


def test_calls_that_come_as_text_and_none_at_all():
    c = brain_local._Calls(Grid((1456, 819)), False, None, [])
    xml = 'Action: Click "Save".\n<tool_call>\n<function=computer_use>\n<parameter=action>\nleft_click\n</parameter>\n<parameter=coordinate>\n[500, 500]\n</parameter>\n</function>\n</tool_call>'
    assert "".join(c.text(xml[i:i + 3]) for i in range(0, len(xml), 3)) + c.end() == 'click 728 410 "Save"\nlook\n'
    c = brain_local._Calls(Grid((1456, 819)), False, None, [])
    c.text('Action: Click "Save".\n<tool_call>\n{"name": "computer_use", "arguments": {"action": "left_click", "coordinate": [500, 500]}}')
    assert c.end() == 'click 728 410 "Save"\nlook\n'                               # the closing mark was forgotten
    c = brain_local._Calls(Grid((1456, 819)), False, None, [])
    assert c.text("Action: The total is 38 baht.") == "" and c.end() == 'done "The total is 38 baht."\n' and c.ended
    c = brain_local._Calls(Grid((1456, 819)), False, None, [])
    assert c.end() == "" and not c.ended


def test_the_same_step_again_and_again_is_the_end():
    told = 'Click the "บันทึก" button.'
    assert do(CLICK, before=[told] * 2).startswith("click") and do(CLICK, before=[told, "Scroll", told, told]).startswith("click")
    assert do(CLICK, before=["x", told, told + " (this was not carried out: y)", told]) == f'fail "{brain_local.OVER["same"][0]}"\n'


def test_what_the_program_tells_us():
    screen = prompt.Screen((1456, 819), {"title": "Mail: 3 new", "app": "Chrome"}, [{"title": "x", "app": "Files", "active": False}], (12, 34),
                           [{"role": "button", "name": "Save", "x": 1, "y": 2, "w": 30, "h": 20}])
    steps = [prompt.Step('click 12 34 "Save"', True), prompt.Step('drag 1 2 3 4 "a 5 6"', True), prompt.Step('!key enter "ส่ง"', False, "declined")]
    said_ = [prompt.Said("one\ntwo: three"), prompt.Said("สี่", spoken=True, finished=False)]
    h = hear(prompt.full_text(said_, ["earlier: a", "b"], steps, screen, steps, ["Somebody has moved the window."]))
    assert h.wants == ["one\ntwo: three", "สี่"] and h.mouse == (12, 34) and h.front == '"Mail: 3 new" (Chrome) is in front. Also open: "x" (Files).'
    assert h.done == ['Click "Save"', 'Drag "a 5 6"', 'Key enter "ส่ง" (this was not carried out: the person said no)']
    assert h.failed == "the person said no" and h.notes == ["Somebody has moved the window."]
    h = hear(prompt.turn_text([], screen, steps[:2], []))
    assert not (h.wants or h.done or h.failed or h.notes) and h.mouse == (12, 34)


def test_a_program_that_does_not_know_calls():
    async def go():
        t = Talk("ollama", [called("other", CLICK)])
        whole = t.__call__

        async def chat(request):
            if "tools" in await request.json():
                return web.json_response({"error": "registry.ollama.ai/library/m does not support tools"}, status=400)
            return await whole(request)
        async with Stand(ollama(chat=chat)) as s:
            b = LocalBrain(Place("ollama", s.base, "m"))
            await b.start()
            assert await said(b) == 'click 728 410 "บันทึก"\nlook\n'
            assert t.asked[-1]["messages"][0]["content"].endswith(AS_TEXT.replace("{hand}", json.dumps(HAND))) and '"computer_use"' in t.asked[-1]["messages"][0]["content"]
            await b.close()
    run(go())


@pytest.mark.parametrize("kind", KINDS)
def test_calls_can_be_stopped(kind):
    async def go():
        t = Talk(kind, [called(kind, CLICK)], gap=0.03)
        async with Stand(server(t)) as s:
            b = LocalBrain(Place(kind, s.base, "m"))
            await b.start()
            task = asyncio.create_task(said(b))
            await asyncio.sleep(0.05)
            await b.interrupt()
            assert await task == ""
            await asyncio.wait_for(t.left.wait(), 1)
            t.gap, t.answers = 0, [called(kind, CLICK)]
            assert await said(b, SCREEN) == 'click 728 410 "บันทึก"\nlook\n'       # the request still stands, and nothing counts as done
            words = json.dumps(t.asked[-1]["messages"][-1], ensure_ascii=False)
            assert "Instruction: save" in words and "Step 1" not in words
            await b.close()
    run(go())


def shot(*boxes) -> bytes:
    import io
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (1456, 819), "#fafafa")
    for b in boxes:
        ImageDraw.Draw(im).rectangle(b, fill="#1a6")
    out = io.BytesIO()
    im.save(out, "JPEG", quality=80)
    return out.getvalue()


def test_what_has_worked_is_not_done_twice():
    """Seen with every small model: the expense was saved three times, three bags lay in the cart, the switch was back where it was."""
    press = {"choices": [{"index": 0, "delta": {"content": 'Click "Save".', "tool_calls": [
        {"index": 0, "function": {"name": "computer_use", "arguments": '{"action": "left_click", "coordinate": [500, 500]}'}}]}}]}
    roll = {"choices": [{"index": 0, "delta": {"content": "Scroll down.", "tool_calls": [
        {"index": 0, "function": {"name": "computer_use", "arguments": '{"action": "scroll", "coordinate": [500, 500], "pixels": -500}'}}]}}]}
    before, cursor, after = shot(), shot((10, 10, 11, 25)), shot((1000, 40, 1014, 54))
    result = "RESULT: Done: click.\nSCREEN: \"x\" in front. Mouse at 1 2."

    async def go(call, pictures, results):
        talk = Talk("llamacpp", [[call]] * len(pictures))
        async with Stand(server(talk)) as srv:
            b = LocalBrain(Place("llamacpp", srv.base, "m"))
            await b.start()
            out = [await said(b, "REQUEST (typed): save it", (pictures[0],))]
            for p, r in zip(pictures[1:], results):
                out.append(await said(b, r, (p,)))
            await b.close()
            return out
    once = f'done "{brain_local.OVER["once"][1]}"\n'
    click = 'click 728 410 "Save"\nlook\n'
    assert run(go(press, [before, after], [result])) == [click, once]
    assert run(go(press, [before, cursor], [result])) == [click, click]                                      # nothing has happened: try again
    failed = 'RESULT: Not done: click 728 410 "Save" — the screen has changed there.\nSCREEN: "x" in front. Mouse at 1 2.'
    assert run(go(press, [before, after], [failed])) == [click, click]                                       # it was not carried out
    assert run(go(press, [before, after], ["REQUEST (typed): save it once more\n" + result])) == [click, click] # the person wants it again
    assert run(go(roll, [before, after, before, after, before], [result] * 4))[-1].startswith("scroll")      # scrolling on is no repetition


@pytest.mark.parametrize("words", ['1. Action: Click "Save".\n2. computer_use("click", [500, 500])', "1. Action: Click on the menu\n   ค่าน้ำมันรถ\n   ค่าน้ำมันรถ"])
def test_talking_about_a_call_is_not_an_answer(words):
    """GUI-Owl wrote it like this until the instructions named the marks; it was shown to the person as the result."""
    async def go():
        talk = Talk("llamacpp", [[words]])
        async with Stand(server(talk)) as srv:
            b = LocalBrain(Place("llamacpp", srv.base, "m"))
            await b.start()
            out = await said(b)
            await b.close()
            return out
    assert run(go()) == "look\n"
