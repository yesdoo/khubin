"""The 35 security checks of the prototype that need no browser, against the real server. The other 14 are in
test_remote_pages.py. The names are the prototype's, so that the two lists can be compared."""
import asyncio
import json
import time

import aiohttp
import pytest

from tests.remote_pages.kit import FakeHub, Phone, page_server, paired, until

ANOTHER_PORT = "http://localhost:4201"


async def get(remote, path="/", **headers):
    async with aiohttp.ClientSession() as s:
        async with s.get(f"http://127.0.0.1:{remote.port}{path}", headers={"Host": f"localhost:{remote.port}", **headers}) as r:
            return r.status, r.headers, await r.read()


async def ask(hub, remote, n=1, **more):
    """Let the core ask for a confirmation, the way it does: once for the bar, once for everybody."""
    card = {"id": f"c{n}", "title": "Delete it?", "detail": "3 files in ~/test", "kind": "delete"} | more
    hub.card = {"card": "confirm", **card}
    remote.event("confirm", **{"seconds": None, "offer_all": False}, **card) if not more else remote.event("confirm", **card)
    remote.event("confirm", **card)
    return card


# ---------------------------------------------------------------- every request

@pytest.mark.parametrize("name, headers, status", [
    ("foreign Host is refused (DNS rebinding)", {"Host": "evil.example:{port}"}, 421),
    ("raw IP as Host is refused", {"Host": "127.0.0.1:{port}"}, 421),
    ("Funnel-marked request is refused", {"Tailscale-Funnel-Request": "?1"}, 403),
])
async def test_request(name, headers, status):
    async with page_server() as r:
        assert (await get(r, **{k: v.format(port=r.port) for k, v in headers.items()}))[0] == status
        assert (await get(r))[0] == 200


@pytest.mark.parametrize("name, path, origin", [
    ("foreign site", "/ws", "https://evil.example"),
    ("same host, other port", "/ws", ANOTHER_PORT),
    ('"null" origin', "/ws", "null"),
    ("look-alike host", "/ws", "http://localhost:{port}.evil.example"),
    ("token in URL", "/ws?token=x", "http://localhost:{port}"),
    ("no Origin", "/ws", None),
])
async def test_websocket_refused(name, path, origin):
    async with page_server() as r:
        assert await Phone(r).open(path, Origin=origin and origin.format(port=r.port)) == 403


async def test_security_headers_present_no_hsts_no_cookie_no_cors():
    async with page_server() as r:
        for path in ("/", "/app.js", "/nothing-here", "/alive"):
            _, h, _ = await get(r, path)
            assert "frame-ancestors 'none'" in h["Content-Security-Policy"] and "unsafe" not in h["Content-Security-Policy"]
            assert h["X-Content-Type-Options"] == "nosniff" and h["Referrer-Policy"] == "no-referrer"
            assert not {"Strict-Transport-Security", "Set-Cookie", "Access-Control-Allow-Origin", "Server"} & set(h)


# ---------------------------------------------------------------- signing in

async def test_command_before_sign_in_closes():
    hub = FakeHub()
    async with page_server(hub) as r:
        p = Phone(r)
        await p.open()
        await p.send("submit", text="rm")
        assert await p.end() == 4401 and not hub.all("submit")


async def test_silent_socket_closed_after_3_s():
    async with page_server() as r:
        p, t = Phone(r), time.monotonic()
        await p.open()
        assert await p.end() == 4401 and 2.5 < time.monotonic() - t < 4.5


async def test_lines_that_say_nothing_keep_nobody_out():
    """Another device of the owner's opens lines without end and never signs in."""
    async with page_server(strangers_all=20) as r:
        phone = await paired(r, **{"X-Forwarded-For": "100.64.0.7"})
        silent = [Phone(r, **{"X-Forwarded-For": "100.64.0.66"}) for _ in range(30)]
        for s in silent:
            assert await s.open() == 101
        await until(lambda: sum(s.closed is not None for s in silent) == 22, 1)
        assert all(s.closed for s in silent[:22]), "the oldest have to go"
        for _ in range(5):
            assert await phone.sign_in() is None
        many = [Phone(r, **{"X-Forwarded-For": f"100.64.1.{n}"}) for n in range(20)]
        for m in many:
            assert await m.open() == 101
        assert await phone.sign_in() is None, "nor do lines from many addresses"
        await until(lambda: not r._strangers._by, 5)
        for p in (*silent, *many):
            await p.leave()


