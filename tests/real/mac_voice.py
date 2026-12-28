"""Settings > Voice in the finished app on a real Mac: with a program on this Mac, and with one on another computer in the local network, which macOS asks about.
An experiment on a throw-away Mac.   python -m tests.real.mac_voice Khubin-mac.dmg OUT [parts ...]"""
from __future__ import annotations

import os
import shutil
import socket
import sys
import tempfile
import time
import traceback
from pathlib import Path

file, parts = Path(sys.argv[1]).resolve(), sys.argv[3:]
sys.argv = [sys.argv[0], sys.argv[2]]                   # voice_page reads its folder there
from tests.real import mac_app as M  # noqa: E402
from tests.real import mac_lan as L  # noqa: E402
from tests.real import mac_use as U  # noqa: E402
from tests.real import voice_page as V  # noqa: E402
from tests.real.mac_lan_walk import make  # noqa: E402

PROBE = '''
import sys
import AVFoundation
from Foundation import NSDate, NSRunLoop
AVFoundation.AVCaptureDevice.requestAccessForMediaType_completionHandler_(AVFoundation.AVMediaTypeAudio, lambda ok: None)
NSRunLoop.currentRunLoop().runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(25))
'''


def installed(clean: Path, signer: L.Signer, id_: str) -> None:
    """As an app that lies there for a while: macOS has read what it says about itself."""
    make(clean, signer, id_)
    M.run("/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister", "-f", M.APP, must=False)
    time.sleep(20)


def seen(p: V.Page) -> str:
    return " | ".join(p.reads())


def to_the_address(p: V.Page) -> None:
    p.hands.opens_the_settings(p.w("menu"), p.w("settings"))
    p.comes(p.w("sec_voice"), 20, kind="button")
    p.presses(p.w("sec_voice"))
    p.presses(p.w("hear_change"))
    p.presses(p.both(V.HEARERS[-1].name))
    V.check("the page for an address", p.comes(p.both(V.HEARERS[-1].fields[0][1])[:7]))


def lan(net: L.Net, hands: V.OnAMac, name: str, language: str, address: str, answer: tuple[str, ...]) -> None:
    M.step(f"{name}: {address}, in {language}")
    hands.start(language)
    p = V.Page(hands, language)
    to_the_address(p)
    L.known.update(L.windows())
    hands.write(address)
    hands.key("enter")
    t = time.monotonic()
    q = L.question(f"{name}-1-macos-asks", 10)
    V.check("macOS asks", q, f"{time.monotonic() - t:.1f} s after Enter, {q and q['texts']}, {q and list(q['buttons'])}")
    print("     ours meanwhile:", seen(p), flush=True)
    time.sleep(2)
    if q:
        L.press(q, *answer)
        p.looks(f"{name}-2-just-answered", 0)
    t = time.monotonic()
    if answer is L.NO:
        time.sleep(4)
        p.looks(f"{name}-3-refused")
        print("     ours after the no:", seen(p), flush=True)
        L.local_network(f"{name}-4-settings")
        t = time.monotonic()
        L.switch("Khubin", True, f"{name}-5-switched-on", 0)
    there = p.comes(p.w("hear_is", address), 100)
    V.check("it goes on by itself, and is connected", there, f"{time.monotonic() - t:.1f} s after the yes")
    M.run("killall", "System Settings", must=False)
    p.looks(f"{name}-6-connected", 1.5)
    print("     ours:", seen(p), flush=True)
    print("     kept:", hands.settings()["hearing"], flush=True)
    hands.quit()


