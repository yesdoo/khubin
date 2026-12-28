"""The first five minutes: the order of the pages, on every system, and that nobody can get stuck."""
import itertools
import json
import re
from dataclasses import replace
from pathlib import Path

import pytest

from khubin.core.first_run import AGREED, LINUX, MAC, WINDOWS, Facts, First, pane
from khubin.core.first_words import HEARERS, OWN, PRIVACY, RECIPE, WAYS, WORDS

FRESH_MAC = dict(system=MAC, version=(27, 3), screen="no", control="none", mic="unasked", ears="fetching", share=0.0)
FRESH_WINDOWS = dict(system=WINDOWS, version=(10, 0), mic="unasked", ears="fetching", share=0.0)


def walk(first, facts, does):
    """Go through the pages. does: what happens on each page: (facts that change, button) or None to say no to it."""
    seen = []
    while (step := first.now(Facts(**facts))) and len(seen) < 30:
        seen.append(step)
        what = does.get(step, "skip")
        if isinstance(what, dict):
            facts.update(what)
        elif what == "ask":
            assert first.press("ask", Facts(**facts))
            first.ended("done")
        else:
            first.press(what, Facts(**facts))
    return seen


def test_a_mac_asks_for_the_small_permission_first_and_shows_something_with_it():
    first = First("th")
    seen = walk(first, dict(FRESH_MAC), {"hello": "start", "ai": {"ai": True}, "see": {"screen": "yes"}, "show": "ask",
                                         "control": {"control": "all"}, "do": "ask", "ready": "finish"})
    assert seen == ["hello", "try", "ai", "see", "show", "control", "do", "voice", "ready"]
    assert first.done and first.agreed == AGREED


def test_on_windows_nothing_has_to_be_allowed_before_the_first_success():
    seen = walk(First("en"), dict(FRESH_WINDOWS), {"hello": "start", "ai": {"ai": True}, "show": "ask", "do": "ask", "ready": "finish"})
    assert seen == ["hello", "try", "ai", "show", "do", "voice", "ready"]


@pytest.mark.parametrize("facts", [FRESH_MAC, FRESH_WINDOWS, dict(system=LINUX)])
def test_who_says_not_now_everywhere_still_arrives(facts):
    first = First("en")
    seen = walk(first, dict(facts), {"hello": "start", "ready": "finish"})
    assert first.done and seen[-1] == "ready" and "show" not in seen and "do" not in seen, "without an AI there is nothing to try"


def test_no_combination_of_facts_is_a_dead_end():
    for system, ai, screen, control, mic, ears in itertools.product((MAC, WINDOWS, LINUX), (True, False), ("yes", "no", "asking"), ("all", "some", "none"),
                                                                    ("yes", "no", "unasked", "missing"), ("here", "off", "fetching", "failed")):
        for version in ((15, 8), (26, 7), (27, 2), (27, 3)) if system == MAC else ((10, 0),):
            first, facts = First("th"), dict(system=system, version=version, ai=ai, screen=screen, control=control, mic=mic, ears=ears)
            seen = walk(first, facts, {"hello": "start", "ready": "finish"})
            assert first.done and len(seen) == len(set(seen)), (facts, seen)


def test_nothing_is_fetched_or_asked_before_they_agree():
    first, f = First("en", ways=WAYS), Facts(**FRESH_MAC)
    for do in ("allow", "ask", "way", "page", "key", "cancel", "settings", "skip", "finish", "tried", "fetch", "later"):
        assert first.press(do, f, "chatgpt") == [] and first.now(f) == "hello"
    assert first.press("start", f) == [("fetch", "ears")]
    assert First("en").press("start_later", f) == [("fetch", "eyes")], "who pays for every megabyte can say so before the first one"


def test_who_has_agreed_to_an_older_text_is_asked_again():
    first = First.from_kept({"agreed": AGREED - 1, "past": ["try"], "done": False}, "en")
    assert first.now(Facts(**FRESH_WINDOWS)) == "hello"