async def test_a_phone_that_left_dead_lines_behind_gets_in():
    """From Wi-Fi to mobile data it keeps its Tailscale address, and the lines it had begun to open are still there."""
    async with page_server() as r:
        phone = await paired(r)
        dead = [Phone(r) for _ in range(8)]
        for d in dead:
            assert await d.open() == 101
        assert await phone.sign_in() is None
        for d in dead:
            await d.leave()


async def test_wrong_codes_in_the_name_of_a_phone_do_not_lock_it_out():
    async with page_server() as r:
        phone = await paired(r)
        for _ in range(10):
            assert await Phone(r).pair("WRONG") == 4401
        assert await Phone(r).pair("WRONG") == 4429
        assert await phone.sign_in() is None, "it has its key, and may have to stop something"


async def test_pairing_with_no_code_issued_refused():
    async with page_server() as r:
        assert await Phone(r).pair("") == 4401


async def test_pairing_with_right_code_works_and_only_once():
    async with page_server() as r:
        code = r.new_code()["code"]
        assert await Phone(r).pair(code) is None
        assert await Phone(r).pair(code) == 4401, "same code second time refused"


async def test_stored_key_signs_in_and_replayed_signature_refused():
    async with page_server() as r:
        p = await paired(r)
        assert await p.sign_in() is None
        old = p.sign(f"auth|{r.origin}|{p.id}|{p.nonce}")
        assert await p.sign_in(sig=old) == 4401


# ---------------------------------------------------------------- approvals

@pytest.fixture
async def asking():
    hub = FakeHub()
    async with page_server(hub, card_s=0.4) as r:
        p = await paired(r)
        await p.start()
        yield hub, r, p


async def test_unsigned_approval_counts_as_no(asking):
    hub, r, p = asking
    await ask(hub, r)
    await p.decide(await p.next("card"), sig=None)
    await until(lambda: hub.all("answer"))
    assert hub.all("answer") == [("c1", False, False)]


async def test_approval_of_different_content_counts_as_no(asking):
    hub, r, p = asking
    await ask(hub, r)
    await p.decide(await p.next("card"), mark="0" * 64)
    await until(lambda: hub.all("answer"))
    assert hub.all("answer") == [("c1", False, False)]


async def test_signed_approval_accepted_and_the_same_replayed_does_nothing(asking):
    hub, r, p = asking
    await ask(hub, r)
    card = await p.next("card")
    await p.decide(card)
    await p.decide(card)
    await p.send("beat")
    await p.next("beat")
    assert hub.all("answer") == [("c1", True, False)]
    r.event("close_card", id="c1")
    await p.decide(card)
    await p.send("beat")
    await p.next("beat")
    assert hub.all("answer") == [("c1", True, False)]


async def test_approval_signed_for_another_connection_counts_as_no(asking):
    hub, r, p = asking
    old = p.nonce
    assert await p.sign_in() is None
    await p.start()
    await ask(hub, r)
    await p.decide(await p.next("card"), nonce=old)
    await until(lambda: hub.all("answer"))
    assert hub.all("answer") == [("c1", False, False)]


async def test_late_approval_does_not_count(asking):
    hub, r, p = asking
    await ask(hub, r)
    card = await p.next("card")
    await asyncio.sleep(0.5)
    await p.decide(card)
    await p.send("beat")
    await p.next("beat")
    assert hub.all("answer") == [("c1", None, False)], "nobody answered in time, and a yes from later changes nothing"


# ---------------------------------------------------------------- one device at a time, and losing the right

async def test_second_device_takes_over_first_is_told():
    async with page_server() as r:
        first = await paired(r)
        second = Phone(r)
        assert await second.pair(r.new_code()["code"], "iPad (Safari)") is None
        assert await first.end() == 4409 and first.closed[0] == 4409
        assert r.connected == ["iPad (Safari)"]


async def test_revoke_drops_the_live_socket_at_once_and_the_key_cannot_return():
    async with page_server() as r:
        p = await paired(r)
        t = time.monotonic()
        r.revoke(p.id)
        assert await p.end() == 4403 and time.monotonic() - t < 0.5
        assert r.devices == [] and r.connected == []
        assert await p.sign_in() == 4401


# ---------------------------------------------------------------- limits

async def test_message_over_64_kb_closes():
    async with page_server() as r:
        p = await paired(r)
        await p.send("submit", text="x" * 70000)
        assert await p.end() == 1009


