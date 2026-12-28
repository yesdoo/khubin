"""What the page's server does beyond keeping strangers out: the live picture, the story, phones that vanish."""
import asyncio
import contextlib
import gzip
import io
import json
import sys
import time

import aiohttp
import numpy as np
import pytest
from PIL import Image

from khubin import host
from khubin.remote import address, video
from khubin.remote.access import Devices, Gate, Limits, PairingCode
from khubin.remote.page import Page
from khubin.remote.server import WEB, Remote
from khubin.remote.sound import HALF, PACKET, unpack, unpack_half
from khubin.remote.story import Story
from tests.remote_pages.kit import FakeHub, Phone, free_port, pack, page_server, paired, picture, until

HEAD = video.HEAD.size


async def get(remote, path, **headers):
    async with aiohttp.ClientSession(auto_decompress=False) as s:
        async with s.get(aiohttp.client.URL(f"http://127.0.0.1:{remote.port}{path}", encoded=True), headers={"Host": f"localhost:{remote.port}", **headers}) as r:
            return r.status, r.headers, await r.read()


def heads(phone):
    return [video.HEAD.unpack(p[:HEAD]) for p in phone.pictures]


# ---------------------------------------------------------------- files

async def test_only_the_files_of_the_page_can_be_asked_for():
    async with page_server() as r:
        for path in ("/../server.py", "/%2e%2e/server.py", "/..%2fserver.py", "//etc/passwd", "/v/x/../../server.py", "/v/", "/v/x/", "/index.html/", "/fonts", "/.", "/%00", "/app.js%00.css",
                     "/v/x/v/x/app.js", "/access.py"):
            assert (await get(r, path))[0] == 404, path
        assert (await get(r, "/"))[0] == 200


async def test_parts_of_the_page_may_be_kept_the_page_itself_not():
    async with page_server() as r:
        status, h, body = await get(r, "/")
        page = body.decode()
        assert h["Cache-Control"] == "no-store" and '<html lang="en" data-build="' in page
        build = page.split('data-build="')[1].split('"')[0]
        status, h, body = await get(r, f"/v/{build}/app.js", **{"Accept-Encoding": "gzip"})
        assert (status, h["Content-Type"]) == (200, "text/javascript; charset=utf-8") and "immutable" in h["Cache-Control"]
        assert gzip.decompress(body) == (WEB / "app.js").read_bytes() and len(body) * 2 < len(gzip.decompress(body))
        assert (await get(r, "/v/another/app.js"))[1]["Cache-Control"] == "no-store", "a page of another build must not keep ours"
        # everything that the page and its style sheets name exists
        for part in [*page.split('"/v/')[1:], *(f"{build}/" + u.split('"')[0] for f in WEB.glob("*.css") for u in f.read_text().split('url("')[1:])]:
            assert (await get(r, "/v/" + part.split('"')[0]))[0] == 200, part
        for icon in json.loads((WEB / "khubin.webmanifest").read_text())["icons"]:
            status, h, body = await get(r, icon["src"])
            assert status == 200 and h["Content-Type"] == icon["type"]
            if icon["type"] == "image/png":
                assert "x".join(map(str, Image.open(io.BytesIO(body)).size)) == icon["sizes"]


def test_the_page_loads_all_its_modules_at_once():
    page = (WEB / "index.html").read_text()
    modules = {f.name for f in WEB.glob("*.js")} - {"mic-worklet.js", "sw.js"}      # those two are not modules, and come later
    assert {x.split('"')[0] for x in page.split('modulepreload" href="/v/{build}/')[1:]} == modules


# ---------------------------------------------------------------- the picture

@pytest.mark.parametrize("kind", ["h264", "jpeg"])
async def test_at_most_two_pictures_are_on_their_way(kind):
    hub = FakeHub()
    async with page_server(hub) as r:
        p = await paired(r)
        await p.start(video=kind)
        assert hub.all("watch") == [(True, 10)]
        for n in range(6):
            r.frame(picture(n), (1920, 1080))
            await asyncio.sleep(0.25 if n == 0 else 0.08)
        assert len(p.pictures) == 2, "none is painted yet"
        first, second = heads(p)
        assert first[0] == (video.H264 if kind == "h264" else video.JPEG) and first[1] == 1 and first[4:] == (1920, 1080)
        await p.send("ack", n=first[2])
        await until(lambda: len(p.pictures) == 3)
        assert abs(heads(p)[2][3] - time.time() * 1000) < 1500, "and then comes the newest one, not the next in line"
        if kind == "jpeg":
            newest = Image.open(io.BytesIO(p.pictures[2][HEAD:])).convert("L")
            assert newest.tobytes() == Image.open(io.BytesIO(video._smaller(picture(5)))).convert("L").tobytes()


