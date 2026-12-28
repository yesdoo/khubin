"""What the settings window sees and does about the AI (core/ai.py), with ways that are played."""
import asyncio

import pytest

from khubin.core import ai as A
from khubin.core import ways
from khubin.core.brain import BrainError
from khubin.core.settings import Settings
from khubin.core.ways.way import Consent, Step, Taken, Way


class Played(Way):
    name, maker, takes, costs, privacy, page, paid = ("ทดสอบ", "Test"), "Nobody", "key", ("ฟรี", "Free"), ("ที่นี่", "Here"), "https://example.com", True

    def __init__(self, id_):
        super().__init__()
        self.id, self.there, self.given, self.go, self.pasted = id_, False, [], asyncio.Event(), []
        self.taken = Taken(True, ("ได้", "Good"), about={"free": True})

    def connected(self, about):
        return self.there

    def consent(self, about, mode):
        return Consent("played", ("ยอมไหม", "Agree?")) if about.get("free") and mode != "light" else None

    async def offers(self):
        return [{"address": "a", "name": "n", "models": ["m"]}]

    async def connect(self, given, tell):
        self.given.append(given)
        for i in range(50):
            tell(Step(("กำลังโหลด", "Fetching"), i / 50))
        tell(Step(("เปิดหน้านี้", "Open this"), address="https://example.com/in"))
        await self.go.wait()
        if isinstance(self.taken, Exception):
            raise self.taken
        return self.taken

    def paste(self, address):
        self.pasted.append(address)

    async def disconnect(self, about):
        return Taken(False, ("ออกแล้ว", "Gone"))


class Window:
    def __init__(self, monkeypatch, *all_):
        self.told, self.changes, self.jobs = [], [], []
        monkeypatch.setattr(ways, "ways", lambda: {w.id: w for w in all_})
        self.settings = Settings()
        self.settings.set("language", "en")
        self.ai = A.AI(self.settings, lambda **p: self.told.append(p), self.change, self.later)

    def change(self, key, value):
        self.settings.set(key, value)
        self.changes.append(value)

    def later(self, work):
        self.jobs.append(asyncio.create_task(work))
        return self.jobs[-1]

    async def done(self):
        await asyncio.wait(self.jobs, timeout=2)

    def way(self, id_):
        return next(w for w in self.told[-1]["ways"] if w["id"] == id_)


@pytest.fixture
async def one(home, monkeypatch):
    w = Played("one")
    window = Window(monkeypatch, w, Played("two"))
    window.one = w
    return window


async def test_from_the_key_to_the_consent(one):
    one.ai.do({"do": "connect", "way": "one", "key": "secret", "model": 5, "nonsense": "x"})
    await asyncio.sleep(0.01)
    assert one.one.given == [{"key": "secret"}] and len(one.told) == 2, "a progress is told now and then, not fifty times"
    assert one.told[0]["busy"] == {"way": "one", "says": "Fetching", "share": 0.0, "address": ""} and one.told[0]["said"] is None
    assert one.told[-1]["busy"] == {"way": "one", "says": "Open this", "share": None, "address": "https://example.com/in"}
    one.ai.do({"do": "paste", "address": "http://127.0.0.1:1/auth/callback?x"})
    assert one.one.pasted == ["http://127.0.0.1:1/auth/callback?x"]
    one.one.go.set()
    await one.done()
    t = one.told[-1]
    assert t["busy"] is None and t["chosen"] == "one" and t["said"] == {"way": "one", "ok": True, "says": "Good", "fix": "", "code": "", "choices": []}
    assert one.way("one")["connected"] and one.way("one")["consent"] == {"id": "played", "says": "Agree?", "agreed": False} and not one.way("two")["connected"]
    one.ai.do({"do": "agree"})
    one.ai.do({"do": "budget", "way": "one", "usd": 5})
    assert len(one.changes) == 2 and one.one.purse.budget == 5, "a budget is no reason for a new conversation"
    assert one.way("one")["consent"]["agreed"] and one.way("one")["spent"]["budget"] == 5
    assert Settings()["ai"] == {"way": "one", "of": {"one": {"free": True, "budget": 5}}, "agreed": ["played"]}, "it is written down"
    one.settings.set("model", "light")
    one.ai.tell()
    assert one.way("one")["consent"] is None


async def test_giving_up_and_beginning_anew(one):
    one.ai.do({"do": "connect", "way": "one", "key": "1"})
    await asyncio.sleep(0.01)
    one.ai.do({"do": "cancel"})
    assert one.told[-1]["busy"] is None and one.ai.connecting == ""
    await one.done()
    assert not one.changes and one.told[-1]["said"] is None
    one.ai.do({"do": "connect", "way": "one", "key": "2"})
    await asyncio.sleep(0.01)
    one.ai.do({"do": "connect", "way": "one", "key": "3"})
    await asyncio.sleep(0.01)
    one.one.go.set()
    await one.done()
    assert len(one.changes) == 1 and one.one.given[-1] == {"key": "3"}


