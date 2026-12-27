"""GeminiBrain against a stand-in for Google's server: nothing here needs a key or leaves this computer."""
import asyncio
import random
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pytest

from khubin.core.ways import gemini as gb
from khubin.core.ways.grid import SHORT
from tests.pace import SLOW
from tests.ways.fake_gemini import BAD_KEY, BAD_NEW_KEY, BUSY, KEY, Answer, Fake, error, quota
from khubin.core.ways.gemini import GeminiBrain, GeminiError, Profile, check_key, explain, pacific_midnight

JPEG = b"\xff\xd8\xff\xe0" + bytes(range(256)) * 4
SIZE = (1456, 819)


@pytest.fixture(autouse=True)
def new_day():
    gb._today.clear()


@pytest.fixture
async def g():
    async with Fake() as fake:
        yield fake
        assert not fake.wrong                           # nothing that the real server would have refused


async def brain(g, profile="standard", **kw):
    b = GeminiBrain("You are Khubin. (x y are pixels of the newest picture, from the top left)", KEY, SIZE, profile, base=g.base, **kw)
    await b.start()
    return b


async def all_of(b, text="REQUEST (typed): save it", pictures=(JPEG,)):
    return "".join([p async for p in b.ask(text, pictures)])


# ---------------------------------------------------------------- an ordinary question