def every_page():
    for system in (MAC, WINDOWS, LINUX):
        yield "ai", Facts(system=system, fetching=0.4, ai_name="OpenAI")
        yield "ai", Facts(system=system, fetching=-1)
        yield "ai", Facts(system=system, consent="ยอมไหม / Do you agree?")
        yield "report", Facts(system=system)
        yield "hear", Facts(system=system, trouble="ไม่ตอบ / It does not answer")
        yield "hear", Facts(system=system, fetching=-1)
        for ears in ("off", "failed"):
            yield "voice", Facts(system=system, ears=ears)
            yield "hear", Facts(system=system, ears=ears)
        for mic in ("unasked", "yes"):
            yield "voice", Facts(system=system, mic=mic, hearing={"way": "openrouter", "of": {}}, mic_off_s=0)
        for version in ((15, 8), (26, 7), (27, 2), (27, 3), (28, 0)) if system == MAC else ((10, 0),):
            for step in First().plan(Facts(system=system)):
                for control, screen, mic, ears in (("none", "no", "unasked", "fetching"), ("some", "asking", "no", "here"), ("all", "yes", "yes", "here"), ("all", "yes", "unasked", "here")):
                    yield step, Facts(system=system, version=version, control=control, screen=screen, mic=mic, ears=ears, hotkey=("ctrl", "j"))
    yield "move", Facts(system=MAC, version=(27, 3), away=True)


def test_every_page_is_there_in_both_languages_and_without_holes():
    pages = [(step, f, "") for step, f in every_page()] + [("ai", Facts(system=WINDOWS), w.id) for w in WAYS if w.own_page]
    pages += [("hear", Facts(system=WINDOWS, connected=all_), w.id if w.own_page else "") for w in HEARERS for all_ in ((), tuple(h.id for h in HEARERS))]
    for step, f, way in pages:
        for language in ("th", "en"):
            page = First(language, ways=HEARERS if step == "hear" else WAYS, way=way).view(f, step)
            page["lines"] = [] if f.consent else page["lines"]      # that comes from the way itself
            said = [page["title"], *page["lines"], *page["steps"], page["note"], page.get("request", ""), *page.get("examples", []), page.get("field", ""), page.get("send", "")]
            said += [b["text"] for b in (page["main"], page["other"]) if b] + [w[x] for w in page.get("ways", []) for x in ("name", "sub")]
            said += [page["progress"]["text"]] if "progress" in page else []
            assert page["title"] and not any(re.search(r"[{}]", x) for x in said), (step, f)
            if language == "th":
                assert all(re.search("[ก-ฮ]", x) for x in [page["title"], *page["lines"], *page["steps"]] if x), (step, said)
            else:
                assert not any(re.search("[ก-ฮ]", x) for x in said if x != f.trouble), (step, said)


def test_a_page_never_speaks_of_another_system():
    for step, f in every_page():
        for language in ("th", "en"):
            page = First(language).view(f, step)
            said = " ".join([page["title"], *page["lines"], *page["steps"], page["note"]])
            if f.system != MAC:
                assert not re.search(r"macOS|\bMac\b|Applications", said), (step, f.system, said)
            if f.system != WINDOWS:
                assert "Windows" not in said, (step, f.system, said)


@pytest.mark.parametrize("version, name", [((26, 7), "Accessibility"), ((27, 0), "Device Control and Data Access"), ((27, 2), "Device Control and Data Access"),
                                           ((27, 3), "System & App Protection Override"), ((28, 1), "System & App Protection Override")])
def test_the_permission_has_the_name_that_this_macos_uses(version, name):
    assert pane(version, "en") == name
    page = First("en").view(Facts(system=MAC, version=version, control="none", ai=True), "control")
    assert name in " ".join(page["steps"])


def test_from_273_on_the_right_button_is_named_and_the_warning_not_talked_away():
    for language in ("th", "en"):
        page = First(language).view(Facts(system=MAC, version=(27, 3), control="none", ai=True), "control")
        assert "Override System Protections" in " ".join(page["steps"]) and page["note"]
        some = First(language).view(Facts(system=MAC, version=(27, 3), control="some", ai=True), "control")
        assert "Choose Apps" in " ".join(some["lines"]) and "−" in " ".join(some["steps"])


def test_only_the_driver_asks_the_system_and_it_knows_when_to_open_the_settings():
    f = Facts(system=MAC, version=(27, 3), screen="no", control="none", ai=True)
    for step, what in (("see", "screen"), ("control", "control")):
        assert First("en").press("allow", f, only=step) == [("ask", what)]


def given(orders):
    """What goes to the AI, without the word for it."""
    assert [what for what, _ in orders][-1] == "connect", orders
    return json.loads(orders[-1][1])


