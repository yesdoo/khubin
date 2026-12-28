"""One virtual desktop with one Chrome window, shared by all tests of this folder."""
import asyncio

import pytest_asyncio

from .rig import Page, Rig

shared = pytest_asyncio.fixture(scope="session", loop_scope="session")


@shared
async def rig():
    r = await Rig().start()
    yield r
    await r.stop()
    await asyncio.to_thread(r.desk.stop)


@shared
async def page(rig):
    p = Page()
    await rig.browser(p)
    return p
