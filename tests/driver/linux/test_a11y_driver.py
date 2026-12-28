"""The whole way, as the core sees it: through the driver process, in the pixels of the picture."""
import asyncio
import sys
import time

import pytest

from khubin.wire import Child, WireError

from . import a11y_kit as kit
from .a11y_kit import middle

pytestmark = pytest.mark.desk


def test_elements_points_focus_and_programs():
    b = kit.on(2).fresh()
    b.show("GTK 4 widgets", "/usr/bin/python3", kit.HERE / "a11y_window.py", 4)

    async def go():
        driver = Child("driver", b.desk.command([sys.executable, "-m", "khubin.driver"], kit.ENV))
        await driver.start()
        try:
            hello = await driver.call("hello", timeout=30)
            assert hello["a11y"]

            async def look_for(*names):
                """The next picture whose list has these. On a very busy computer the first list may be short."""
                until = time.monotonic() + 10
                while True:
                    look = await driver.call("look", timeout=20)
                    if set(names) <= {e["name"] for e in look["elements"]}:
                        return look
                    assert time.monotonic() < until, look["elements"]
                    await asyncio.sleep(0.3)
            look = await look_for("Name", "Bold", "ส่งเลย", "Row two", "Secret word")
            by_name = {e["name"]: e for e in look["elements"]}
            assert look["active"]["title"] == "GTK 4 widgets" and look["k"] > 2
            on_screen = {i["name"]: i for i in b.items("GTK 4 widgets")}
            for name in ("Name", "Bold", "ส่งเลย", "Row two"):
                (x, y), (sx, sy) = middle(by_name[name]), middle(on_screen[name])
                assert abs(x * look["k"] - sx) < 4 and abs(y * look["k"] - sy) < 4
                there = await driver.call("point", frame=look["frame"], x=round(x), y=round(y))
                assert there["name"] == name and there["app"] == "python3", there
            secret = await driver.call("point", frame=look["frame"], x=round(middle(by_name["Secret word"])[0]), y=round(middle(by_name["Secret word"])[1]))
            assert secret["password"] and secret["role"] == "password field"
            now = await driver.call("focused")
            assert (now["name"], now["editable"], now["password"], now["window"]) == ("Name", True, False, "GTK 4 widgets")
            assert (await driver.call("apps", query="เครื่องคิดเลข", limit=2))["apps"][0]["id"] == "org.gnome.Calculator"

            async def act(verb, text):
                return await driver.call("act", gen=1, frame=None, a={"verb": verb, "text": text}, timeout=20)
            await act("open", "เครื่องคิดเลข")
            await driver.call("settle", gen=1, after="open", final=True, timeout=20)
            assert (await look_for("7"))["active"]["title"] == "Calculator"
            for verb, text, code in (("open", "รายงาน", "no_app"), ("open", "youtube", "no_app"), ("url", "file:///etc/passwd", "bad"), ("url", "javascript:alert(1)", "bad")):
                with pytest.raises(WireError) as e:
                    await act(verb, text)
                assert e.value.code == code, (text, e.value.code)
        finally:
            await driver.stop(4)
    asyncio.run(go())