def test_each_way_to_an_ai_gets_what_it_needs_and_nothing_before():
    f = Facts(**FRESH_WINDOWS)
    for way in WAYS:
        first = First("en", AGREED, ["try"], ways=WAYS)
        orders = first.press("way", f, way.id)
        page = first.view(f)
        if way.fields:
            assert orders == [("cancel", "")] and [x["id"] for x in page["fields"]] == ["address", "key", "model"] and page["main"] is None
            for broken in ("", "x", "[1]", "null", '{"key": "sk-123", "model": "m"}'):
                assert first.press("key", f, broken) == []
            sent = given(first.press("key", f, '{"address": " https://x.example/v1 ", "key": "sk-123", "more": "x"}'))
            assert sent == {"way": "other", "address": "https://x.example/v1", "key": "sk-123", "model": ""}, "without a model there will be a list"
            assert [c["id"] for c in first.view(Facts(**FRESH_WINDOWS, choices=("m1", "m2")))["choices"]] == ["m1", "m2"]
            assert "sk-123" not in str(first.view(f)) and first.press("back", f) == [("cancel", "")]
        elif way.asks:
            assert orders == [("cancel", "")] and page["main"]["do"] == "go" and given(first.press("go", f)) == {"way": way.id}, "gigabytes only after they were told"
        elif way.page:
            assert way.who in page["title"] and page["steps"] and page["field"] and page["send"] == ("Agree and connect" if way.agree else "Connect")
            assert first.press("page", f) == [("page", way.page)] and way.page.startswith("https://")
            orders = first.press("key", f, "  sk-123 ")
            assert given(orders) == {"way": way.id, "key": "sk-123"} and orders[:-1] == [("agree", way.id)] * way.agree and first.press("key", f, "  ") == []
            assert "sk-123" not in str(first.view(f)) and "sk-123" not in str(first.kept())
            assert first.press("back", f) == [("cancel", "")] and "ways" in first.view(f)
        else:
            assert given(orders) == {"way": way.id} and "ways" in page
    assert First("en", AGREED, ["try"], ways=WAYS).press("way", f, "somewhere else") == []


def test_the_words_of_the_ways_are_there_for_every_way_of_the_program():
    from khubin.core.ways import ways
    assert {w.id for w in WAYS} == set(ways()) and all(ways()[w.id].page == w.page for w in WAYS if w.page)
    for w in WAYS:                                      # what the program asks consent for has to be agreed to on the page
        assert w.agree == bool(ways()[w.id].consent({}, "standard")), w.id


def test_a_way_that_is_connected_already_is_only_chosen():
    f = Facts(**FRESH_WINDOWS, connected=("claude",))
    first = First("en", AGREED, ["try"], ways=WAYS)
    assert {w["id"]: w["sub"] for w in first.view(f)["ways"]}["claude"] == "Connected already"
    assert first.press("way", f, "claude") == [("choose", "claude")]
    first.press("way", Facts(**FRESH_WINDOWS, connected=("claude",), trouble="This key does not work"), "claude")
    assert first.view(f)["field"], "it is connected, but does not work: a new key"


def test_a_model_that_runs_here_already_costs_no_gigabytes():
    f = Facts(**FRESH_WINDOWS, offers=(("http://127.0.0.1:11434", "Ollama", "qwen3-vl:8b"),))
    first = First("en", AGREED, ["try"], ways=WAYS)
    first.press("way", f, "local")
    page = first.view(f)
    assert page["choices"][0]["text"] == "qwen3-vl:8b in Ollama" and "3.4 GB" in page["main"]["text"]
    assert given(first.press("go", f, page["choices"][0]["id"])) == {"way": "local", "address": "http://127.0.0.1:11434", "model": "qwen3-vl:8b"}
    assert given(first.press("go", f, '{"address": "http://elsewhere", "model": "x"}')) == {"way": "local"}, "only what was offered"


def test_who_can_listen_gets_what_it_needs_and_nothing_before():
    f = Facts(**{**FRESH_WINDOWS, "ears": "here"})
    for way in HEARERS:
        first = First("en", ways=HEARERS)
        orders = first.press("way", f, way.id, "hear")
        page = first.view(f, "hear")
        if way.id == OWN:
            assert orders == [("choose", OWN)] and "ways" in page, "it is there, and never has to be connected"
        elif way.fields:
            assert orders == [("cancel", "")] and [x["id"] for x in page["fields"]] == ["address", "key", "model"] and page["main"] is None
            assert first.press("key", f, '{"key": "sk-123", "model": "m"}', "hear") == [], "not without an address"
            sent = given(first.press("key", f, '{"address": " 192.168.1.20:8080 ", "key": "", "model": ""}', "hear"))
            assert sent == {"way": "other", "address": "192.168.1.20:8080", "key": "", "model": ""}
            assert [c["id"] for c in first.view(replace(f, choices=("m1", "m2")), "hear")["choices"]] == ["m1", "m2"]
        else:
            assert way.who in page["title"] and way.who in page["lines"][0] and page["steps"] and page["field"] and page["send"] == "Connect"
            assert first.press("page", f, "", "hear") == [("page", way.page)] and way.page.startswith("https://")
            assert first.press("key", f, "  sk-123 ", "hear") == [("connect", json.dumps({"way": way.id, "key": "sk-123"}))]
            assert "sk-123" not in str(first.view(f, "hear"))
        assert first.press("back", f, "", "hear") == [("cancel", "")] and "ways" in first.view(f, "hear")
        for do in ("agree", "elsewhere", "paste", "over", "skip", "allow", "start", "finish"):
            assert first.press(do, replace(f, address="https://auth.example/x"), "x", "hear") == [], f"{do}: that belongs to other pages"


