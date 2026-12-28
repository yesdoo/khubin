"""Khubin itself with a service on another computer in the local network, as a person meets it. An experiment on a throw-away Mac."""
from __future__ import annotations

import importlib.util
import json
import os
import plistlib
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path

from khubin.core.first_words import WAYS, WORDS
from tests.real import mac_app as M, mac_lan as L, mac_use as U

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("mac_build", ROOT / "packaging/mac/build.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


def make(clean: Path, signer: L.Signer, id_: str) -> None:
    """The finished app with the code of this branch."""
    contents = clean / "Contents"
    shutil.rmtree(contents / "Resources/app/khubin")
    shutil.copytree(ROOT / "khubin", contents / "Resources/app/khubin", ignore=shutil.ignore_patterns("__pycache__"))
    info = plistlib.loads((contents / "Info.plist").read_bytes()) | build.TEXTS["en"] | {"CFBundleIdentifier": id_}
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))
    for language, texts in build.TEXTS.items():
        (contents / f"Resources/{language}.lproj/InfoPlist.strings").write_bytes(plistlib.dumps(texts))
    L.new_uuid(contents / "MacOS/Khubin")
    signer.sign(clean, id_)
    M.run("rm", "-rf", M.APP)
    M.run("ditto", clean, M.APP)
    M.run("rm", "-rf", Path.home() / "Library/Application Support/Khubin/settings.json")


def ours() -> str:
    """What our window says."""
    return " | ".join(t["name"] for t in U.things(U.pid_of("khubin.ui")) if t["role"] in ("AXStaticText", "AXHeading", "AXButton") and t["name"] and t["w"] > 1)


def to_the_address(p: U.Person) -> None:
    M.run("open", M.APP)
    M.holds("the first page is there", bool(U.until(lambda: U.find("Start"), 60, 0.2)))
    if p.language == 0:
        U.press("ไทย")
    U.press(p.button("hello", "other"))
    U.heading(WORDS["try"].title[p.language])
    U.write("scroll down")
    U.key("enter")
    time.sleep(1)
    U.press(p.w("next"))
    M.holds("page: the AI", U.heading(WORDS["ai"].title[p.language]))
    U.press(p.w("more_ways"))
    U.press(next(w for w in WAYS if w.id == "other").name[p.language], whole=False)
    M.holds("page: another service", U.heading(WORDS["ai_other"].title[p.language]))


def leave() -> None:
    M.run(M.APP / "Contents/MacOS/Khubin", "quit", must=False)
    U.until(lambda: not M.processes(), 15)


def walk(p: U.Person, net: L.Net, name: str, address: str, answer: tuple[str, ...]) -> None:
    M.step(f"{name}: {address}")
    to_the_address(p)
    U.write(address)
    U.key("enter")
    t = time.monotonic()
    q = L.question(f"{name}-1-macos-asks", 10)
    M.holds("macOS asks", bool(q), f"{time.monotonic() - t:.1f} s after Enter")
    print("     ours meanwhile:", ours())
    time.sleep(2)
    if q:
        L.press(q, *answer)
        U.see(f"{name}-1-just-answered", 0)
    t = time.monotonic()
    if answer is L.NO:
        time.sleep(4)
        U.see(f"{name}-2-refused")
        print("     ours after the no:", ours())
        L.local_network(f"{name}-3-settings")
        t = time.monotonic()
        L.switch("Khubin", True, f"{name}-4-switched-on", 0)
    there = U.until(lambda: U.find("stand-in"), 60, 0.1)
    M.holds("it goes on by itself: the models are there", bool(there), f"{time.monotonic() - t:.1f} s after the yes")
    print("     ours:", ours())
    M.run("killall", "System Settings", must=False)
    U.see(f"{name}-5-goes-on")
    U.press("stand-in", 15, whole=True)
    M.holds("connected, the next page comes by itself", U.heading(WORDS["see"].title[p.language], 40))
    U.see(f"{name}-6-connected")
    for file in (Path.home() / "Library/Logs/Khubin").glob("*.log"):
        shutil.copy(file, M.out / f"{name}-{file.name}")
    leave()


def off(p: U.Person, net: L.Net) -> None:
    """Allowed, and the other computer is off, or nobody has the name."""
    M.step("Allowed, but nobody is there")
    M.run("rm", "-rf", Path.home() / "Library/Application Support/Khubin/settings.json")
    to_the_address(p)
    for n, address in enumerate((f"{net.off}:{L.PORT}/v1", f"nobody-is-called-this.local:{L.PORT}/v1")):
        field = next((t for t in U.things(U.pid_of("khubin.ui")) if t["role"] == "AXTextField"), None)
        if field:
            U.click(field["x"] + field["w"] / 2, field["y"] + field["h"] / 2)
        U.key("a", "cmd")
        U.write(address)
        U.key("enter")
        t = time.monotonic()
        U.until(lambda: "in your network" in ours() or "does not answer" in ours(), 30, 0.2)
        print(f"     {address}: {time.monotonic() - t:.1f} s: {ours()}")
        U.see(f"off-{n}")
    leave()


def main() -> None:
    file, M.out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    M.out.mkdir(parents=True, exist_ok=True)
    place, clean = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp()) / "Khubin.app"
    M.run("hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", place, file)
    M.run("ditto", place / "Khubin.app", clean)
    M.run("hdiutil", "detach", "-force", place, must=False)
    p, signer = U.Person(), L.Signer()
    net = L.Net(int(p.ai.stand.address.split(":")[2].split("/")[0]))
    L.known.update(L.windows())
    for part in (lambda: (make(clean, signer, L.OURS), walk(p, net, "refused", f"{net.lan}:{L.PORT}/v1", L.NO)), lambda: off(p, net),
                 lambda: (make(clean, signer, L.OURS + ".two"), setattr(p, "language", 0), walk(p, net, "by-name-in-thai", f"khubin-try.local:{L.PORT}/v1", L.YES))):
        try:
            part()
        except BaseException:
            traceback.print_exc()
            U.see(f"broken-{int(time.time())}", 0)
            leave()
    print("WRONG:", M.wrong)


if __name__ == "__main__":
    main()
    sys.stdout.flush()
    os._exit(0)
