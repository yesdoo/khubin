"""A model on this computer, as the program uses it: our own llama.cpp, played by a small script, and what the person is told."""
import asyncio
import json
import sys

import pytest

from khubin import host
from khubin.core import ways
from khubin.core.brain import BrainError, load
from khubin.core.mind import Mind
from khubin.core.prompt import system_prompt
from khubin.core.settings import Settings
from khubin.core import fetch
from khubin.core.ways import local, local_brain, local_programs
from khubin.core.ways.local_programs import TAG, Choice, File, LocalError
from tests.ways.fake_local import Stand, ollama
from tests.ways.test_local_brain import CLICK, Talk, called
from tests.ways.test_local_programs import FAKE

ANSWERS = '''
    def do_POST(self):
        q = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert self.headers["Authorization"] == "Bearer " + os.environ["LLAMA_API_KEY"]
        if "crash" in str(q["messages"][-1]): os._exit(3)
        call = {{"index": 0, "function": {{"name": "computer_use", "arguments": json.dumps({{"action": "left_click", "coordinate": [500, 500]}})}}}}
        body = ("data: " + json.dumps({{"choices": [{{"delta": {{"content": 'Click "Save".', "tool_calls": [call]}}}}]}}) + "\\n\\ndata: [DONE]\\n\\n").encode()
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
'''


@pytest.fixture
async def own(home, monkeypatch):
    """Everything has been fetched already."""
    if sys.platform == "win32":
        pytest.skip("Windows starts no script in the place of llama-server.exe")
    monkeypatch.setenv("KHUBIN_MODELS", str(home / "models"))
    model = Choice("small", "Small", File("m.gguf", "", 1, "x"), File("e.gguf", "", 1, "x"), "MIT", 4200)
    monkeypatch.setattr(local, "MODEL", model)
    local_brain._read_at.clear()
    folder = home / "models/llama"
    (folder / TAG).mkdir(parents=True)
    (folder / "models/small").mkdir(parents=True)
    text = FAKE.replace("    def do_POST(self):\n        os._exit(3)\n", ANSWERS.lstrip("\n")).format(python=sys.executable)
    (folder / TAG / "llama-server").write_text(text)
    (folder / TAG / "llama-server").chmod(0o755)
    (folder / TAG / "mode").write_text("fine")
    for f in model.files:
        (folder / "models/small" / f.name).write_text("x")
        fetch.remember(folder / "models/small" / f.name, f)
    settings = Settings()
    settings.set("ai", {"way": "local", "of": {}, "agreed": []})
    ways.follow(settings)
    yield local.WAY.own
    await local.WAY.close()


async def said(m, text="REQUEST (typed): save"):
    return "".join([p async for p in m.ask(lambda: text, lambda: text, [b"\xff\xd8"])])


async def test_one_program_for_all_conversations_and_a_new_one_when_it_has_died(own):
    m = Mind(lambda: load()(system_prompt((1456, 819))))
    await m.start()
    assert await said(m) == 'click 728 410 "Save"\nlook\n'
    first = own.endpoint
    await m.renew()
    assert await said(m) == 'click 728 410 "Save"\nlook\n' and own.endpoint is first
    with pytest.raises(BrainError):
        await said(m, "REQUEST (typed): crash")
    assert await said(m) == 'click 728 410 "Save"\nlook\n' and own.endpoint is not first
    await m.close()
    assert own.running, "another conversation may come"
    await ways.close(but={"local"})
    assert own.running
    await ways.close(but={"claude"})
    assert not own.running, "another AI has been chosen: it gives its memory back"


class Late:
    """A process of whose end the system tells us late, as on a computer that has much to do."""

    def __init__(self, process):
        self.process, self.seconds, self.returncode = process, 0.3, None

    async def wait(self):
        code = await self.process.wait()
        await asyncio.sleep(self.seconds)
        self.returncode = code
        return code

    def __getattr__(self, name):
        return getattr(self.process, name)


@pytest.mark.parametrize("ends", ["in an answer", "at rest"])
async def test_the_line_breaks_before_we_hear_of_the_end(own, ends):
    m = Mind(lambda: load()(system_prompt((1456, 819))))
    await m.start()
    assert await said(m) == 'click 728 410 "Save"\nlook\n'
    await asyncio.sleep(0.1)                                # the spare one is there too
    first, own._p.process = own.endpoint, Late(own._p.process)
    if ends == "at rest":
        own._p.process.process.kill()
        await own._p.process.process.wait()
    else:
        with pytest.raises(BrainError):
            await said(m, "REQUEST (typed): crash")
    assert await said(m) == 'click 728 410 "Save"\nlook\n' and own.endpoint is not first
    assert ends != "at rest" or not m.switches, "the second conversation has only 12 s to begin, and a large model takes longer to load"
    await m.close()