def nals(data):
    return [data[i + 3] & 31 for i in range(len(data) - 3) if data[i:i + 3] == b"\0\0\1"]


async def test_h264_begins_again_with_a_complete_picture_when_asked():
    async with page_server() as r:
        p = await paired(r)
        await p.start(video="h264")
        for n in range(4):
            r.frame(picture(n), (1920, 1080))
            await until(lambda: len(p.pictures) == n + 1)
            await p.send("ack", n=heads(p)[-1][2])
        assert [h[1] for h in heads(p)] == [1, 0, 0, 0]
        assert {7, 8, 5} <= set(nals(p.pictures[0][HEAD:])) and 5 not in nals(p.pictures[1][HEAD:])
        await p.send("key")
        await until(lambda: any(h[1] for h in heads(p)[4:]))
        assert {7, 8, 5} <= set(nals(next(x for x in p.pictures[4:] if video.HEAD.unpack(x[:HEAD])[1])[HEAD:]))


async def test_still_picture_gets_sharp_and_then_nothing_more_is_sent():
    async with page_server() as r:
        p = await paired(r)
        await p.start(video="h264")

        async def paint(seconds):
            end, seen = time.monotonic() + seconds, 0
            while time.monotonic() < end:
                for h in heads(p)[seen:]:
                    await p.send("ack", n=h[2])
                    seen += 1
                await asyncio.sleep(0.02)

        for n in range(8):
            r.frame(picture(n * 5), (1920, 1080))
            await paint(0.1)
        moved, still = len(p.pictures), 0
        while still != len(p.pictures):
            still = len(p.pictures)
            await paint(0.8)
        assert moved < still <= 8 + video.POLISH, "sent again a few times until it is sharp, and then a still screen costs nothing"


async def test_without_an_encoder_everything_works_with_jpeg(monkeypatch):
    monkeypatch.setattr(video, "av", None)
    async with page_server() as r:
        p = await paired(r)
        await p.start(video="h264")
        r.frame(picture(1), (1920, 1080))
        await until(lambda: p.pictures)
        assert heads(p)[0][0] == video.JPEG and Image.open(io.BytesIO(p.pictures[0][HEAD:])).size == (1920, 1080)


async def test_encoder_that_fails_is_replaced_and_tried_again_for_the_next_page(monkeypatch):
    shot = video.Shot(picture(1), (1920, 1080), 0)
    monkeypatch.setattr(video, "_ENCODERS", (("no_such_encoder", {}), ("libx264", {"tune": "zerolatency"})))
    e = video.Encoder()
    e.begin(h264=True)
    kind, key, data = await e.encode(shot, False)
    assert kind == e.kind == video.H264 and key and 7 in nals(data)
    monkeypatch.setattr(video, "_ENCODERS", (("no_such_encoder", {}),))
    e.rest()
    e.begin(h264=True)
    kind, key, data = await e.encode(shot, False)
    assert kind == video.JPEG and key and data[:2] == b"\xff\xd8"
    monkeypatch.setattr(video, "_ENCODERS", (("libx264", {"tune": "zerolatency"}),))
    e.begin(h264=True)
    assert (await e.encode(shot, False))[0] == video.H264
    e.begin(h264=False)
    assert (await e.encode(shot, False))[0] == video.JPEG
    e.close()


async def test_one_encoder_serves_all_pages_and_each_begins_with_a_complete_picture():
    async with page_server() as r:
        p = await paired(r)
        for n in range(3):
            if n:
                assert await p.sign_in() is None
            await p.start(video="h264")
            r.frame(picture(n), (1920, 1080))
            await until(lambda: p.pictures)
            assert heads(p)[0][1] == 1 and {7, 8, 5} <= set(nals(p.pictures[0][HEAD:])), "a new decoder has to understand it"
            codec = r._encoder._codec
            assert n == 0 or codec is before
            before = codec