def test_ours_and_one_whose_key_is_there_are_one_click_away():
    first, f = First("en", ways=HEARERS), Facts(connected=(OWN, "openrouter"))
    subs = {w["id"]: w["sub"] for w in first.view(f, "hear")["ways"]}
    assert "one click" in subs["openrouter"] and "goes to OpenRouter and Microsoft" in subs["openrouter"], "before the click it still says where the sound goes"
    assert "in advance" in subs["openai"] and "No sound leaves" in subs[OWN]
    assert first.press("way", f, "openrouter", "hear") == [("choose", "openrouter")] and "ways" in first.view(f, "hear")
    used = replace(f, hearing={"way": "openrouter", "of": {}})
    assert first.press("way", used, "openrouter", "hear") == [("cancel", "")] and first.view(used, "hear")["field"], "it is in use: they want to change its key"
    assert first.press("way", used, OWN, "hear") == [("choose", OWN)] and "ways" in first.view(used, "hear")


def came(first, f, **of_it):
    """The core has tried whoever they have pressed, and tells what came of it."""
    assert first.view(replace(f, fetching=-1, trouble=""), "hear")["progress"]
    return first.view(replace(f, **of_it), "hear")


OFF = "Nobody answers at 192.168.1.20:8080"


@pytest.fixture
def home():
    """Their own server listens, and has just been switched off."""
    of = {"address": "http://192.168.1.20:8080/v1", "model": "m"}
    return First("en", ways=HEARERS), Facts(connected=(OWN, "other", "openrouter"), hearing={"way": "other", "of": {"other": of}}, trouble=OFF, other=of)


def test_trouble_with_one_who_listens_is_no_trouble_with_another(home):
    """The key for OpenRouter is as good as before, and its page has nothing to do with a server that is off."""
    first, f = home
    assert first.view(f, "hear")["trouble"] == OFF and first.press("way", f, OWN, "hear") == [("choose", OWN)], "back to ours is always one click"
    assert first.press("way", f, "openrouter", "hear") == [("choose", "openrouter")] and "ways" in first.view(f, "hear"), "that server opens no page about its key"
    page = came(first, f, trouble="OpenRouter has no credit")
    assert page["field"] and page["trouble"] == "OpenRouter has no credit"
    first.press("way", f, "openai", "hear")
    for _ in range(2):                                          # it is refused at once, without a try, and once more with the same words
        assert first.view(f, "hear")["field"] and "trouble" not in first.view(f, "hear")
        refused = replace(f, trouble="This key belongs to Anthropic")
        first.press("key", f, "sk-ant-1", "hear")
        assert "trouble" not in first.view(f, "hear")
        assert first.view(refused, "hear")["trouble"] == refused.trouble
        first.press("key", refused, "sk-ant-1", "hear")


def test_the_one_in_use_is_tried_again_with_one_click_when_it_has_trouble(home):
    """They have switched it on again, or filled up their credit. Their key is as good as before, and was shown only once."""
    first, f = home
    assert first.press("way", f, "other", "hear") == [("choose", "other")] and "ways" in first.view(f, "hear")
    assert "ways" in came(first, f, trouble="")
    assert first.press("way", f, "other", "hear") == [("choose", "other")]
    page = came(first, f)                                       # it is still off: now they can change its address
    assert page["trouble"] == OFF and [x["value"] for x in page["fields"]] == ["http://192.168.1.20:8080/v1", "", "m"], "nobody types it twice"
    gone = replace(f, connected=(OWN,), hearing={"way": "openrouter", "of": {}}, trouble="There is no key for OpenRouter")
    assert first.press("way", gone, "openrouter", "hear") == [("cancel", "")] and first.view(gone, "hear")["field"] and first.view(gone, "hear")["trouble"], "nothing to try with"


