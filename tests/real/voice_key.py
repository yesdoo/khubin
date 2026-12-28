"""A program at home that wants a key: typed on the page, kept in the store of the system, found again after a new start, and gone after "Disconnect". An experiment.
   python -m tests.real.voice_key OUT"""
import asyncio
import json
import os
import subprocess
import sys
import threading
import time
import traceback

from tests.real import voice_page as V
from tests.ways.fake_hearing import StandIn

KEY = "home-key-0123456789"


def stored() -> str:
    """What the store of the system says about our names."""
    if V.MAC:
        r = subprocess.run("security dump-keychain 2>/dev/null | grep -iE 'speech http|khubin' | sort -u", shell=True, capture_output=True, text=True)
    else:
        r = subprocess.run(["cmdkey", "/list"], capture_output=True, text=True)
    return "\n".join(x.strip() for x in r.stdout.splitlines() if "speech" in x or "hubin" in x.lower())


class Locked(V.Played):
    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self.stand = asyncio.run_coroutine_threadsafe(StandIn("llamacpp", key=KEY, late=0.2).start(), self.loop).result(10)
        self.address = self.stand.address.split("/")[2]


def main() -> int:
    V.OUT.mkdir(parents=True, exist_ok=True)
    hands, there = V.OnAMac() if V.MAC else V.OnWindows(), Locked()
    p = V.Page(hands, "en")
    hands.start("en")
    try:
        hands.opens_the_settings(p.w("menu"), p.w("settings"))
        p.comes(p.w("sec_voice"), 20, kind="button")
        p.presses(p.w("sec_voice"))
        p.presses(p.w("hear_change"))
        p.presses(p.both(V.HEARERS[-1].name))
        p.comes("Address")
        hands.write(there.address)
        hands.key("enter")
        V.check("it wants a key", p.comes(f"{there.address} does not accept this key") or p.comes(f"There is no", 1) or p.comes(there.address, 1), [x for x in p.reads() if "key" in x.lower()])
        p.looks("wants-a-key")
        p.presses("", kind="field", beside="Key (leave")
        hands.write(KEY)
        hands.key("enter")
        V.check("connected with the key", p.comes(p.w("hear_is", there.address), 20), [x for x in p.reads() if "key" in x.lower()])
        p.looks("connected-with-a-key")
        print("STORE:", stored(), flush=True)
        V.check("the key is in the store of the system, and in no settings", "speech" in stored() and KEY not in json.dumps(hands.settings()))
        asked = len(there.stand.asked)
        hands.quit()
        time.sleep(1)
        settings = hands.settings()
        hands.start("en") if not V.MAC else None
        file = hands.home / "settings.json" if V.MAC else V.W.HOME / "config/settings.json"
        if V.MAC:
            V.M.run("open", V.M.APP)
            V.until(lambda: V.M.status().get("ready"), 60)
        else:                                           # start() has written fresh settings: put ours back and start once more
            hands.quit()
            file.write_text(json.dumps(settings), "utf-8")
            hands.khubin = V.W.Running()
            hands.khubin.ready()
        hands.opens_the_settings(p.w("menu"), p.w("settings"))
        p.comes(p.w("sec_voice"), 20, kind="button")
        p.presses(p.w("sec_voice"))
        V.check("after a new start it is still chosen", p.comes(p.w("hear_is", there.address), 10))
        p.presses(p.w("hear_change"))
        p.presses(p.both(V.HEARERS[0].name))
        V.until(lambda: hands.settings()["hearing"]["way"] == "own", 5)
        p.presses(p.w("hear_change"))
        p.looks("its-key-is-here-already")
        p.presses(p.both(V.HEARERS[-1].name))           # one click: its address and key are here
        V.check("one click is enough: the key comes from the store", V.until(lambda: hands.settings()["hearing"]["way"] == "other", 20) and len(there.stand.asked) > asked, len(there.stand.asked) - asked)
        p.looks("again")
        p.presses(p.w("hear_change"))
        p.presses(p.w("ai_leave"))
        p.presses(p.w("ai_leave_sure"))
        V.check("disconnected", V.until(lambda: hands.settings()["hearing"]["way"] == "own", 10))
        time.sleep(1)
        print("STORE:", stored(), flush=True)
        V.check("and its key is gone", "speech" not in stored())
        p.looks("disconnected")
    except Exception:
        hands.picture("broken")
        V.check("the walk", False, traceback.format_exc())
    hands.quit()
    print(f"\n{len(V.wrong)} failed" + "".join(f"\n  - {x}" for x in V.wrong), flush=True)
    return bool(V.wrong)


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