async def test_flood_closes():
    async with page_server() as r:
        p = await paired(r)
        with pytest.raises((ConnectionError, aiohttp.ClientError, AssertionError)):
            for _ in range(80):
                await p.send("submit", text="a")
            assert await p.end() != 4429
        assert await p.end() == 4429


async def test_broken_json_closes_server_lives():
    async with page_server() as r:
        p = await paired(r)
        for nonsense in ("[1", "[1]", '"x"', "{}", '{"t": 7}', "null", "[" * 50000):
            assert await p.sign_in() is None
            await p.ws.send_str(nonsense)
            assert await p.end() == 4400
        assert (await get(r))[0] == 200


async def test_right_code_dead_after_5_wrong_tries_and_address_blocked_after_10_failures():
    async with page_server() as r:
        code = r.new_code()["code"]
        for n in range(5):
            assert await Phone(r).pair(f"WRONG{n}") == 4401
        assert await Phone(r).pair(code) == 4401, "the right code must be dead now"
        for _ in range(4):
            assert await Phone(r).pair("WRONG") == 4401
        assert await Phone(r).pair(r.new_code()["code"]) == 4429, "this address must be blocked now"
        other = Phone(r, **{"X-Forwarded-For": "100.64.0.9"})
        assert await other.pair(r.new_code()["code"]) is None, "another address is not"


# ---------------------------------------------------------------- the owner

async def test_only_the_owner_is_admitted_and_still_needs_pairing():
    async with page_server(owner="owner@test") as r:
        me = {"Tailscale-User-Login": "owner@test"}
        assert (await get(r))[0] == 403, "missing owner header"
        assert (await get(r, **{"Tailscale-User-Login": "guest@test"}))[0] == 403, "other tailnet user"
        assert (await get(r, **me))[0] == 200
        assert await Phone(r).open() == 403
        assert await Phone(r, **me).pair("ABCDEFGH") == 4401


async def test_expired_code_refused():
    async with page_server(code_s=0.2) as r:
        code = r.new_code()["code"]
        await asyncio.sleep(0.3)
        assert await Phone(r).pair(code) == 4401


async def test_idle_lock_closes():
    async with page_server(idle_s=1) as r:
        p, t = await paired(r), time.monotonic()
        assert await p.end() == 4408 and 0.9 < time.monotonic() - t < 1.8


async def test_idle_clock_goes_on_when_the_line_breaks():
    async with page_server(idle_s=1.2) as r:
        p, t, refused = await paired(r), time.monotonic(), None
        while refused is None:
            await asyncio.sleep(0.3)
            refused = await p.sign_in()                         # nobody asked for it, the page came back by itself
            assert time.monotonic() - t < 3
        assert refused == 4408 and time.monotonic() - t > 1.2
        assert await p.sign_in(quiet=60) == 4408, "the page has not seen anybody either"
        assert await p.sign_in(quiet=0) is None, "now somebody asked for it"
        await p.send("here")
        await asyncio.sleep(0.6)
        assert await p.sign_in(quiet=60) is None, "we have heard of somebody who was there later than the page says"


async def test_page_that_comes_back_by_itself_does_not_take_over_from_the_device_in_use():
    """An iPad on the desk gets its Wi-Fi back while the person works from their Mac."""
    async with page_server() as r:
        ipad, mac = await paired(r), Phone(r)
        await ipad.leave()
        assert await mac.pair(r.new_code()["code"], "Mac (Safari)") is None
        assert await ipad.sign_in(quiet=300) == 4409 and r.connected == ["Mac (Safari)"]
        assert await ipad.sign_in(quiet=0) is None and await mac.end() == 4409, "but it does when somebody picks it up"
        await ipad.leave()
        await until(lambda: not r.connected)
        assert await mac.sign_in(quiet=300) is None, "nobody else is there"


async def test_nothing_personal_or_secret_in_what_the_server_says(caplog):
    caplog.set_level("DEBUG")
    async with page_server(owner="owner@test") as r:
        me = {"Tailscale-User-Login": "owner@test"}
        code = r.new_code()["code"]
        p = Phone(r, **me)
        await p.pair(code)
        await p.start()
        await p.send("submit", text="a very private request")
        await p.send("beat")
        await p.next("beat")
        status, headers, body = await get(r, **{"Tailscale-User-Login": "guest@test"})
        assert b"owner@test" not in body and "owner@test" not in json.dumps(dict(headers))
        await p.leave()
    for secret in ("owner@test", "guest@test", code, p.key, p.id, "private request"):
        assert secret not in caplog.text
