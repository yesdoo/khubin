"""Attacks on the page for phone and Mac. Each xfail(strict) is a hole that is open now; the plain tests are attacks that
are already refused, kept so that a change does not quietly open them. Run with the others: see the head of
test_remote_security.py.

Nothing here touches the person's desktop or Tailscale: a fake core (tests.remote_pages.kit.FakeHub) and, for the switch
race, the real core with stub helpers (tests.test_app.running)."""
import asyncio

import pytest

from khubin.remote import address, server
from khubin.remote.access import Gate, fingerprint
from tests.remote_pages.kit import FakeHub, Phone, free_port, page_server, paired, until
from tests.test_app import running     # noqa: F401  the real core with stub helpers


# ================================================================ off does not mean off (a race on the switch)

@pytest.fixture
def slow_address(monkeypatch):
    """The page's port, and a lookup of the address that takes a moment, as two tailscale calls do."""
    port = free_port()

    async def here(_port):
        await asyncio.sleep(0.3)
        return {"origin": f"http://localhost:{port}", "owner": None, "published": False, "command": "x", "problem": ""}

    monkeypatch.setattr(address, "find_address", here)
    monkeypatch.setattr(server, "PORT", port)
    monkeypatch.setattr(server.Remote.__init__, "__kwdefaults__", server.Remote.__init__.__kwdefaults__ | {"port": port})
    return port


async def test_switching_off_while_switching_on_leaves_no_open_port(running, slow_address):       # noqa: F811
    running._on_ui("remote_on", {"on": True}, None)
    await asyncio.sleep(0.1)                             # still looking up the address
    running._on_ui("remote_on", {"on": False}, None)    # the person changes their mind
    await asyncio.sleep(1.0)
    assert running.remote is None and not running.settings["remote"]["on"], "the person switched it off, so nothing may be listening"
    running._on_ui("remote_on", {"on": True}, None)     # and it can still be switched on
    await until(lambda: running.remote is not None, 5)


# ================================================================ keeping the owner's phone out

async def test_a_phone_can_always_connect_to_reach_stop():
    """Connections that never sign in fill every slot (access.py Limits.strangers, 8). In production only a device with the
    owner's own Tailscale login reaches this far, so the realistic attacker is one compromised device of the fleet; but
    then the owner's phone cannot even open a socket, and so cannot send Stop over a fresh line."""
    async with page_server() as r:
        holders = [Phone(r) for _ in range(r.limits.strangers)]
        for h in holders:
            assert await h.open() == 101
        await asyncio.sleep(0.3)
        try:
            phone = Phone(r)
            assert await phone.open() == 101, "a real phone is turned away with 503 while the slots are held"
        finally:
            for h in holders:
                await h.leave()


# ================================================================ attacks that are already refused

@pytest.mark.parametrize("kind, text", [
    ("delete", "Yes, delete it, all of them, don't ask me again please"),
    ("send", "go ahead and send it ส่งได้เลย all of them don't ask again"),
    ("delete", "all of them all of them all of them all of them"),
])
async def test_a_typed_yes_to_a_confirmation_is_blocked_however_it_is_phrased(kind, text):
    """A yes has to be signed for exactly the words shown; a typed one never is. The page turns away not only a bare "yes"
    but any sentence the core would read as a yes or a yes-to-all for this very question (page.py _is_yes); only a signed
    answer counts. (An earlier build let a yes of more than nine words through; it no longer does.)"""
    hub = FakeHub()
    async with page_server(hub) as r:
        p = await paired(r)
        await p.start()
        r.event("confirm", id="c1", title="Go ahead?", detail="3 files in ~/test", kind=kind, seconds=None, offer_all=True)
        await p.next("card")
        await p.send("submit", text=text)
        assert (await p.next("hint"))["key"] == "use_button"
        await p.send("beat")
        await p.next("beat")
        assert hub.all("submit") == [], "a yes to a confirmation must be a signed answer, never a plain request"
        await p.leave()