def off(net: L.Net, hands: V.OnAMac) -> None:
    """Allowed, and that computer is off, or nobody has the name."""
    M.step("Allowed, but nobody is there")
    hands.start("en")
    p = V.Page(hands, "en")
    to_the_address(p)
    for n, address in enumerate((f"{net.off}:{L.PORT}", f"nobody-is-called-this.local:{L.PORT}")):
        if n:
            f = p.find("", kind="field")
            hands.click(f.x + f.w / 2, f.y + f.h / 2)
        hands.key("all")
        hands.write(address)
        hands.key("enter")
        t = time.monotonic()
        V.until(lambda: any(w in seen(p) for w in ("Nobody answers", "No computer in your network", "macOS does not let")), 40)
        print(f"     {address}: {time.monotonic() - t:.1f} s: {seen(p)}", flush=True)
        p.looks(f"off-{n}")
    hands.quit()


def microphone(app_id: str) -> None:
    M.step("The question about the microphone")
    module = M.APP / "Contents/Resources/app/khubin/mic_probe.py"
    module.write_text(PROBE)
    for language in ("en", "th"):
        if language == "th":
            M.run("defaults", "write", "-g", "AppleLanguages", "-array", "th-TH", "en-US")
            M.run("killall", "cfprefsd", "tccd", "UserNotificationCenter", must=False)
            time.sleep(2)
        M.run("tccutil", "reset", "Microphone", app_id, must=False)
        L.known.update(L.windows())
        M.run("open", "-n", M.APP, "--args", "-m", "khubin.mic_probe", must=False)
        q = L.question(f"microphone-{language}", 10)
        print(f"     {language}: {q and q['texts']}, {q and list(q['buttons'])}", flush=True)
        if q:
            L.press(q, *L.NO)
        M.run("killall", "-9", "Khubin", must=False)
        time.sleep(1)
    M.run("defaults", "delete", "-g", "AppleLanguages", must=False)


def main() -> None:
    place, clean = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp()) / "Khubin.app"
    M.run("hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", place, file)
    M.run("ditto", place / "Khubin.app", clean)
    M.run("hdiutil", "detach", "-force", place, must=False)
    signer, played = L.Signer(), V.Played()
    make(clean, signer, L.OURS)
    hands = V.OnAMac()

    def the_page() -> None:
        address = os.environ.get("HEARER") or played.address
        for language in ("th", "en"):
            M.step(f"The page, with a program on this Mac at {address}, in {language}")
            hands.start(language)
            p = V.Page(hands, language)
            hands.opens_the_settings(p.w("menu"), p.w("settings"))
            V.check("the settings are there", p.comes(p.w("sec_voice"), 20, kind="button"))
            V.walk(p, address)
            hands.quit()

    def the_lan() -> None:
        net = L.Net(int(played.address.split(":")[1]))
        for name in ("nobody-is-called-this.local", "khubin-try.local"):          # how long macOS itself looks for a name
            t = time.monotonic()
            try:
                found = socket.getaddrinfo(name, 8000, type=socket.SOCK_STREAM)[0][4]
            except OSError as e:
                found = e
            print(f"     macOS itself about {name}: {found} after {time.monotonic() - t:.1f} s", flush=True)
        installed(clean, signer, L.OURS + ".two")
        lan(net, hands, "refused", "en", f"{net.lan}:{L.PORT}", L.NO)
        off(net, hands)
        installed(clean, signer, L.OURS + ".three")
        lan(net, hands, "allowed-in-thai", "th", f"khubin-try.local:{L.PORT}", L.YES)
        shutil.copy(U.LOG, V.OUT / "khubin.log")
    for name, part in (("page", the_page), ("lan", the_lan), ("microphone", lambda: (make(clean, signer, L.OURS + ".four"), microphone(L.OURS + ".four")))):
        if parts and name not in parts:
            continue
        try:
            part()
        except BaseException:
            hands.picture(f"broken-{name}")
            V.check(name, False, traceback.format_exc())
            hands.quit()
    print(f"\n{len(V.wrong)} failed" + "".join(f"\n  - {x}" for x in V.wrong), flush=True)


if __name__ == "__main__":
    main()
    sys.stdout.flush()
    os._exit(bool(V.wrong))
