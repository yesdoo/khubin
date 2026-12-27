"""The first start with everything around it played: who is asked what, when, and what happens then."""
import asyncio
import dataclasses

import pytest

from khubin.core import welcome
from khubin.core.first_run import AGREED, LINUX, MAC, WINDOWS, Facts, First
from khubin.core.first_words import WAYS
from khubin.core.welcome import Hooks, Rights, Welcome


class Played:
    """The driver, the ears, the AI and the app."""

    def __init__(self, system=MAC, version=(27, 3), **allowed):
        self.facts = Facts(system, version)
        self.allowed = {"screen": system != MAC, "control": system != MAC, **allowed}
        self.mic = "yes"
        self.apps = {"ai": False, "ears": "fetching", "share": 0.3, "hotkey": ("ctrl", "j")}
        self.log = []

    async def driver(self, method, **p):
        if isinstance(self.allowed, Exception):
            raise self.allowed
        if method == "allowed":
            return dict(self.allowed)
        self.log.append((method, p["what"]))
        return {}

    def welcome(self, first):
        def note(name):
            return lambda *a: self.log.append((name, *a))
        names = [f.name for f in dataclasses.fields(Hooks) if f.name != "app_facts"]
        self.w = Welcome(first, Rights(self.driver, lambda: self.mic), Hooks(app_facts=lambda: dict(self.apps), **{n: note(n) for n in names}), self.facts)
        return self.w

    def did(self, *names):
        out = [x for x in self.log if x[0] in names]
        self.log.clear()
        return out

    def page(self):
        return next(x[2] for x in reversed(self.log) if x[:2] == ("tell", "welcome"))

    def window(self):
        return next(x[2] for x in reversed(self.log) if x[:2] == ("tell", "welcome_window"))


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(welcome, "LOOK", 0.01)
    monkeypatch.setattr(welcome, "TO_LOOK_AT", {"show": 0.03, "do": 0.0})


@pytest.fixture
def made():
    """Whatever is still looking when a test is over is stopped."""
    all_ = []

    def make(first, *a, **k):
        p = Played(*a, **k)
        all_.append(p.welcome(first))
        return p, p.w
    yield make
    for w in all_:
        w.stop()


async def test_a_mac_from_the_first_page_to_the_last(quick, made):
    p, w = made(First("en", ways=WAYS))
    await w.start()
    assert p.page()["step"] == "hello" and not p.did("fetch", "allow", "listen", "submit", "ai")
    w.on_page({"do": "start"})
    assert p.did("fetch") == [("fetch", "ears")]
    w.on_page({"do": "try", "value": "scroll down"})
    assert ("tell", "scroll", {"direction": "down", "next": "Go on"}) in p.log
    w.on_page({"do": "tried"})
    assert [x["id"] for x in p.page()["ways"] if x["best"]] == ["chatgpt"]
    w.on_page({"do": "way", "value": "chatgpt"})
    assert p.did("ai") == [("ai", {"do": "connect", "way": "chatgpt"})]
    p.apps |= {"fetching": -1, "ai_says": "Allow it in your browser"}
    w.news()
    assert p.page()["progress"]["text"] == "Allow it in your browser"
    p.apps |= {"fetching": None, "ai_says": "", "ai": True, "ai_name": "OpenAI"}
    w.news()
    assert p.page()["step"] == "see"
    w.on_page({"do": "allow"})
    await asyncio.sleep(0)
    assert p.did("allow") == [("allow", "screen")]
    p.allowed |= {"why": {"screen": "asking"}}
    await asyncio.sleep(0.05)
    assert "once more" in p.page()["title"]
    p.allowed["screen"] = True                          # in the settings of macOS; nobody presses anything here
    await asyncio.sleep(0.05)
    assert p.page()["step"] == "show" and not p.did("granted"), "whoever has made macOS ask sees the screen already"
    w.on_page({"do": "ask"})
    assert p.did("submit", "tell", "bar")[:3] == [("tell", "welcome_window", {"open": True, "aside": True}), ("bar", False), ("submit", "Where do I change the volume?")]
    w.ended("done")
    assert not p.did("tell"), "the circle can be looked at before our window covers it again"
    await asyncio.sleep(0.06)
    assert p.window() == {"open": True, "aside": False} and p.page()["step"] == "control"
    w.on_page({"do": "allow"})
    await asyncio.sleep(0)
    assert p.did("allow") == [("allow", "control")]
    p.allowed["why"] = {"control": "some"}
    await asyncio.sleep(0.05)
    assert "Choose Apps" in p.page()["lines"][0]
    p.allowed["control"] = True
    await asyncio.sleep(0.05)
    assert p.did("granted") == [("granted", "control")]
    w.on_page({"do": "ask"})
    w.ended("stopped")
    await asyncio.sleep(0.03)
    assert p.page()["step"] == "voice" and "goes to OpenAI" in p.page()["lines"][1] and p.page()["progress"]["share"] == 0.3
    p.apps |= {"ears": "here", "share": 1.0}
    w.news()
    assert not p.did("listen"), "that it could listen now is no reason to do so"
    w.on_page({"do": "allow"})
    assert p.did("listen", "speak") == [("speak", True), ("listen",)] and "Say" in w.first.view(w.facts)["title"]
    await asyncio.sleep(0.05)
    assert "Say" in w.first.view(w.facts)["title"], "it stays"
    assert w.heard("scroll down") and p.page()["step"] == "ready"
    w.on_page({"do": "finish"})
    assert w.first.done and not w.shown and p.log[-1] == ("bar", True)
    assert p.did("save")[-1] == ("save", {"agreed": AGREED, "past": ["try", "show", "do", "voice"], "done": True})
    again, w = made(First.from_kept(w.first.kept(), "en"))
    await w.start()
    assert not w.shown, "it does not come back"