async def test_connecting_and_leaving_our_own(own, monkeypatch):
    steps = []
    t = await local.WAY.connect({}, steps.append)
    assert t.kept and "seconds for every step" in t.says[1] and own.running and [s.says for s in steps][-2:] == [local.STARTING, local.LOOKING]
    assert local.WAY.connected(t.about) and [c.ok for c in load().check()] == [True]
    await local.WAY.disconnect(t.about)
    assert not own.running and not local.WAY.connected(t.about) and not (host.models_dir() / "llama/models/small").exists()
    with pytest.raises(BrainError) as e:
        await load()(system_prompt((1456, 819))).start()
    assert e.value.says == local.NOT_FETCHED[0] and e.value.final


@pytest.mark.parametrize("mode,says", [("memory", "graphics card"), ("broken", "has ended")])
async def test_a_program_that_does_not_come_up(own, mode, says):
    (own.program / "mode").write_text(mode)
    t = await local.WAY.connect({}, lambda s: None)
    assert not t.kept and says in t.says[1] and t.fix and not own.running


async def test_giving_up_ends_what_was_started(own):
    (own.program / "mode").write_text("never")
    job = asyncio.create_task(local.WAY.connect({}, lambda s: None))
    while not own.running:
        await asyncio.sleep(0.01)
    job.cancel()
    await asyncio.wait([job])
    assert not own.running


@pytest.mark.parametrize("seconds,advice", [(1.2, ""), (3.0, "slow"), (9.0, "much quicker")])
async def test_how_long_a_step_takes_is_said(home, monkeypatch, seconds, advice):
    t = Talk("ollama", [called("ollama", CLICK)])
    async with Stand(ollama(chat=t)) as s:
        local_brain._read_at.clear()
        make = local._brain("ollama", s.base, "qwen3.5:4b")
        monkeypatch.setattr(make, "seconds", property(lambda self: {"line": seconds}, lambda self, v: None), raising=False)
        taken = await local.WAY.connect({"address": s.base, "model": "qwen3.5:4b"}, lambda s: None)
        assert taken.kept and f"{seconds:.1f} seconds" in taken.says[1] and advice in (taken.fix or ("", ""))[1]


async def test_a_program_that_runs_already(home, monkeypatch):
    t = Talk("ollama", [["I cannot do that."]])
    async with Stand(ollama(chat=t)) as s:
        monkeypatch.setattr(local_programs, "PORTS", (int(s.base.rpartition(":")[2]),))
        monkeypatch.delenv("OLLAMA_HOST", raising=False)
        assert await local.WAY.offers() == [{"address": s.base, "name": "Ollama", "models": ["qwen3.5:4b"]}]
        taken = await local.WAY.connect({"address": s.base}, lambda s: None)
        assert not taken.kept and taken.choices == ["qwen3.5:4b"]
        taken = await local.WAY.connect({"address": s.base, "model": "qwen3.5:4b"}, lambda s: None)
        assert not taken.kept and "could not press a button" in taken.says[1]
        steps = []
        taken = await local.WAY.connect({"address": s.base, "model": "gemma4:9b"}, steps.append)       # it has to be fetched first
        assert taken.kept and taken.about["model"] == "gemma4:9b" and [x.share for x in steps if x.share] and ("POST", "/api/pull") in [a[:2] for a in s.asked]
        taken = await local.WAY.connect({"address": s.base, "model": "gemma4:cloud"}, lambda s: None)
        assert not taken.kept and "leave this computer" in taken.says[1]
    assert not (await local.WAY.connect({"address": s.base, "model": "x"}, lambda s: None)).kept
    assert not (await local.WAY.connect({"address": "http://192.168.1.5:11434", "model": "x"}, lambda s: None)).kept, "that is not this computer"


def test_every_trouble_has_words():
    import re
    codes = set(re.findall(r'(?:Local|Fetch)Error\("(\w+)"', "".join(open(m.__file__, encoding="utf-8").read() for m in (local_programs, fetch)))) | {"no_memory", "crashed"}
    for code in codes:
        e = local._as_brain(LocalError(code, "x"))
        assert all(e.says) and e.final


def test_the_short_instructions_have_the_persons_wishes_and_the_system(home):
    b = local.LocalModel(system_prompt((1600, 1000), "Always write Thai"))
    assert "Always write Thai" in b.system and f"the {host.PROMPT['desktop'].split()[0]} computer" in b.system and b.grid.size == (1600, 1000) and "ACTIONS" not in b.system
    assert "always wants" not in local.LocalModel(system_prompt((1600, 1000))).system and json.dumps(b.system)