@pytest.mark.parametrize("taken,says", [(Taken(False, ("ไม่ได้", "No"), ("ลองใหม่", "Again"), "bad_key", choices=["m"]), "No"), (BrainError("x", says=("ก", "Own words")), "Own words"),
                                        (ValueError("secret"), "It could not be connected")])
async def test_what_goes_wrong_changes_nothing(one, taken, says, caplog):
    one.one.taken = taken
    one.one.go.set()
    one.ai.do({"do": "connect", "way": "one", "key": "secret"})
    await one.done()
    said = one.told[-1]["said"]
    assert not said["ok"] and said["says"] == says and not one.changes and one.told[-1]["busy"] is None and "secret" not in caplog.text
    if isinstance(taken, Taken):
        assert (said["fix"], said["code"], said["choices"]) == ("Again", "bad_key", ["m"])


async def test_a_key_that_is_no_longer_good_is_told_with_its_way(one):
    """So that its page can open. And what is kept of "Another service" beside the key is told, but nothing else."""
    one.ai.do({"do": "connect", "way": "one", "key": "secret"})
    one.one.go.set()
    await one.done()
    one.ai._set(of={"other": {"address": "https://example.com/v1", "model": "eyes-1", "free": True}})
    assert one.ai.facts()["spoiled"] == "" and one.ai.facts()["other"] == {"address": "https://example.com/v1", "model": "eyes-1"}
    assert not one.ai.spoiled(BrainError("limit")) and one.ai.facts()["spoiled"] == ""
    assert one.ai.spoiled(BrainError("bad_key")) and one.ai.facts()["spoiled"] == "one" and one.ai.facts()["trouble"]
    one.ai.do({"do": "connect", "way": "one", "key": "better"})
    await one.done()
    assert one.ai.facts()["spoiled"] == ""


async def test_looking_and_leaving(one):
    one.one.there = True
    one.ai.do({"do": "look"})
    await one.done()
    assert one.way("one")["connected"] and one.way("one")["offers"] == [{"address": "a", "name": "n", "models": ["m"]}]
    one.ai.do({"do": "choose", "way": "one"})
    one.ai.do({"do": "budget", "way": "one", "usd": 3})
    one.ai.do({"do": "disconnect", "way": "one"})
    await one.done()
    await asyncio.sleep(0)
    assert one.told[-1]["chosen"] == "" and not one.way("one")["connected"] and one.told[-1]["said"]["says"] == "Gone" and one.way("one")["spent"]["budget"] == 3


async def test_nonsense_from_the_window_does_no_harm(one):
    for p in ({}, {"do": "connect", "way": "nowhere"}, {"do": "budget", "way": "one"}, {"do": "agree"}, {"do": "fly"}):
        one.ai.do(p)
    assert not one.jobs and not one.changes and one.settings["ai"] == {"way": "", "of": {}, "agreed": []}


async def test_a_file_of_ones_own_wins(one, home):
    one.ai.tell()
    assert one.told[-1]["own"] is False
    (home / "config").mkdir(exist_ok=True)
    (home / "config/brain.py").write_text("class Brain: models = {'standard': 'mine'}")
    one.settings.set("ai", {"way": "one", "of": {}, "agreed": []})
    one.ai.tell()
    from khubin.core.brain import load
    assert one.told[-1]["own"] is True and load().models == {"standard": "mine"}


@pytest.mark.parametrize("value", [None, {}, {"way": "x", "of": {}}, {"way": 1, "of": {}, "agreed": []}, {"way": "x", "of": {"x": 1}, "agreed": []}, {"way": "x", "of": {"x": {"key": "sk-1"}}, "agreed": []},
                                   {"way": "x", "of": {"x": {"budget": -1}}, "agreed": []}, {"way": "x", "of": {"x": {"budget": True}}, "agreed": []}, {"way": "x", "of": {"x": {"free": "yes"}}, "agreed": []},
                                   {"way": "x", "of": {"x": {"address": 5}}, "agreed": []}, {"way": "x", "of": {}, "agreed": [5]},
                                   {"way": "other", "of": {"other": {"address": "http://[::1"}}, "agreed": []}])
def test_settings_that_make_no_sense(home, value):
    """Above all: a key has no place in there."""
    with pytest.raises(ValueError):
        Settings().set("ai", value)