async def test_broken_picture_is_skipped_and_another_size_starts_a_new_film():
    async with page_server() as r:
        p = await paired(r)
        await p.start(video="h264")
        r.frame(b"\xff\xd8 not a picture", (1920, 1080))
        await asyncio.sleep(0.2)
        r.frame(picture(1), (1920, 1080))
        await until(lambda: p.pictures)
        await p.send("ack", n=heads(p)[0][2])
        r.frame(picture(1, (1280, 801)), (1280, 801))
        await until(lambda: any(h[4:] == (1280, 801) for h in heads(p)))
        assert next(h for h in heads(p) if h[4:] == (1280, 801))[1] == 1


async def test_page_out_of_sight_gets_no_picture_and_its_question_waits():
    hub = FakeHub()
    async with page_server(hub, card_s=0.5) as r:
        p = await paired(r)
        await p.start()
        r.event("confirm", id="c1", title="Send?", detail="", kind="send", seconds=None, offer_all=False)
        await p.next("card")
        await p.send("hide")
        await until(lambda: hub.all("watch")[-1][0] is False)
        r.frame(picture(1), (1920, 1080))
        await asyncio.sleep(0.8)
        assert not p.pictures and not hub.all("answer"), "nobody looked at it, so the time does not run"
        await p.send("back")
        card = await p.next("card")
        assert hub.all("watch")[-1][0] is True and card["seconds"] == 0.5
        await p.decide(card)
        await until(lambda: hub.all("answer"))
        assert hub.all("answer") == [("c1", True, False)]