async def test_an_answer_comes_in_pieces_and_in_pixels(g):
    b = await brain(g)
    g.next(Answer(['click 500 5', '00 "Sa', 've"\nlo', "ok\n"], pause=0.05))
    got, at = [], []
    async for p in b.ask("REQUEST (typed): save it\nSCREEN: No window is in front. Mouse at 728 410.", [JPEG]):
        got.append(p)
        at.append(time.monotonic())
    assert "".join(got).replace("  ", " ") == 'click 728 410 "Save"\nlook\n' and at[-1] - at[0] > 0.08     # not all at the end
    q = g.asked[0]
    assert q["model"] == "gemini-helium" and q["method"] == "streamGenerateContent"
    assert q["headers"]["x-goog-api-key"] == KEY and q["headers"]["x-goog-api-client"].startswith("khubin")
    body = q["body"]
    assert body["store"] is False and body["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "MINIMAL"}
    assert "inlineData" in body["contents"][0]["parts"][0] and body["contents"][0]["parts"][1]["text"].endswith("Mouse at 500 501.")
    assert SHORT in body["systemInstruction"]["parts"][0]["text"]
    assert b.usage.pictures == 1 and b.usage.tokens == 2100 + 1120 + 40
    assert b.spent.usd == pytest.approx((3220 * 1.5 + 40 * 7.5) / 1e6)
    await b.close()


async def test_the_conversation_goes_along_but_only_the_newest_pictures(g):
    b = await brain(g)
    sent = []
    for i in range(9):
        g.next(f'click {i} {i} "n{i}"\nlook\n')
        await all_of(b, f'RESULT: the line was carried out.\nREQUEST (typed): number {i}\nSCREEN: "w" (app) is in front.\nCONTROLS in front, with their centre (not complete):\nbutton "Save" 10 20\nbutton "Q" 30 40')
        c = g.asked[-1]["body"]["contents"]
        sent.append(sum("inlineData" in p for m in c for p in m["parts"]))
        assert len(c) == 2 * i + 1 and "inlineData" in c[-1]["parts"][0]
    assert sent == [1, 2, 3, 4, 2, 3, 4, 2, 3] and b.usage.pictures == 9        # dropped several at a time: the beginning stays the same in between
    old, answer = c[0]["parts"][-1]["text"], c[1]["parts"][0]["text"]
    assert "number 0" in old and "CONTROLS" not in old and "older picture" in old and 'button "Save"' in c[-1]["parts"][-1]["text"]
    assert answer == 'click 0 0 "n0"\nlook\n'                                   # as it wrote it, on its own grid
    a, z = g.asked[-2]["body"]["contents"], g.asked[-1]["body"]["contents"]
    assert z[:len(a)] == a                                                      # otherwise the cache would be of no use
    await b.close()


async def test_thoughts_are_not_passed_on(g):
    b = await brain(g, "careful")
    thought = {"candidates": [{"content": {"parts": [{"text": "The person wants…\nclick 1 1", "thought": True}, {"text": "look\n"}], "role": "model"}}]}
    g.next(Answer([thought], usage={"candidatesTokenCount": 2, "thoughtsTokenCount": 500, "cachedContentTokenCount": 2000}))
    assert await all_of(b) == "look\n"
    assert g.asked[0]["body"]["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "MEDIUM"}
    assert b.spent.written == 502 and b.spent.cached == 2000 and b.spent.read == 1220
    await b.close()


@pytest.mark.parametrize("end", [b"\n\n", b"\r\n\r\n", b"\r\r"])
@pytest.mark.parametrize("cut", [0, 1, 3, 50])
async def test_bytes_torn_apart_anywhere(g, end, cut):
    b = await brain(g)
    text = 'type "สวัสดีครับ \u0085 น้ำใจ 😀"\nclick 450 120 "ส่ง"\ndone "เรียบร้อยครับ"\n'
    g.next(Answer([text[:9], text[9:30], text[30:]], end=end, cut=cut))
    assert (await all_of(b)).replace("  ", " ") == text.replace("450 120", "655 98")
    await b.close()


async def test_places_beyond_the_grid_are_never_clicked_and_mentioned_next_time(g):
    b = await brain(g)
    g.next('click 1210 180 "ตอบกลับ"\n')
    assert "click 1762 147" in await all_of(b)      # outside of the picture, where the driver refuses it
    await all_of(b, "RESULT: the line was carried out.")
    assert "not on the grid" in g.asked[1]["body"]["contents"][-1]["parts"][-1]["text"]
    await all_of(b, "RESULT: the line was carried out.")
    assert "not on the grid" not in g.asked[2]["body"]["contents"][-1]["parts"][-1]["text"]
    await b.close()


# ---------------------------------------------------------------- stopping


async def test_a_stop_ends_the_answer_at_once_and_the_next_question_works(g):
    b = await brain(g)
    g.next(Answer(["look\n"] * 200, pause=0.02))
    got = []

    async def read():
        async for p in b.ask("one", [JPEG]):
            got.append(p)

    t = asyncio.create_task(read())
    await asyncio.sleep(0.15)
    since = time.monotonic()
    await b.interrupt()
    await t                                             # no error
    assert time.monotonic() - since < 0.05 * SLOW and 2 < len(got) < 20
    await asyncio.sleep(0.1)
    assert g.hung_up == 1                               # the other side has noticed: nothing more is written, nothing more is billed
    g.next("done\n")
    assert await all_of(b, "two") == "done\n"
    c = g.asked[-1]["body"]["contents"]
    assert c[0]["parts"][-1]["text"] == "one" and c[1]["parts"][0]["text"].startswith("look\n") and c[2]["parts"][-1]["text"] == "two"
    await b.interrupt()                                 # nothing to stop: nothing happens
    await b.close()


async def test_a_stop_before_the_first_word_leaves_no_trace(g):
    b = await brain(g)
    g.next(Answer(["look\n"], first=5))
    t = asyncio.create_task(all_of(b, "never read"))
    await asyncio.sleep(0.1)
    await b.interrupt()
    assert await t == ""
    g.next("done\n")
    assert await all_of(b, "two") == "done\n"
    assert len(g.asked[-1]["body"]["contents"]) == 1    # the program says everything again that has not been heard
    await b.close()


async def test_whoever_goes_away_ends_the_answer(g):
    b = await brain(g)
    g.next(Answer(["look\n"] * 200, pause=0.02))
    t = asyncio.create_task(all_of(b))
    await asyncio.sleep(0.12)
    t.cancel()
    await asyncio.sleep(0.12)
    assert t.cancelled() and g.hung_up == 1 and b._turn is None and b.healthy
    await b.close()


async def test_a_new_question_overtakes_a_running_answer(g):
    b = await brain(g)
    g.next(Answer(["look\n"] * 200, pause=0.02), "done\n")
    t = asyncio.create_task(all_of(b, "one"))
    await asyncio.sleep(0.12)
    assert await all_of(b, "two") == "done\n"
    assert set((await t).split()) == {"look"}
    await b.close()


async def test_closing_wakes_whoever_waits(g):
    b = await brain(g)
    g.next(Answer(["look\n"], first=5))
    t = asyncio.create_task(all_of(b))
    await asyncio.sleep(0.05)
    await b.close()
    assert await asyncio.wait_for(t, 1) == "" and not b.healthy
    with pytest.raises(GeminiError):
        await all_of(b)


async def test_the_line_is_open_before_the_question_and_again_after_a_stop(g):
    b = await brain(g)
    assert g.lines == 1 and g.looked == ["gemini-helium"] and not g.asked       # looked up, which costs nothing, instead of asked
    await all_of(b)
    assert g.lines == 1
    g.next(Answer(["look\n"] * 50, pause=0.02))
    t = asyncio.create_task(all_of(b))
    await asyncio.sleep(0.08)
    await b.interrupt()
    await t
    await asyncio.sleep(0.1)
    assert g.lines == 2                                 # opened in the meantime
    await all_of(b)
    assert g.lines == 2
    await b.close()


# ---------------------------------------------------------------- what can go wrong


@pytest.mark.parametrize("answer,code,reason", [
    (BAD_KEY, "bad_key", "key_invalid"),
    (BAD_NEW_KEY, "bad_key", "key_new"),
    (error(401, "UNAUTHENTICATED", "Request had invalid authentication credentials."), "bad_key", "key_new"),
    (error(403, "PERMISSION_DENIED", "Your API key was reported as leaked. Please use another API key."), "bad_key", "key_blocked"),
    (error(403, "PERMISSION_DENIED", "Project 123456789012 must be verified before it can use the Gemini API Free tier. Verify the project at https://aistudio.google.com/verify?project=123456789012",
           [{"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": "FREE_TIER_VERIFICATION_REQUIRED"}]), "bad_key", "verify"),
    (error(403, "PERMISSION_DENIED", "Your project has been denied access."), "bad_key", "no_access"),
    (error(400, "FAILED_PRECONDITION", "User location is not supported for the API use."), "refused", "region"),
    (error(400, "FAILED_PRECONDITION", "Gemini API free tier is not available in your country. Please enable billing on your project in Google AI Studio."), "limit", "paid_only"),
    (error(402, "RESOURCE_EXHAUSTED", "Your Prepay credit balance is depleted."), "limit", "no_credit"),
    (error(400, "INVALID_ARGUMENT", "The input token count (1200000) exceeds the maximum number of tokens allowed (1048576)."), "too_long", "too_long"),
    (error(400, "INVALID_ARGUMENT", "Invalid JSON payload received."), "unknown", "asked_wrong"),
    (quota(False, 5, "41s"), "limit", "per_minute"),
    (error(429, "RESOURCE_EXHAUSTED", "You have exceeded the spend-based rate limit."), "limit", "spending"),
    (error(429, "RESOURCE_EXHAUSTED", "Your project has exceeded its monthly spending cap. Please go to AI Studio at https://ai.studio/spend to manage your project spend cap."), "limit", "spend_cap"),
    (Answer(status=502, body="<html><title>Bad Gateway</title></html>"), "overloaded", "busy"),
    (Answer([{"promptFeedback": {"blockReason": "PROHIBITED_CONTENT"}}], finish="STOP"), "refused", "blocked"),
    (Answer([], finish="SAFETY"), "refused", "blocked"),
    (Answer([], finish="MAX_TOKENS"), "unknown", "cut"),
])
async def test_every_error_says_what_it_is(g, answer, code, reason):
    b = await brain(g)
    g.next(answer, answer, answer)
    with pytest.raises(GeminiError) as e:
        await all_of(b)
    assert (e.value.code, e.value.reason) == (code, reason) and KEY not in str(e.value) and KEY not in repr(b)
    assert b.healthy                                    # nothing in it can break: the next question may well succeed
    g.answers.clear()
    assert await all_of(b) == "done\n"
    await b.close()


async def test_a_limit_says_until_when(g):
    b = await brain(g, Profile("gemini-helium", "minimal"))
    g.next(quota(True, 20, "26099s", in_list=True))
    with pytest.raises(GeminiError) as e:
        await all_of(b)
    assert e.value.code == "limit" and e.value.reason == "per_day" and e.value.quota == 20 and b.free is True
    assert abs(e.value.resets_at - time.time() - 26099) < 3
    assert explain(429, quota(True, 20, None).body, now=1766750000).resets_at == pacific_midnight(1766750000)
    assert explain(429, quota(True, 20, "34s").body, now=1766750000).resets_at == pacific_midnight(1766750000), "in half a minute the day is not over"
    await b.close()


async def test_used_up_for_today_the_other_model_goes_on(g):
    told = []
    b = await brain(g, free=True, on_switch=lambda *a: told.append(a))
    g.next(quota(True, 20, "26099s"), "look\n", "done\n")
    assert await all_of(b) == "look\n" and await all_of(b, "two") == "done\n"
    assert [q["model"] for q in g.asked] == ["gemini-helium", "gemini-3.5-flash-lite", "gemini-3.5-flash-lite"]
    assert told == [("gemini-helium", "gemini-3.5-flash-lite", "per_day")] and b.model == "gemini-3.5-flash-lite"
    await b.close()


async def test_a_model_only_for_those_who_pay(g):
    b = await brain(g, Profile("gemini-4-neon", "low", "gemini-helium"))
    g.next(quota(True, 0, None, model="gemini-4-neon"), "done\n")
    assert await all_of(b) == "done\n" and b.model == "gemini-helium" and b.free
    await b.close()


async def test_overloaded_the_other_model_answers_only_this_question(g):
    told = []
    b = await brain(g, on_switch=lambda *a: told.append(a))
    g.next(BUSY, "look\n", "done\n")
    assert await all_of(b) == "look\n" and await all_of(b, "two") == "done\n"
    assert [q["model"] for q in g.asked] == ["gemini-helium", "gemini-3.5-flash-lite", "gemini-helium"] and told[0][2] == "busy"
    assert b.spent.calls == 3 and len(g.asked[-1]["body"]["contents"]) == 3
    g.next(BUSY, BUSY, "never\n")
    since = time.monotonic()
    with pytest.raises(GeminiError) as e:
        await all_of(b, "three")
    assert e.value.code == "overloaded" and time.monotonic() - since < 1 and len(g.answers) == 1       # nobody waits in front of a bar for long
    await b.close()


async def test_a_level_that_the_other_model_does_not_know(g):
    b = await brain(g, Profile("gemini-helium", "minimal", "gemini-4-hydrogen"))
    g.next(BUSY, "done\n")
    assert await all_of(b) == "done\n"
    assert g.asked[1]["body"]["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "LOW"}
    await b.close()


async def test_a_limit_that_ends_in_a_moment_is_waited_for(g):
    b = await brain(g)
    g.next(quota(False, 5, "0.4s"), "done\n")
    since = time.monotonic()
    assert await all_of(b) == "done\n" and 0.3 < time.monotonic() - since < 1.5
    await b.close()


async def test_a_function_call_that_nobody_wanted(g):
    b = await brain(g)
    g.next(Answer([], finish="MALFORMED_FUNCTION_CALL"), "done\n")
    assert await all_of(b) == "done\n"
    g.next(Answer([], finish="UNEXPECTED_TOOL_CALL"), Answer([], finish="MALFORMED_FUNCTION_CALL"))
    with pytest.raises(GeminiError) as e:
        await all_of(b)
    assert e.value.reason == "odd_answer"
    await b.close()


@pytest.mark.parametrize("answer,code,reason", [
    (Answer(['click 500 500 "A"\nclick 62'], finish=None), "network", "broke_off"),
    (Answer(['click 500 500 "A"\nclick 62'], bare=error(503, "UNAVAILABLE", "The service is currently unavailable.").body), "overloaded", "busy"),
    (Answer(['click 500 500 "A"\nclick 62'], bare=error(500, "INTERNAL", "Internal { error", in_list=True).body), "overloaded", "internal"),
    (Answer(['click 500 500 "A"\nclick 62'], finish="PROHIBITED_CONTENT"), "refused", "blocked"),
    (Answer(['click 500 500 "A"\nclick 62'], finish="MAX_TOKENS"), "overloaded", "cut"),
])
async def test_an_answer_that_breaks_off_never_leaves_half_a_line_to_carry_out(g, answer, code, reason):
    b = await brain(g)
    g.next(answer, "never\n")
    got = []
    with pytest.raises(GeminiError) as e:
        async for p in b.ask("one", [JPEG]):
            got.append(p)
    assert (e.value.code, e.value.reason) == (code, reason)
    assert "".join(got) == 'click 728 410 "A"\n' and len(g.asked) == 1          # what was heard has been carried out: no second try
    g.answers.clear()
    if reason == "blocked":
        assert not b.healthy                            # what was refused would go along with every question that follows: Mind has to begin anew
    else:
        await all_of(b, "two")
        assert len(g.asked[-1]["body"]["contents"]) == 3
    await b.close()


async def test_an_old_line_that_the_other_side_has_closed(g):
    b = await brain(g)
    g.slam = 1                                          # Google hangs up idle lines; now and then just when we begin to speak
    assert await all_of(b) == "done\n" and len(g.asked) == 1
    g.slam = 2
    with pytest.raises(GeminiError) as e:
        await all_of(b)
    assert (e.value.code, e.value.reason) == ("network", "line")
    await b.close()


# ---------------------------------------------------------------- the beginning


@pytest.mark.parametrize("answer,code,reason", [(BAD_KEY, "bad_key", "key_invalid"), (BAD_NEW_KEY, "bad_key", "key_new")])
async def test_a_bad_key_is_said_when_the_program_starts(g, answer, code, reason):
    g.look_up = answer
    b = GeminiBrain("s", KEY, SIZE, base=g.base)
    with pytest.raises(GeminiError) as e:
        await b.start()
    assert (e.value.code, e.value.reason) == (code, reason) and not b.healthy
    with pytest.raises(GeminiError):
        await check_key(KEY, base=g.base)


async def test_without_a_line():
    b = GeminiBrain("s", KEY, SIZE, base="http://127.0.0.1:9/v1")
    with pytest.raises(GeminiError) as e:
        await b.start()
    assert e.value.code == "network"
    async with Fake() as g:
        b = await brain(g)
    with pytest.raises(GeminiError) as e:                # it went away later
        await all_of(b)
    assert e.value.code == "network"
    await b.close()


async def test_a_model_that_is_gone(g):
    g.gone.add("gemini-helium")
    told = []
    b = await brain(g, on_switch=lambda *a: told.append(a))
    assert await all_of(b) == "done\n" and b.model == "gemini-3.5-flash-lite" and told[0][2] == "model_gone"
    await b.close()
    g.gone.add("gemini-3.5-flash-lite")
    with pytest.raises(GeminiError) as e:
        await brain(g)
    assert e.value.reason == "model_gone"


async def test_what_a_key_offers_and_whether_it_is_free(g):
    assert await check_key(f" {KEY}\n", base=g.base) == ["gemini-helium", "gemini-4-hydrogen", "gemini-4-neon", "gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]
    b = await brain(g)
    g.next(quota(True, 0, None, model="gemini-4-neon"))
    assert await b.is_free() is True
    g.next("ok")
    assert await b.is_free() is False
    await b.close()
    b = await brain(g)
    g.next(BUSY)
    assert await b.is_free() is None                    # no telling: better ask the person
    await b.close()


# ---------------------------------------------------------------- counting


async def test_the_person_hears_before_the_free_requests_run_out(g):
    heard = []
    b = await brain(g, free=True, on_usage=lambda u: heard.append((round(u.used, 2), u.warning)))
    for _ in range(17):
        await all_of(b)
    assert heard[0] == (0.05, False) and heard[14] == (0.75, False) and heard[15] == (0.8, True)
    other = await brain(g, free=True)                   # the spare session of the same key shares the count
    await all_of(other)
    assert other.usage.used == 0.9 and other.usage.limit == "per_day" and other.usage.resets_at > time.time()
    await b.close()
    await other.close()


def test_midnight_in_california_without_time_zone_files():
    try:
        zone, rnd = ZoneInfo("America/Los_Angeles"), random.Random(1)
    except ZoneInfoNotFoundError:
        pytest.skip("this computer has none, and that is why we count for ourselves")
    for _ in range(4000):
        now = rnd.uniform(1735689600, 1893456000)       # 2025 to 2029
        m = pacific_midnight(now)
        there = datetime.fromtimestamp(m, zone)
        assert 0 < m - now <= 25 * 3600 and (there.hour, there.minute) in ((0, 0),) or abs((there.hour * 60 + there.minute + 720) % 1440 - 720) == 60, there
    assert datetime.fromtimestamp(pacific_midnight(datetime(2026, 12, 26, 5, tzinfo=timezone.utc).timestamp()), ZoneInfo("Asia/Bangkok")).hour == 15
    assert datetime.fromtimestamp(pacific_midnight(datetime(2026, 7, 1, 5, tzinfo=timezone.utc).timestamp()), ZoneInfo("Asia/Bangkok")).hour == 14