async def test_the_system_allows_the_microphone_but_we_ask_all_the_same(made):
    p, w = made(First("en", AGREED, ["try", "show", "do"]), WINDOWS, (0, 0))
    p.apps |= {"ai": True, "ears": "here"}
    await w.start()
    assert w.facts.mic == "unasked" and p.page()["main"]["text"] == "Turn on the microphone"
    w.on_page({"do": "allow"})
    p.mic = "no"                                        # and now the system says no
    await w.look()
    w.news()
    assert p.page()["title"] == "The microphone is off"
    w.on_page({"do": "settings"})
    assert p.did("mic_settings")


async def test_who_closes_the_window_still_sees_the_bar_and_goes_on_there_next_time(made):
    p, w = made(First("th"))
    await w.start()
    w.on_page({"do": "start"})
    w.on_page({"do": "close"})
    assert p.window() == {"open": False, "aside": False} and p.log[-1] == ("bar", False)
    kept = p.did("save")[-1][1]
    w.on_page({"do": "start"})
    assert not p.log, "nothing comes from a window that is closed"
    p, w = made(First.from_kept(kept, "th"))
    await w.start()
    assert p.page()["step"] == "try"
    w.on_page({"do": "close"})
    w.once_more()
    assert p.page()["step"] == "try", "from the menu: where they were"
    w.first.done = True
    w.once_more()
    assert p.page()["step"] == "try" and not w.first.done, "and from the beginning for somebody who had finished"


async def test_a_request_that_needs_a_permission_opens_its_page_and_goes_on_when_it_is_there(quick, made):
    p, w = made(First("en", AGREED, [], True), screen=True)
    p.apps["ai"] = True
    await w.start()
    assert not w.shown and w.lacks("control") and p.page()["step"] == "control"
    p.allowed["control"] = True
    await asyncio.sleep(0.05)
    assert not w.shown and p.did("granted", "goes_on") == [("granted", "control"), ("goes_on",)]
    p.allowed["control"] = False
    await w.look()
    w.lacks("control")
    w.on_page({"do": "skip"})
    assert not w.shown and not p.did("goes_on"), "not now is an answer"
    p.apps["ai"] = False
    w.news()
    w.lacks("ai")
    w._since -= welcome.STILL_WANTED + 1
    p.apps["ai"] = True
    w.news()
    assert not w.shown and not p.did("goes_on"), "after an hour nobody expects it to begin by itself"


async def test_macos_asks_again_after_a_month_in_the_middle_of_a_request(made):
    """The page about its question comes at once, not the one that explains the switch in the settings, and a yes is enough: a driver that is started anew
    would make some versions of macOS ask once more."""
    p, w = made(First("en", AGREED, done=True), screen=True, control=True)
    p.apps["ai"] = True
    await w.start()
    p.allowed |= {"screen": False, "why": {"screen": "asking"}}
    assert w.lacks("see")
    await asyncio.sleep(0.05)
    assert "once more" in p.page()["title"]
    p.allowed = {"screen": True, "control": True}
    await w.look()
    w._show()
    assert not w.shown and p.did("granted", "goes_on") == [("goes_on",)]


async def test_the_page_says_at_once_why_it_opens(made):
    """A key was refused. For two seconds they saw "Choose the AI that helps you" and no reason."""
    p, w = made(First("en", AGREED, done=True, ways=WAYS), WINDOWS)
    p.apps |= {"ai": True}
    await w.look()
    p.apps |= {"ai": False, "trouble": "This key is not accepted"}
    w.lacks("ai")
    assert p.page()["trouble"] == "This key is not accepted"


@pytest.mark.parametrize("way,title", [("claude", "Your Claude key"), ("other", "Connect another service"), ("local", "Use an AI on this computer"), ("chatgpt", "Choose the AI that helps you"),
                                       ("", "Choose the AI that helps you")])