def test_more_pictures_while_a_lot_moves(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(video.time, "monotonic", lambda: now[0])
    pace = video.Pace()
    for _ in range(12):
        now[0] += 0.09
        pace.picture()
    assert pace.turn() and pace.fps == video.LIVELY
    now[0] += 2
    assert pace.turn() and pace.fps == video.CALM and not pace.turn()


async def test_driver_that_forgot_us_is_asked_again(monkeypatch):
    monkeypatch.setattr("khubin.remote.server.ASK_AGAIN", 0.3)
    hub = FakeHub()
    async with page_server(hub, sound_s=0.4) as r:
        p = await paired(r)
        await p.start()
        await until(lambda: len(hub.all("watch")) >= 3)
        assert all(on for on, _ in hub.all("watch"))


# ---------------------------------------------------------------- phones that vanish, and floods

async def test_phone_that_no_longer_answers_is_let_go():
    hub = FakeHub()
    async with page_server(hub, ping_s=0.3) as r:
        p = await paired(r)
        await p.start()
        await p.send("listen", on=True)
        await until(lambda: hub.mic)
        p.answers_pings = False
        hub.asked.clear()
        started = time.monotonic()
        await until(lambda: not r.connected, 6)
        assert 0.5 < time.monotonic() - started < 4.5
        assert hub.all("listen") == [(False, "dropped")] and hub.all("watch") == [(False, 10)] and hub.all("changed"), "microphone and picture end, and the bar is told"
        assert not hub.all("stop"), "what the person asked for goes on"


async def test_reason_for_the_end_arrives_even_while_the_page_is_sending():
    """Without it a page comes back at once, and takes control away from the device that has just got it. The browser throws
    it away when we hang up while it is sending, as it does right after signing in."""
    async with page_server() as r:
        p = await paired(r)
        for _ in range(25):
            assert await p.sign_in() is None
            busy = asyncio.create_task(chatter(p))
            r._page.end(4409, "x")
            assert await p.end() == 4409
            busy.cancel()


async def chatter(p):
    while not p.ws.closed:
        with contextlib.suppress(ConnectionError, aiohttp.ClientError):
            await p.send("here")
        await asyncio.sleep(0)


async def test_phone_that_does_not_say_goodbye_is_cut_off(monkeypatch):
    monkeypatch.setattr("khubin.remote.page.GOODBYE", 0.2)

    class Line(asyncio.Transport):
        cut = False

        def get_write_buffer_size(self):
            return 5000

        def abort(self):
            self.cut = True

    class Socket:
        async def close(self, **k):
            await asyncio.sleep(60)

    async with page_server() as r:
        page = Page(r, Socket(), line := Line(), {"id": "x", "name": "x"}, "nonce", time.monotonic())
        page.end(4403, "removed")
        await page.wait_closed(3)
        assert line.cut


async def test_stop_is_never_counted_and_comes_through_a_flood():
    hub = FakeHub()
    async with page_server(hub) as r:
        p = await paired(r)
        for _ in range(59):
            await p.send("here")
        for _ in range(200):
            await p.send("stop")
        await until(lambda: len(hub.all("stop")) == 200)
        assert r.connected
        started = time.monotonic()
        for _ in range(3000):
            await p.send("ack", n=1)
        await p.send("stop")
        await until(lambda: len(hub.all("stop")) == 201)
        assert time.monotonic() - started < 1


async def test_listening_without_sound_ends():
    hub = FakeHub()
    async with page_server(hub, sound_s=0.4) as r:
        p = await paired(r)
        await p.send("listen", on=True)
        for _ in range(30):
            await p.speak(bytes(640))
            await asyncio.sleep(0.02)
        assert hub.mic and len(hub.sound) == 30 * 640
        assert (await p.next("mic"))["why"] == "no_sound" and not hub.mic and hub.all("listen")[-1] == (False, "dropped")
        await p.speak(bytes(640))
        await p.send("beat")
        await p.next("beat")
        assert len(hub.sound) == 30 * 640, "sound that nobody asked for is not passed on"


@pytest.mark.parametrize("how", ["said", "broken off", "hidden", "gone", "another device", "stop", "removed", "locked"])
async def test_core_hears_whether_a_sentence_was_finished_or_broke_off(how):
    """"Send it ... no, wait" without its last words would be a yes."""
    hub = FakeHub()
    async with page_server(hub, idle_s=1 if how == "locked" else 600) as r:
        p, other = await paired(r), Phone(r)
        await p.start()
        await p.send("listen", on=True)
        await until(lambda: hub.mic)
        await p.speak(b"\1\1" * 3200)
        await until(lambda: len(hub.sound) == 6400)
        match how:
            case "said": await p.send("listen", on=False)
            case "broken off": await p.send("listen", on=False, dropped=True)
            case "hidden": await p.send("hide")
            case "gone": await p.leave()
            case "another device": assert await other.pair(r.new_code()["code"]) is None
            case "stop": await p.send("stop")
            case "removed": r.revoke(p.id)
        await until(lambda: not hub.mic)
        assert hub.all("listen") == [(True,), (False,) if how == "said" else (False, "dropped")]
        await other.leave()


async def test_every_message_with_sound_is_confirmed_and_nonsense_is_not_passed_on():
    hub = FakeHub()
    async with page_server(hub) as r:
        p = await paired(r)
        await p.send("listen", on=True)
        await until(lambda: hub.mic)
        for data in (b"\2" + bytes(PACKET), b"\2" + bytes(3 * PACKET), b"\2" + b"\x80" * PACKET, b"\3" + bytes(HALF), b"\3" + b"\xff" * 5 * HALF):
            await p.ws.send_bytes(data)
            await p.next("got")
        assert len(hub.sound) == 640 * 11
        for data in (b"\2" + bytes(PACKET - 1), b"\1" + bytes(PACKET), b"\2", b"\3", b"", b"\2" + bytes(60 * PACKET), b"\3" + bytes(PACKET), b"\3" + bytes(60 * HALF)):
            await p.ws.send_bytes(data)
            await p.next("got")
        assert len(hub.sound) == 640 * 11


def test_sound_survives_in_half_its_size():
    for loud in (10000, 300):
        x = (np.random.default_rng(3).standard_normal(16000) * loud / 5 + loud * np.sin(np.arange(16000) / 5)).astype("<i2")
        packed = pack(x.tobytes())
        y = np.frombuffer(unpack(packed), "<i2")
        assert len(packed) == len(x) == len(y)
        assert 10 * np.log10(np.mean(x.astype(float) ** 2) / np.mean((x.astype(float) - y) ** 2)) > 30
    assert not any(unpack(bytes(PACKET))), "and silence is silence"
    every = np.frombuffer(unpack(bytes(range(256))), "<i2")
    assert (every.min(), every.max()) == (-32767, 32767), "whatever a byte says, it is a loudness"


def test_sound_in_a_quarter_of_its_size():
    """How it is made is tested together with the page, see test_remote_voice.py."""
    silence, loudest = bytes(HALF), b"\xff\x7f\xff" + b"\x77" * 160
    assert not any(unpack_half(silence)) and unpack_half(b"") == b""
    assert unpack_half(loudest) == b"\xff\x7f" * 320, "it cannot get louder than loud"
    assert unpack_half(loudest + silence) == unpack_half(loudest) + unpack_half(silence), "every packet stands for itself"
    ramp = np.frombuffer(unpack_half(b"\0\0\x20" + b"\x11" * 160), "<i2")
    assert (np.diff(ramp) >= 0).all() and ramp[-1] > 500


async def test_core_that_fails_does_not_cost_the_line():
    hub = FakeHub()
    hub.broken = "submit"
    async with page_server(hub) as r:
        p = await paired(r)
        await p.start()
        await p.send("submit", text="x")
        assert (await p.next("hint"))["key"] == "trouble"
        await p.send("stop")
        await until(lambda: hub.all("stop"))


async def test_mistake_of_ours_gives_the_page_a_new_line_instead_of_a_dead_one(monkeypatch, caplog):
    async with page_server() as r:
        p = await paired(r)
        await p.start(video="jpeg")

        async def broken(*a):
            raise RuntimeError("a bug")

        monkeypatch.setattr(r._encoder, "encode", broken)
        r.frame(picture(1), (1920, 1080))
        assert await p.end() == 4500 and "page-film failed" in caplog.text
        assert await p.sign_in() is None


async def test_taken_port_is_reported():
    async with page_server() as r:
        with pytest.raises(OSError):
            await Remote(FakeHub(), origin=r.origin, owner=None, devices=[], port=r.port).start()
    assert (again := Remote(FakeHub(), origin="http://localhost:1", owner=None, devices=[], port=free_port())) and await again.start() is None
    await again.stop()


# ---------------------------------------------------------------- the story

async def test_what_a_page_missed_is_told_once():
    async with page_server() as r:
        p = await paired(r)
        await p.start()
        r.event("say", text="one")
        first = await p.next("story")
        assert first["items"] == [], "the answer to start"
        run = first["run"]
        n = (await p.next("story"))["items"][0]["n"]
        await p.leave()
        await until(lambda: not r.connected)
        r.event("say", text="two")
        assert await p.sign_in() is None
        await p.send("start", video="jpeg", run=run, since=n)
        m = await p.next("story")
        assert ([i["text"] for i in m["items"]], m["whole"], m["missed"]) == (["two"], False, True)
        assert await p.sign_in() is None
        await p.send("start", video="jpeg", run="another life", since=n)
        m = await p.next("story")
        assert [i["text"] for i in m["items"]] == ["one", "two"] and m["whole"]


def test_story_says_things_once_and_in_the_language_of_the_app():
    s = Story("th")
    assert s.event("state", {"state": "acting", "text": "a", "sub": "1"}) and not s.event("state", {"state": "acting", "text": "a"})
    assert s.event("say", {"text": "hello"}) and not s.event("say", {"text": "hello"})
    steps = [("click", "ส่ง", "คลิก ส่ง"), ("type", "a\nb", "พิมพ์ “a ⏎ b”"), ("url", "https://mail.google.com/mail/u/0", "ไปที่ mail.google.com"), ("key", "ctrl+t", "กด Ctrl+T")]
    for verb, label, words in steps:
        assert s.event("action", {"verb": verb, "label": label, "ok": True})[0]["items"][0]["text"] == words
    assert s.event("action", {"verb": "look"}) == [] and s.event("level", {"v": 1}) == [] and s.event("nonsense", {}) == []
    s.event("say", {"text": "All done"})
    assert s.event("task", {"result": "done", "text": "All done", "seconds": 2, "actions": 3})[0]["items"][0]["text"] == "", "the AI has just said so"
    broken = s.event("confirm", {"id": "c1", "title": "x\ud800", "detail": "y", "kind": "send"})
    assert json.dumps(broken).encode() and s.card.fingerprint, "half a character must not break anything"


async def test_pointer_is_a_share_of_the_picture_whatever_its_size():
    async with page_server() as r:
        p = await paired(r)
        await p.start()
        r.frame(picture(1), (1920, 1080))
        r.event("action", n=1, verb="click", label="x", x=728, y=819 // 4, ok=True, err="")     # the AI's picture is 1456 x 819
        m = await p.next("pointer")
        assert abs(m["x"] - 0.5) < 0.001 and abs(m["y"] - 0.25) < 0.001
        r.frame(picture(1, (1600, 1000)), (1600, 1000))                                         # of a 16:10 screen it sees 1310 x 819
        r.event("action", n=2, verb="click", label="x", x=655, y=819 // 2, ok=True, err="")
        m = await p.next("pointer")
        assert abs(m["x"] - 0.5) < 0.001 and abs(m["y"] - 0.5) < 0.001


async def test_guide_waits_for_a_word():
    hub = FakeHub()
    async with page_server(hub) as r:
        p = await paired(r)
        await p.start()
        r.event("guide", x=10, y=10, r=20, label="Click here")
        card = await p.next("card")
        assert (card["card"], card["title"]) == ("guide", "Click here")
        await p.send("resume")
        await until(lambda: hub.all("submit"))
        assert hub.all("submit") == [("continue",)] and not hub.all("resume")
        r.event("close_card", id="c7")                              # the core closes it with an id that the event did not have
        assert (await p.next("close"))["t"] == "close" and r.story.card is None


async def test_page_that_joins_in_the_middle_sees_the_open_question():
    hub = FakeHub()
    hub.state |= {"state": "confirm", "text": "Send?"}
    hub.card = {"card": "confirm", "id": "c5", "title": "Send?", "detail": "“Send” in Mail\nTo: a@b.example", "kind": "send", "seconds": None, "offer_all": False}
    async with page_server(hub) as r:
        p = await paired(r)
        await p.start()
        card = await p.next("card")
        assert card["detail"].endswith("To: a@b.example")
        await p.decide(card)
        await until(lambda: hub.all("answer"))
        assert hub.all("answer") == [("c5", True, False)]


async def test_countdown_runs_in_the_core_and_yes_still_needs_a_signature():
    hub = FakeHub()
    async with page_server(hub, card_s=0.2) as r:
        p = await paired(r)
        await p.start()
        r.event("confirm", id="c1", title="Send?", detail="x", kind="send", seconds=5, offer_all=False)
        card = await p.next("card")
        assert card["goes_ahead"] and 4.5 < card["seconds"] <= 5
        await asyncio.sleep(0.4)
        assert not hub.all("answer"), "our own limit does not say no to something that goes ahead"
        await p.decide(card, sig="AAAA")
        await until(lambda: hub.all("answer"))
        assert hub.all("answer") == [("c1", False, False)]


def confirm(remote, **more):
    remote.event("confirm", **{"id": "c1", "title": "Send?", "detail": "“Send” in Mail", "kind": "send", "seconds": None, "offer_all": False} | more)


async def test_countdown_that_was_called_off_waits_for_a_real_answer():
    """The core tells a question again, without its seconds, when the person has begun to say something."""
    hub = FakeHub()
    async with page_server(hub, card_s=0.4) as r:
        p = await paired(r)
        await p.start()
        confirm(r, seconds=5)
        first = await p.next("card")
        confirm(r, seconds=5)                                       # the bar was restarted and is told everything again
        confirm(r)
        again = await p.next("card")
        assert first["goes_ahead"] and not again["goes_ahead"] and again["seconds"] == 0.4
        assert {k: again[k] for k in ("id", "title", "detail", "kind", "all")} == {k: first[k] for k in ("id", "title", "detail", "kind", "all")}
        await p.send("beat")
        await p.next("beat")
        assert not any(m["t"] == "card" for m in p.got) and sum(len(m["items"]) for m in p.got if m["t"] == "story") == 1, "one question, told once"
        await p.decide(first)
        await until(lambda: hub.all("answer"))
        assert hub.all("answer") == [("c1", True, False)], "what was signed for the first is good for the second: the words are the same"
        confirm(r, seconds=5)
        confirm(r)
        await p.send("beat")
        await p.next("beat")
        assert not any(m["t"] == "card" for m in p.got), "it has been answered"
        r.event("close_card", id="c1")

        confirm(r, id="c2", seconds=5)
        confirm(r, id="c2")
        await until(lambda: len(hub.all("answer")) == 2, 2)
        assert hub.all("answer")[1] == ("c2", None, False), "and from then on silence is no yes"


async def test_page_that_joins_after_the_countdown_was_called_off():
    async with page_server(FakeHub()) as r:
        p = await paired(r)
        await p.start()
        confirm(r, seconds=5)
        confirm(r)
        r.hub.card = {"card": "confirm", "id": "c1", "title": "Send?", "detail": "“Send” in Mail", "kind": "send", "seconds": None, "offer_all": False}
        assert await p.sign_in() is None
        await p.start()
        card = await p.next("card")
        assert not card["goes_ahead"] and card["seconds"] == 60


async def test_core_hears_when_somebody_writes_and_when_a_question_can_be_seen():
    hub = FakeHub()
    async with page_server(hub) as r:
        p = await paired(r)
        await p.start()
        confirm(r, seconds=5)
        await p.next("card")
        await p.send("seen", id="c0")
        await p.send("seen", id="c1")
        await p.send("draft")
        await p.send("hide")
        await p.send("seen", id="c1")                               # by now it is not on the screen any more
        await p.send("beat")
        await p.next("beat")
        assert hub.all("shown") == [("c1",)] and hub.all("drafting") == [(True,)]
        await p.send("back")
        await p.decide(await p.next("card"))
        await until(lambda: hub.all("answer"))
        assert hub.all("answer") == [("c1", True, False)] and hub.all("drafting") == [(True,), (False,)], "and with the answer it is over"
        assert r.connected and not any(m["t"] == "hint" for m in p.got)


@pytest.mark.parametrize("kind, offer_all, text, is_yes", [
    ("send", False, "ครับ", True), ("send", False, "ส่งเลยครับ", True), ("send", False, "ok, go ahead!", True), ("send", False, "ลบเลย", False),
    ("delete", False, "ลบเลย", True), ("delete", False, "ลบทั้งหมดเลย ไม่ต้องถามแล้ว", False), ("delete", True, "ลบทั้งหมดเลย ไม่ต้องถามแล้ว", True),
    ("cancel", False, "ยกเลิกเลย", True), ("cancel", False, "ยกเลิก", False), ("pay", False, "ไม่", False), ("send", False, "แก้หัวข้อก่อน", False),
    ("long", False, "ได้เลย", False), ("long", False, "ทำต่อ", False),
])
async def test_typed_words_that_the_core_would_take_for_a_yes_are_held_back(kind, offer_all, text, is_yes):
    hub = FakeHub()
    async with page_server(hub) as r:
        p = await paired(r)
        await p.start()
        confirm(r, kind=kind, offer_all=offer_all)
        await p.send("submit", text=text, by="b1")
        await p.send("beat")
        await p.next("beat")
        assert hub.all("submit") == ([] if is_yes else [(text,)])
        assert [(m["key"], m["by"]) for m in p.got if m["t"] == "hint"] == ([("use_button", "b1")] if is_yes else [])


# ---------------------------------------------------------------- devices, codes, names

def test_devices_from_the_settings_file_are_checked():
    async def key():
        async with page_server() as r:
            return (await paired(r)).key
    good = asyncio.run(key())
    now = time.time()
    entry = {"id": "a", "name": "iPhone", "key": good, "paired_at": now, "seen_at": now}
    stored = [entry, entry | {"id": ""}, entry | {"key": "nonsense"}, entry | {"seen_at": None}, "text", None, entry | {"id": "old", "paired_at": 0, "seen_at": now - 31 * 86400}]
    d = Devices(stored, Limits())
    assert [x["id"] for x in d.list] == ["a"] and d.find("old") is None and d.find(None) is None
    assert d.add("iPhone", good)["name"] == "iPhone 2" and d.add("<b>x</b>", good)["name"] == "Browser" and d.add(None, good)["name"] == "Browser 2"


def test_code_is_short_lived_unambiguous_and_different_every_time():
    c = PairingCode(Limits())
    codes = {c.new()[0] for _ in range(200)}
    assert len(codes) == 200 and all(len(x) == 8 and not set(x) & set("ILOU01") for x in codes)
    assert not c.matches("") and not c.matches(None) and not c.matches("ก" * 8)


def test_login_with_other_letters_is_understood():
    gate = Gate("https://pc.tail.example:8443", "สมชาย@example.com")
    import email.header
    sent = {"Host": "pc.tail.example:8443", "Tailscale-User-Login": email.header.Header("สมชาย@example.com", "utf-8").encode()}
    assert gate.refuse(sent, "/") is None and gate.refuse(sent | {"Tailscale-User-Login": "=?x?q?broken"}, "/") == 403
    assert Gate("https://pc.tail.example:8443", None).refuse({"Host": "pc.tail.example:8443"}, "/") == 403, "nobody gets in as long as we do not know whose computer it is"


# ---------------------------------------------------------------- Tailscale

ME = {"BackendState": "Running", "CertDomains": ["pc.tail.example"], "Self": {"DNSName": "pc.tail.example.", "UserID": 7}, "User": {"7": {"LoginName": "me@example.com"}}}


def serve(port, to, funnel=False):
    return {"TCP": {str(port): {"HTTPS": True}}, "Web": {f"pc.tail.example:{port}": {"Handlers": {"/": {"Proxy": to}}}}} | ({"AllowFunnel": {f"pc.tail.example:{port}": True}} if funnel else {})


@pytest.mark.parametrize("status, config, origin, published, problem", [
    (None, {}, "http://localhost:8899", False, "no_tailscale"),
    ({"BackendState": "NeedsLogin"}, {}, "http://localhost:8899", False, "signed_out"),
    (ME, {}, "https://pc.tail.example:8443", False, ""),
    (ME, serve(8443, "http://127.0.0.1:8899"), "https://pc.tail.example:8443", True, ""),
    (ME, serve(443, "http://localhost:8899/"), "https://pc.tail.example", True, ""),
    (ME, serve(8443, "http://127.0.0.1:4200"), "https://pc.tail.example:8444", False, ""),      # another service: leave it alone
    (ME, {"Foreground": {"x": serve(8443, "http://127.0.0.1:8899")}}, "https://pc.tail.example:8443", True, ""),
    (ME, serve(8443, "http://127.0.0.1:8899", funnel=True), "https://pc.tail.example:8443", True, "public"),
    (ME | {"CertDomains": None}, {}, "https://pc.tail.example:8443", False, "no_https"),
    (ME | {"Self": ME["Self"] | {"Tags": ["tag:server"]}}, {}, "https://pc.tail.example:8443", False, "no_owner"),
])
def test_address_from_what_tailscale_says(status, config, origin, published, problem):
    a = address.read(status, config, 8899)
    assert (a["origin"], a["published"], a["problem"]) == (origin, published, problem)
    if origin.startswith("https"):
        port = origin.rsplit(":", 1)[1] if origin.count(":") == 2 else "443"
        assert a["command"] == f"{host.tailscale()[1]} serve --bg --https={port} http://127.0.0.1:8899"
        assert a["owner"] == (None if problem == "no_owner" else "me@example.com")


async def test_everything_personal_stays_out_of_the_log(caplog):
    caplog.set_level("DEBUG")
    async with page_server() as r:
        await Phone(r).pair("WRONG123")
        p = await paired(r)
        await p.start()
        r.event("say", text="something private")
        r.event("confirm", id="c1", title="t", detail="another secret", kind="send", seconds=None, offer_all=False)
        await p.decide(await p.next("card"), sig="AAAA")
        await p.next("hint")
    assert "private" not in caplog.text and "secret" not in caplog.text and "WRONG" not in caplog.text and p.id not in caplog.text


@pytest.mark.skipif(sys.platform == "win32", reason="a program made of a few lines of shell")
async def test_tailscale_of_a_mac_answers_a_khubin_that_was_opened_with_a_double_click(tmp_path, monkeypatch):
    """Its one program is app and command. It looks for the variables of a terminal, and without them it opens as the app."""
    t = tmp_path / "Tailscale"
    t.write_text("""#!/bin/sh
[ -n "$TAILSCALE_BE_CLI" ] || { echo "The Tailscale GUI"; exit 0; }
[ "$1" = serve ] && echo "{}" && exit
echo '{"BackendState": "Running", "CertDomains": ["a.b.ts.net"], "Self": {"DNSName": "a.b.ts.net.", "UserID": 1}, "User": {"1": {"LoginName": "me@example.com"}}}'
""")
    t.chmod(0o755)
    monkeypatch.setattr(address.host, "tailscale", lambda: (str(t), str(t)))
    monkeypatch.delenv("TAILSCALE_BE_CLI", raising=False)
    a = await address.find_address(8899)
    assert (a["problem"], a["owner"], a["origin"]) == ("", "me@example.com", "https://a.b.ts.net:8443")


@pytest.mark.skipif(sys.platform == "win32", reason="a program made of a few lines of shell")
async def test_a_tailscale_that_says_nothing_is_not_called_missing(tmp_path, monkeypatch):
    t = tmp_path / "Tailscale"
    t.write_text("#!/bin/sh\necho no\n")
    t.chmod(0o755)
    monkeypatch.setattr(address.host, "tailscale", lambda: (str(t), str(t)))
    assert (await address.find_address(8899))["problem"] == "no_answer"
    monkeypatch.setattr(address.host, "tailscale", lambda: ("", ""))
    assert (await address.find_address(8899))["problem"] == "no_tailscale"