def test_one_that_was_chosen_with_a_click_and_wants_more_gets_its_page():
    first, f = First("en", ways=HEARERS), Facts(connected=(OWN, "openrouter"), hearing={"way": OWN, "of": {}})
    first.press("way", f, "openrouter", "hear")
    assert "ways" in first.view(f, "hear"), "nothing flickers while the store of keys is asked"
    failed = replace(f, trouble="OpenRouter does not accept this key")
    for _ in range(2):
        page = came(first, f, trouble=failed.trouble)
        assert page["field"] and page["trouble"], "here it can be put right"
        assert first.press("key", failed, "sk-or-2", "hear") == [("connect", '{"way": "openrouter", "key": "sk-or-2"}')]
        assert first.view(f, "hear")["field"], "and its page stays until it is tried once more"
    assert first.press("back", f, "", "hear") == [("cancel", "")] and "ways" in first.view(f, "hear")
    assert first.press("way", f, "openrouter", "hear") == [("choose", "openrouter")], "and they can try it once more"


@pytest.mark.parametrize("known", [True, False])
def test_trouble_that_comes_later_opens_no_page(known):
    """It was taken, and works. Hours later that computer is switched off: its page opened by itself over whatever they were doing in the settings."""
    first, f = First("en", ways=HEARERS), Facts(connected=(OWN, "openrouter") if known else (OWN,), hearing={"way": OWN, "of": {}})
    first.press("way", f, "openrouter", "hear")
    if not known:
        first.press("key", f, "sk-or-1", "hear")
    used = replace(f, hearing={"way": "openrouter", "of": {}})
    assert "ways" in came(first, f, hearing=used.hearing), "and the page on which they have typed its key is over"
    later = first.view(replace(used, trouble="OpenRouter does not answer"), "hear")
    assert "ways" in later and later["trouble"]


def test_when_the_model_that_we_ask_for_is_gone_another_one_can_be_taken():
    """The first one that we offer is a preview of Microsoft. The key was refused together with it, so it goes along once more."""
    first, f = First("en", ways=HEARERS), Facts(hearing={"way": OWN, "of": {}})
    first.press("way", f, "openrouter", "hear")
    first.press("key", f, "sk-or-1", "hear")
    f = replace(f, trouble="OpenRouter has no model mai-transcribe-2.5", choices=("mai-transcribe-2", "scribe-v3"))
    page = first.view(f, "hear")
    assert [c["id"] for c in page["choices"]] == ["mai-transcribe-2", "scribe-v3"] and page["choose"] and page["field"] and page["trouble"] and not page["steps"]
    assert given(first.press("model", f, '{"key": " sk-or-1 ", "model": "scribe-v3", "address": "x"}', "hear")) == {"way": "openrouter", "key": "sk-or-1", "model": "scribe-v3"}
    for wrong in ('{"key": "sk-or-1", "model": "another"}', "x", "[]", "{}"):
        assert first.press("model", f, wrong, "hear") == [], wrong


def test_nobody_can_be_chosen_to_listen_before_ours_is_there():
    """Without ours nobody would hear "stop"."""
    for ears in ("off", "fetching", "failed"):
        page = First("en", ways=HEARERS, way="openrouter").view(Facts(ears=ears), "hear")
        assert page["title"] == "Khubin's own comes first" and "stop" in page["lines"][0] and not {"ways", "field", "fields"} & set(page), ears


def test_a_server_for_speech_that_runs_here_already_is_one_click():
    f = Facts(offers=(("http://127.0.0.1:8000/v1", "speaches", "whisper-large-v3"),))
    first = First("en", ways=HEARERS)
    first.press("way", f, "other", "hear")
    page = first.view(f, "hear")
    assert page["offers"][0]["text"] == "whisper-large-v3 in speaches" and page["offered"]
    assert given(first.press("go", f, page["offers"][0]["id"], "hear")) == {"way": "other", "address": "http://127.0.0.1:8000/v1", "model": "whisper-large-v3"}
    assert first.press("go", f, '{"address": "http://elsewhere", "model": "x"}', "hear") == [], "only what was offered"
    assert "offers" not in first.view(replace(f, choices=("m1",)), "hear"), "now it is about the models of the address that they have typed"


def test_while_a_test_sentence_is_listened_to():
    first = First("en", ways=HEARERS)
    page = first.view(Facts(fetching=-1), "hear")
    assert page["progress"] == {"text": "It is listening to a test sentence", "share": -1} and page["other"]["do"] == "cancel" and page["main"] is None
    assert first.view(Facts(fetching=-1, ai_says="Connecting to 192.168.1.20"), "hear")["progress"]["text"] == "Connecting to 192.168.1.20"
    assert "browser" not in first.view(Facts(fetching=-1, address="https://auth.example/x"), "hear"), "that is the sign-in of the AI"