async def test_a_refused_key_opens_the_page_of_the_way_in_use(made, way, title):
    """It opened the list of all of them, with "Another service" hidden behind "More ways"."""
    p, w = made(First("en", AGREED, done=True, ways=WAYS), WINDOWS)
    p.apps |= {"trouble": "This key is not accepted", "spoiled": way, "other": {"address": "https://example.com/v1", "model": "eyes-1"}}
    w.lacks("ai")
    page = p.page()
    assert (page["title"], page["trouble"]) == (title, "This key is not accepted")
    if way == "other":
        assert [f["value"] for f in page["fields"]] == ["https://example.com/v1", "", "eyes-1"], "only the key has to be typed again"
    if way == "claude":
        w.on_page({"do": "back"})
        assert p.page()["title"] == "Choose the AI that helps you"
    w.close()
    p.apps |= {"spoiled": ""}
    w.lacks("ai")
    assert p.page()["title"] == "Choose the AI that helps you", "the next time it is about something else"


async def test_a_request_in_the_middle_of_the_start_leads_back_to_what_was_put_off(made):
    p, w = made(First("en", AGREED, ["try", "ai"], ways=WAYS), LINUX)
    await w.start()
    assert p.page()["step"] == "voice"
    w.lacks("ai")
    assert p.page()["step"] == "ai" and p.page()["n"] == 3, "as a part of the start, not alone"


async def test_when_the_system_does_not_answer_nothing_falls_over(made):
    p, w = made(First("en"))
    p.allowed = OSError("no answer")
    await w.start()
    assert p.page()["step"] == "hello"


async def test_linux_has_no_permission_pages(made):
    p, w = made(First("en"), LINUX)
    p.apps["ai"] = True
    await w.start()
    w.on_page({"do": "start_later"})
    assert p.did("fetch") == [("fetch", "eyes")]
    w.on_page({"do": "skip"})
    assert p.page()["step"] == "show"


async def test_a_practice_request_that_failed_brings_the_window_back_at_once(made):
    p, w = made(First("en", AGREED, ["try"]), LINUX)
    p.apps["ai"] = True
    await w.start()
    w.on_page({"do": "ask"})
    w.ended("fail", "No internet connection")
    await asyncio.sleep(0.01)
    assert p.window() == {"open": True, "aside": False} and "No internet" in p.page()["trouble"]
    w.on_page({"do": "ask"})
    w.on_page({"do": "close"})
    w.ended("done")
    await asyncio.sleep(0.01)
    assert not p.window()["open"], "they have closed it meanwhile"


async def test_speech_is_only_taken_away_when_the_window_wants_it(made):
    p, w = made(First("en", AGREED))
    assert w.heard("scroll down") is False, "the window is closed"
    await w.start()
    assert w.heard("scroll down") is True and w.heard("open the calculator") is False
    w.close()
    w.first.done = True
    w.open("report")
    assert w.heard("scroll down") is False


async def test_a_key_goes_to_where_it_is_kept_and_nowhere_else(caplog, made):
    p, w = made(First("en", AGREED, ["try"], ways=WAYS), WINDOWS, (0, 0))
    await w.start()
    w.on_page({"do": "way", "value": "claude"})
    assert p.page()["field"]
    w.on_page({"do": "page"})
    assert p.did("browse") == [("browse", "https://platform.claude.com/keys/api-keys")]
    w.on_page({"do": "key", "value": " sk-hunter2 "})
    assert [x for x in p.log if x[0] == "ai"] == [("ai", {"do": "agree", "way": "claude"}), ("ai", {"do": "connect", "way": "claude", "key": "sk-hunter2"})]
    assert len([x for x in p.log if "hunter2" in str(x)]) == 1 and "hunter2" not in caplog.text
    p.log.clear()
    p.apps["trouble"] = "Claude does not know this key. Copy it again"
    w.news()
    assert p.page()["trouble"] and p.page()["field"], "the page stays, and says what is wrong"
    w.on_page({"do": "back"})
    assert p.did("ai") == [("ai", {"do": "cancel"})] and "hunter2" not in str(w.first)


async def test_the_page_and_the_request_do_not_chase_each_other(quick, made):
    """macOS says that we may see the screen, and gives no picture: its second question is open, or was answered with no. The page came, found nothing missing,
    went and let the request go on, which failed again, every two seconds over the question that the person has to answer."""
    p, w = made(First("en", AGREED, done=True), screen=True, control=True)
    assert w.lacks("see")
    await asyncio.sleep(0.05)
    assert not w.shown and p.did("goes_on") == [("goes_on",)]
    assert not w.lacks("see") and not w.shown, "now the bar says it, with a button to try again"
    w._gone_on = ("see", w._gone_on[1] - 3600)
    assert w.lacks("see"), "much later it is another matter"