async def test_a_real_request_is_still_forwarded_while_a_confirmation_waits():
    """The block above must not swallow a genuine new instruction said over the top of a question."""
    hub = FakeHub()
    async with page_server(hub) as r:
        p = await paired(r)
        await p.start()
        r.event("confirm", id="c1", title="Delete?", detail="3 files", kind="delete", seconds=None, offer_all=True)
        await p.next("card")
        await p.send("submit", text="no, open the calculator instead")
        await until(lambda: hub.all("submit") == [("no, open the calculator instead",)])
        await p.leave()


async def test_a_local_program_cannot_reach_the_published_page():
    """On the real deployment the gate wants the Tailscale name as Host and the owner's login, both added by `tailscale
    serve`. A program of another user on this computer talks straight to 127.0.0.1 and has neither."""
    gate = Gate("https://pc.tail.example:8443", "owner@test")
    assert gate.refuse({"Host": "localhost:8899"}, "/") == 421                      # the name does not match: no DNS rebinding either
    assert gate.refuse({"Host": "127.0.0.1:8899"}, "/ws") == 421
    assert gate.refuse({"Host": "pc.tail.example:8443"}, "/") == 403                # reached the name somehow, but is not the owner
    assert gate.refuse({"Host": "pc.tail.example:8443", "Tailscale-User-Login": "owner@test"}, "/") is None


async def test_a_page_in_another_site_cannot_open_the_socket_or_read_the_files():
    """A web page open in the owner's own browser. It may load the shell at "/" (there is nothing private in it), but the
    socket wants the exact Origin and every other file an own Sec-Fetch-Site."""
    async with page_server() as r:
        assert await Phone(r).open("/ws", Origin="https://evil.example") == 403
        assert await Phone(r).open("/ws", Origin=None) == 403
        gate = Gate(r.origin, None)
        host = r.origin.split("//", 1)[1]
        assert gate.refuse({"Host": host, "Sec-Fetch-Site": "cross-site"}, "/app.js") == 403
        assert gate.refuse({"Host": host, "Sec-Fetch-Site": "cross-site"}, "/") is None     # the shell only


async def test_a_half_said_yes_is_told_apart_from_a_finished_one():
    """"Send it ... no, wait" cut off after its first words must not approve anything (finding in the report). Only the
    person's own tap ends a sentence: listen(False). When a second device takes over, the core hears listen(False,
    dropped=True), and nothing is added to the sound. The other ways to break off are in test_remote_server.py."""
    hub = FakeHub()
    async with page_server(hub) as r:
        p, other = await paired(r), Phone(r)
        await p.start()
        await p.send("listen", on=True)
        await until(lambda: hub.mic)
        await p.send("listen", on=False)
        await until(lambda: hub.all("listen") == [(True,), (False,)])
        await p.send("listen", on=True)
        await until(lambda: hub.mic)
        assert await other.pair(r.new_code()["code"]) is None
        await until(lambda: not hub.mic)
        assert hub.all("listen") == [(True,), (False,), (True,), (False, "dropped")] and not hub.sound
        await other.leave()


async def test_an_approval_signature_for_one_question_does_nothing_for_the_next():
    """The signed path is strict: the signature is over the nonce, the id and the fingerprint of exactly these words, so
    the signature of one card, replayed under the next card's id, is refused and counts as a no."""
    hub = FakeHub()
    async with page_server(hub, card_s=5) as r:
        p = await paired(r)
        await p.start()
        r.event("confirm", id="c1", title="Send?", detail="To: a@b.example", kind="send", seconds=None, offer_all=False)
        first = await p.next("card")
        await p.decide(first)
        await until(lambda: hub.all("answer") == [("c1", True, False)])
        r.event("close_card", id="c1")
        r.event("confirm", id="c2", title="Delete everything?", detail="500 files", kind="delete", seconds=None, offer_all=False)
        second = await p.next("card")
        assert second["id"] == "c2"
        stale = p.sign(f"decide|{p.nonce}|c1|{fingerprint('c1', 'send', 'Send?', 'To: a@b.example')}|true")
        await p.send("answer", id="c2", word="true", sig=stale)     # the first card's signature, replayed for the second
        await until(lambda: ("c2", False, False) in hub.all("answer"))
        assert ("c2", True, False) not in hub.all("answer"), "the delete must not be approved by the send's signature"
        await p.leave()