@pytest.mark.parametrize("hearing, name", [({"way": "openrouter", "of": {}}, "OpenRouter"), ({"way": "openai", "of": {"openai": {"address": "https://api.openai.com/v1"}}}, "OpenAI"),
                                           ({"way": "other", "of": {"other": {"address": "http://192.168.1.20:8000/v1"}}}, "192.168.1.20"),
                                           ({"way": "other", "of": {}}, "the service that you have chosen"), ({"way": "newer", "of": {}}, "the service that you have chosen")])
def test_the_page_about_talking_says_where_the_sound_goes(hearing, name):
    """It promised that no sound leaves this computer, also to whoever had chosen a service in the settings."""
    for system, ears in itertools.product((MAC, WINDOWS), ("here", "fetching", "off")):
        f = Facts(system=system, mic="unasked", ears=ears, ai=True, ai_name="Anthropic")
        for own in ({}, {"way": OWN, "of": {}}):
            assert "No sound leaves it" in First("en").view(replace(f, hearing=own), "voice")["lines"][0]
        said = First("en").view(replace(f, hearing=hearing), "voice")["lines"]
        assert f"goes to {name} to be turned" in said[0] and "No sound" not in " ".join(said) and "beside you" in said[0], said


def test_what_is_said_about_silence_is_what_the_setting_says():
    f = Facts(system=WINDOWS, mic="yes")
    for seconds, th, en in ((60, "ถ้าเงียบไป 1 นาทีจะปิดเอง", "After 1 minute of silence"), (5, "5 วินาที", "After 5 seconds"), (90, "1 นาทีครึ่ง", "1½ minutes"), (3600, "1 ชั่วโมง", "1 hour")):
        assert th in First("th").view(replace(f, mic_off_s=seconds), "voice")["lines"][1].replace(" จะ", "จะ") and en in First("en").view(replace(f, mic_off_s=seconds), "voice")["lines"][1]
    never = First("en").view(replace(f, mic_off_s=0), "voice")["lines"][1]
    assert "Until then it stays on" in never and "by itself" not in never


def test_what_has_to_be_agreed_to_stands_alone_and_there_is_a_way_around():
    f = Facts(**FRESH_WINDOWS, ai_name="Anthropic", consent="Anthropic keeps the pictures for 30 days")
    first = First("en", AGREED, ["try"], ways=WAYS)
    page = first.view(f)
    assert page["title"] == "Before Anthropic sees your screen" and page["lines"] == ["Anthropic keeps the pictures for 30 days"]
    assert first.press("agree", f) == [("agree", "")]
    first.press("elsewhere", f)
    assert "ways" in first.view(f)


def test_the_browser_that_does_not_open_and_the_wrong_address():
    f = dict(FRESH_WINDOWS, fetching=-1, ai_says="Allow it in your browser", address="https://auth.example/x")
    first = First("en", AGREED, ["try"], ways=WAYS)
    page = first.view(Facts(**f))
    assert page["browser"]["address"] == "https://auth.example/x" and page["main"] is None
    assert first.press("paste", Facts(**f), " http://127.0.0.1:1/x ") == [("paste", "http://127.0.0.1:1/x")] and first.press("over", Facts(**f)) == [("over", "")]
    assert first.view(Facts(**f, trouble="Not the one"))["trouble"] == "Not the one"


def test_what_is_kept_for_the_free_key_is_said_before_it_is_used():
    free = next(w for w in WAYS if w.agree)
    for language, said in (("th", "พนักงานอาจเปิดดู"), ("en", "people there may look")):
        page = First(language, AGREED, ["try"], ways=WAYS, way=free.id).view(Facts(**FRESH_WINDOWS))
        assert said in page["lines"][0] and page["main"]["do"] == "page", "at the top, where nobody has to scroll for it"


def test_where_the_data_goes_can_be_read_before_anything_is_chosen():
    for past in ([], ["try"]):
        first, f = First("en", AGREED if past else 0, past, ways=WAYS), Facts(**FRESH_MAC)
        assert first.view(f)["privacy"] and first.press("privacy", f) == [("page", PRIVACY)]


