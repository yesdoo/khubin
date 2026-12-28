"""The page behind something that behaves like `tailscale serve`, and what it does when it is opened while nobody answers."""
import asyncio
import time

import pytest

from tests.remote_pages.browser import browser, tab
from tests.remote_pages.kit import FakeHub, free_port, page_server, picture, tailscale, until

OWNER = {"Tailscale-User-Login": "owner@test"}
BOTH = pytest.mark.parametrize("name", ["chrome", "webkit"])


@BOTH
async def test_everything_works_through_tailscale(name):
    hub, port = FakeHub(), free_port()
    async with tailscale(port, **OWNER) as front, page_server(hub, port=port, origin=f"http://localhost:{front}", owner="owner@test") as r, browser(name) as b, tab(b, r) as t:
        await t.pair()
        r.frame(picture(1), (1920, 1080))
        await until(lambda: r.shot and r._page and r._page._film and not r._page._film._unpainted and r._page._film._n)
        await t.ask("hello")
        await until(lambda: hub.all("submit"))
        assert await t.page.evaluate("document.getElementById('film').width") == 1920


async def test_another_person_of_the_tailnet_sees_nothing():
    port = free_port()
    async with tailscale(port, **{"Tailscale-User-Login": "guest@test"}) as front, page_server(port=port, origin=f"http://localhost:{front}", owner="owner@test") as r, \
            browser("chrome") as b, tab(b, r) as t:
        answer = await t.page.goto(r.origin)
        assert answer.status == 403 and "Only the owner of this computer" in await answer.text()


async def kept(t):
    """Wait until the browser keeps the page."""
    await t.page.evaluate("navigator.serviceWorker.ready.then(() => 0)")
    await asyncio.sleep(0.3)


@BOTH
async def test_page_opens_while_khubin_is_closed_and_goes_on_when_it_is_back(name):
    hub, port = FakeHub(), free_port()
    async with tailscale(port, **OWNER) as front, page_server(hub, port=port, origin=f"http://localhost:{front}", owner="owner@test") as r, browser(name) as b, tab(b, r) as t:
        await t.pair()
        if not await t.page.evaluate("!!navigator.serviceWorker"):
            pytest.skip("this build has no service workers")
        await kept(t)
        await r.stop()
        started = time.monotonic()
        answer = await t.page.goto(r.origin)
        assert answer.status == 200, "not the 502 of tailscale"
        await t.shows("#now", "Khubin is closed", 6)
        assert time.monotonic() - started < 4
        await t.page.click("#stop")
        await t.shows("#note", "It stops as soon as the connection is back")
        await r.start()
        await t.shows("#now", "Ready", 15)
        await until(lambda: hub.all("stop"))


async def test_page_opens_while_the_computer_sleeps():
    async with page_server() as r, browser("chrome") as b, tab(b, r) as t:
        await t.pair()
        await kept(t)
        await r.stop()                              # without tailscale in between nobody answers at all
        await t.page.goto(r.origin)
        await t.shows("#now", "The computer does not answer", 8)
        await r.start()
        await t.shows("#now", "Ready", 15)


async def test_new_version_replaces_the_kept_one():
    async with page_server() as r, browser("chrome") as b, tab(b, r) as t:
        await t.pair()
        await kept(t)
        old = r._build
        assert await t.page.evaluate("caches.keys()") == [f"khubin-{old}"]
        r._build = "0123456789ab"
        r._page.end(1001)                           # the page comes back, sees that Khubin was updated and loads itself again
        await until(lambda: r.connected, 10)
        for _ in range(100):
            if await t.page.evaluate("document.documentElement.dataset.build + ' ' + '|'") == "0123456789ab |" and await t.page.evaluate("caches.keys()") == ["khubin-0123456789ab"]:
                break
            await asyncio.sleep(0.05)
        else:
            raise AssertionError("the old one is still there")
        await t.shows("#now", "Ready")