def test_the_key_page_has_a_way_to_try_the_same_key_again():
    first, f = First("en", ways=HEARERS), Facts(**{**FRESH_MAC, "ears": "here"}, connected=(OWN, "openrouter"), hearing={"way": OWN})
    first.press("way", f, "openrouter", "hear")
    first.view(replace(f, fetching=-1), "hear")
    unpaid = replace(f, trouble="Your credit is used up", again=True)
    assert first.view(unpaid, "hear")["main"]["do"] == "again" and first.press("again", unpaid, "", "hear") == [("choose", "openrouter")]
    first.view(replace(f, fetching=-1), "hear")
    refused = replace(f, trouble="It does not accept this key")
    assert first.view(refused, "hear")["main"]["do"] == "page", "the same key once more would be of no use"


def test_how_a_computer_of_ones_own_learns_to_listen_stands_where_its_address_is_asked_for():
    first, f = First("en", ways=HEARERS), Facts(**{**FRESH_MAC, "ears": "here"})
    assert "recipe" not in first.view(f, "hear")
    first.press("way", f, "other", "hear")
    assert first.view(f, "hear")["recipe"] and first.press("recipe", f, "", "hear") == [("page", RECIPE)]
    assert (Path(__file__).parents[1] / RECIPE.partition("/blob/main/")[2]).is_file()


def test_while_the_ai_is_being_connected():
    first, f = First("en", AGREED, ["try"], ways=WAYS), dict(FRESH_WINDOWS)
    browser = first.view(Facts(**f, fetching=-1, ai_says="Allow it in your browser"))
    assert browser["progress"] == {"text": "Allow it in your browser", "share": -1} and browser["main"] is None and browser["other"]["do"] == "cancel"
    download = first.view(Facts(**f, fetching=0.2, ai_name="this computer"))
    assert download["main"]["do"] == "skip" and "this computer" in download["progress"]["text"], "nobody has to wait for gigabytes"
    assert first.press("cancel", Facts(**f, fetching=0.2)) == [("cancel", "")]
    assert first.view(Facts(**f, trouble="This plan is not enough"))["trouble"] == "This plan is not enough"


def test_connected_but_without_credit_is_said_on_the_next_page():
    first = First("en", AGREED, ["try"], ways=WAYS)
    f = Facts(**FRESH_WINDOWS, ai=True, trouble="Your credit is used up")
    assert first.now(f) == "show" and first.view(f)["trouble"] == "Your credit is used up"


def test_a_practice_request_runs_once_and_may_fail_or_be_stopped():
    first = First("en", AGREED, ["try"])
    f = Facts(**{**FRESH_WINDOWS, "ai": True})
    assert first.now(f) == "show"
    assert first.press("ask", f) == [("submit", "Where do I change the volume?")]
    assert first.press("ask", f) == [], "it runs already"
    assert first.view(f)["waiting"]
    first.ended("fail")
    assert first.now(f) == "show" and first.view(f)["trouble"]
    first.press("ask", f)
    first.ended("stopped")
    assert first.now(f) == "do", "whoever stops it has learned how to"


def test_what_did_not_work_is_said_with_its_reason():
    first = First("en", AGREED, ["try"])
    first.press("ask", Facts(ai=True))
    first.ended("fail", "No internet connection")
    assert "(No internet connection)" in first.view(Facts(ai=True))["trouble"]


def test_a_page_alone_is_no_part_of_a_way():
    page = First("en", AGREED, done=True, ways=WAYS).view(Facts(system=MAC, control="none"), "control")
    assert page["step"] == "control" and page["n"] == page["of"] == 0


def test_a_report_can_only_be_sent_once_it_has_been_seen():
    first = First("en", AGREED, done=True)
    page = first.view(Facts(), "report")
    assert page["main"] is None and page["progress"] and first.press("send", Facts(), only="report") == []
    page = first.view(Facts(report="Khubin 1.0"), "report")
    assert page["report"] == "Khubin 1.0" and page["main"]["do"] == "send" and first.press("send", Facts(report="Khubin 1.0"), only="report") == [("report", "")]


def test_talking_waits_for_the_speech_recognition_but_nobody_else_does():
    first, f = First("en", AGREED, ["try", "ai"]), dict(FRESH_WINDOWS, share=0.4)
    page = first.view(Facts(**f))
    assert page["progress"]["share"] == 0.4 and page["main"]["do"] == "later" and first.press("allow", Facts(**f)) == []
    f["ears"] = "here"
    assert first.view(Facts(**f))["main"]["do"] == "allow", "it has arrived while they were looking at it"
    assert first.press("allow", Facts(**f)) == [("speak", "yes"), ("ask", "mic")]
    f["ears"], f["ears_why"] = "failed", "no_room"
    assert "disk" in first.view(Facts(**f))["progress"]["text"]
    f["ears"] = "off"
    assert first.press("fetch", Facts(**f)) == [("fetch", "ears")]
    assert first.press("later", Facts(**f)) == [("speak", "yes")] and first.now(Facts(**f)) == "ready"


def test_who_wants_to_type_is_not_listened_to():
    first = First("en", AGREED, ["try", "ai"])
    assert first.press("skip", Facts(**FRESH_WINDOWS)) == [("speak", "no")] and first.now(Facts(**FRESH_WINDOWS)) == "ready"


def test_words_to_people_beside_one_only_go_somewhere_when_the_ai_is_elsewhere():
    f = dict(system=WINDOWS, mic="unasked", ai=True)
    assert any("beside you" in x and "OpenAI" in x for x in First("en").view(Facts(**f, ai_name="OpenAI"), "voice")["lines"])
    assert not any("beside you" in x for x in First("en").view(Facts(**f, local=True), "voice")["lines"])


def test_what_stops_everything_comes_first():
    f = Facts(system=MAC, away=True)
    assert First("en", AGREED).now(f) == "move" and First("en").press("quit", f) == [("quit", "")]


@pytest.mark.parametrize("kept", [None, [], "x", {"agreed": True}, {"agreed": "1", "past": "try", "done": 1}, {"past": [1, None, "try"]}])
def test_a_damaged_setting_only_shows_the_start_again(kept):
    first = First.from_kept(kept, "en")
    assert first.agreed == 0 and first.done is False and first.now(Facts()) == "hello"


def test_what_is_kept_comes_back():
    first = First("th", AGREED, ["try", "ai"], True)
    assert First.from_kept(first.kept(), "th") == first and first.kept() == {"agreed": AGREED, "past": ["try", "ai"], "done": True}
    first.again()
    assert first.now(Facts(ai=True, mic="missing")) == "try", "they have agreed already"


def test_nobody_pays_by_accident():
    """Before the click it stands there who can use this way and what it costs, in the money of those who read it."""
    ways = {w.id: w for w in WAYS}
    for i, (plan, free, ahead) in enumerate((("จ่าย Plus หรือ Pro", "บัญชีฟรีใช้ไม่ได้", "เติมเงินก่อน"), ("paid Plus or Pro", "Only with", "in advance"))):
        assert plan in ways["chatgpt"].sub[i] and free in ways["chatgpt"].sub[i]
        for id in ("claude", "openai"):
            assert ahead in ways[id].sub[i] and "5 " in ways[id].sub[i], id
        for id in ("openrouter", "openai"):
            sub = next(w for w in HEARERS if w.id == id).sub[i]
            assert ahead in sub and "5 " in sub and ("เสียงส่งไปที่", "Your voice goes to")[i] in sub, id
    for w in (*WAYS, *HEARERS):
        assert not re.search("เซนต์|US cent", " ".join([w.sub[0], *(w.once or ("",))[:1], *(s[0] for s in w.steps), *(w.note or ("",))[:1]])), f"{w.id}: nobody in Thailand counts in cents"
    assert "ChatGPT" in ways["openai"].steps[0][0] and "Claude Pro" in ways["claude"].steps[1][0], "a subscription is no key"


def test_all_words_are_used():
    used = {"watch", "next", "not_worked", "fetching_ai", "fetching_ears", "no_ears", "pane_screen", "pane_273", "pane_27", "pane_26",
            "ai_key", "ai_other", "ai_local", "privacy", "paste", "connect", "agree", "more_ways", "some_ai", "connected", "own_model", "running", "no_browser",
            "no_browser_how", "paste_address", "start_over", "wrong_address", "collecting", "copy", "copy_again", "choose_model", "no_ears_network", "no_ears_no_room", "has_voice_soon",
            "hear_other", "running_here", "trying_ears", "some_service", "goes_off", "stays_on", "recipe"}
    used |= {f"has_{no}{x}" for no in ("", "no_") for x in ("ai", "screen", "control", "voice")}
    for step, f in every_page():
        used.add(First()._which(step, f))
    assert used == set(WORDS)


@pytest.mark.parametrize("text, direction", [("เลื่อนลง", "down"), ("scroll down please", "down"), ("เลื่อนขึ้นหน่อย", "up"), ("หาร้านกาแฟ", ""), ("เปิด Chrome", ""), ("", "")])
def test_plain_commands_work_before_anything_is_connected(text, direction):
    first = First("en", AGREED)
    said = first.tried(text, Facts(**FRESH_MAC))
    assert (said or {}).get("direction", "") == direction
    assert First("en").tried("scroll down", Facts(**FRESH_MAC)) is None, "not before they have agreed"
