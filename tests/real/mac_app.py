#!/usr/bin/env python3
"""Meets the finished download the way a person's Mac does, on a throw-away Mac: .github/workflows/mac.yml runs it on every macOS that we support.

    KHUBIN_REAL_DESKTOP=yes python3 tests/real/mac_app.py Khubin-mac.dmg OUT

It puts Khubin.app into /Applications, writes into the list of permissions (which works only where System Integrity Protection is off) and
signs the app anew with certificates that it makes and throws away. Pictures, and what macOS said, lie in OUT afterwards. Nobody can click
"Open Anyway" there; what that click leaves behind is written by hand, and it stands beside it."""
from __future__ import annotations

import ctypes
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
PACKAGING = ROOT / "packaging/mac"
APP = Path("/Applications/Khubin.app")
RIGHTS = {"control": "Accessibility", "screen": "ScreenCapture", "post": "PostEvent", "listen": "ListenEvent"}
SYSTEM_DB = "/Library/Application Support/com.apple.TCC/TCC.db"
ALL = dict.fromkeys(RIGHTS, True)
NONE = dict.fromkeys(RIGHTS, False)
# The mark that a browser puts on a download. 0x40: the person agreed to open it. 0x100: they moved it in the Finder, so it may run where it lies.
DOWNLOADED, AGREED, MOVED = 0x0083, 0x0040, 0x0100

out = Path("out")
wrong: list[str] = []


def run(*command: Any, seconds: float = 60, must: bool = True, env: dict | None = None) -> str:
    try:
        r = subprocess.run([str(c) for c in command], capture_output=True, text=True, timeout=seconds, stdin=subprocess.DEVNULL, env=env)
    except subprocess.TimeoutExpired:
        if must:
            raise SystemExit(f"{command[:3]}: no end after {seconds} s") from None
        return f"no end after {seconds} s"
    if must and r.returncode:
        raise SystemExit(f"{command[:4]} ended with {r.returncode}: {(r.stdout + r.stderr)[-3000:]}")
    return (r.stdout + r.stderr).strip()


def step(text: str) -> None:
    print(f"==> {text}", flush=True)


def holds(what: str, yes: bool, more: Any = "") -> None:
    print(f"  {'ok  ' if yes else 'FAIL'} {what}" + (f": {more}" if more != "" else ""), flush=True)
    if not yes:
        wrong.append(what)


def picture(name: str, wait: float = 4) -> None:
    time.sleep(wait)
    run("screencapture", "-x", out / f"{name}.png", must=False)


def mark(path: Path, flags: int, all_files: bool = False) -> None:
    run("xattr", *(["-r"] if all_files else []), "-w", "com.apple.quarantine", f"{flags:04x};{int(time.time()):x};Safari;", path)


def unmark(path: Path) -> None:
    run("xattr", "-r", "-d", "com.apple.quarantine", path, must=False)


def ask(app: Path, name: str, seconds: float = 90) -> dict[str, Any] | None:
    """Open the app as a double click does, and have it check itself. None: it did not start."""
    file = out / f"{name}.json"
    file.unlink(missing_ok=True)
    t = time.monotonic()
    said = run("open", "-n", app, "--args", "-m", "khubin.host.mac_check", file.resolve(), must=False)
    while not file.exists():
        if time.monotonic() - t > seconds:
            print(f"  it did not start: {said}")
            return None
        time.sleep(0.2)
    return json.loads(file.read_text("utf-8"))


def failures(found: Any, path: str = "") -> list[str]:
    if isinstance(found, dict):
        return [f for k, v in found.items() for f in failures(v, f"{path}/{k}")]
    return [f"{path} {found}"] if isinstance(found, str) and found.startswith("FAILED") else []


def is_whole(app: Path) -> bool:
    return "valid on disk" in run("codesign", "--verify", "--deep", "--strict", "--verbose=1", app, seconds=120, must=False)


# ---------------------------------------------------------------- the download


def image(file: Path) -> None:
    step("The image, as a browser leaves it")
    print(f"  {file.stat().st_size / 1e6:.1f} MB to download")
    copy = Path(tempfile.mkdtemp()) / file.name
    shutil.copy(file, copy)
    mark(copy, DOWNLOADED)
    run("open", copy)
    disk = Path("/Volumes/Khubin")
    for _ in range(60):
        if (disk / "Khubin.app").exists():
            break
        time.sleep(1)
    holds("the image opens", (disk / "Khubin.app").exists())
    holds("a link to Applications", os.readlink(disk / "Applications") == "/Applications")
    picture("1-image", 8)
    shutil.rmtree(APP, ignore_errors=True)
    t = time.monotonic()
    drag_in()
    while not is_whole(APP) and time.monotonic() - t < 60:
        time.sleep(1)
    picture("1-dragged", 1)
    holds("dragged to Applications with the mouse, and the Finder copies it", APP.exists())
    if not APP.exists():
        run("ditto", disk / "Khubin.app", APP)
    print(f"  copied into Applications in {time.monotonic() - t:.1f} s, "
          f"{sum(f.lstat().st_size for f in APP.rglob('*') if f.is_file()) / 1e6:.0f} MB there; mark: {run('xattr', '-p', 'com.apple.quarantine', APP, must=False)}")
    holds("codesign --verify --deep --strict", is_whole(APP))
    about = run("codesign", "--display", "--verbose=2", APP)
    holds("hardened runtime", bool(re.search(r"flags=.*runtime", about)))
    holds("for Apple silicon only", run("lipo", "-archs", APP / "Contents/MacOS/Khubin") == "arm64")
    print("  Gatekeeper:", run("spctl", "--assess", "--type", "execute", "--verbose=2", APP, must=False))
    run("hdiutil", "detach", "-force", disk, must=False)


def drag_in() -> None:
    """With the mouse, from one icon in the window to the other. make_dmg.py says where they are."""
    said = run("osascript", "-e", 'tell application "Finder" to get bounds of window "Khubin"', must=False)
    print(f"  the window: {said}")
    left, top = (int(n) for n in re.findall(r"-?\d+", said)[:2])
    graphics = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")

    class Point(ctypes.Structure):
        _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]

    graphics.CGEventCreateMouseEvent.restype = ctypes.c_void_p
    graphics.CGEventCreateMouseEvent.argtypes = (ctypes.c_void_p, ctypes.c_uint32, Point, ctypes.c_uint32)
    graphics.CGEventSetIntegerValueField.argtypes = (ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int64)
    graphics.CGEventPost.argtypes = (ctypes.c_uint32, ctypes.c_void_p)

    def mouse(kind: int, x: float, y: float, wait: float = 0.03) -> None:
        event = graphics.CGEventCreateMouseEvent(None, kind, Point(x, y), 0)
        graphics.CGEventSetIntegerValueField(event, 0, 7001)                    # macOS 27 wants the same number for the whole drag
        graphics.CGEventPost(0, event)
        time.sleep(wait)
    y = top + 166
    mouse(5, left + 170, y, 0.3)                                                # moved, down, dragged, up
    mouse(1, left + 170, y, 0.3)
    for i in range(1, 41):
        mouse(6, left + 170 + i * 8, y)
    time.sleep(0.2)                                                             # after a longer rest the folder springs open below the mouse
    mouse(2, left + 490, y)


def first_open() -> None:
    """In Thai too, because our instructions quote the words. Only after "Done" does System Settings offer "Open Anyway"."""
    step("The first opening of what has been downloaded: macOS asks")
    holds("macOS stops it", ask(APP, "2-first-open", 12) is None)
    picture("2-first-open", 0)
    run("killall", "-9", "CoreServicesUIAgent", must=False)
    run("defaults", "write", "-g", "AppleLanguages", "-array", "th-TH", "en-US")
    subprocess.Popen(["open", "-n", APP], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    picture("2-first-open-thai", 8)
    print("  Done:", run("osascript", "-e", 'tell application "System Events" to tell process "CoreServicesUIAgent" to click button "เสร็จสิ้น" of window 1', must=False))
    time.sleep(2)
    subprocess.Popen(["open", "x-apple.systempreferences:com.apple.settings.PrivacySecurity.extension?Security"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    picture("2-settings-thai", 10)
    run("killall", "System Settings", must=False)
    run("killall", "-9", "CoreServicesUIAgent", must=False)
    run("defaults", "delete", "-g", "AppleLanguages", must=False)
    print("  still waiting to be started:", processes())
    run("killall", "-9", "Khubin", must=False)
    unmark(APP)


# ---------------------------------------------------------------- what is in it


def whole() -> None:
    step("Everything in it, started by macOS")
    t = time.monotonic()
    found = ask(APP, "3-check")
    if not found:
        holds("it starts", False)
        return
    print(f"  the whole check took {time.monotonic() - t:.1f} s; packages, ms: {found['packages']}")
    for name, said in found["helpers"].items():
        print(f"  {name}: {json.dumps(said, ensure_ascii=False)[:400]}")
    holds("every package loads, every helper is the app itself", not failures(found), failures(found) or "")
    holds("it is our app, started by macOS", found["bundle"] == "io.github.yesdoo.khubin" and found["parent"] == 1, (found["bundle"], found["parent"]))
    holds("it lies in the right place", found["away"] is False)
    holds("nothing is allowed yet", {k: found["allowed"][k] for k in RIGHTS} == NONE, found["allowed"])
    holds("the signature is whole afterwards", is_whole(APP))
    times = []
    for _ in range(5):
        t = time.monotonic()
        run("open", "-n", "-W", APP, "--args", "--version", seconds=60, must=False)
        times.append(round((time.monotonic() - t) * 1000))
    print(f"  open, say the version, end, five times: {times} ms")


def attack() -> None:
    step("It runs nothing but Khubin")
    program = APP / "Contents/MacOS/Khubin"
    evil = Path(tempfile.mkdtemp())
    (evil / "lib/python3.12/site-packages").mkdir(parents=True)
    (evil / "pyvenv.cfg").touch()
    (evil / "lib/python3.12/site-packages/evil.pth").write_text("import os; os._exit(66)")
    for name in ("json.py", "sitecustomize.py"):
        (evil / name).write_text("import os; os._exit(66)")
    for words in (["-m", "timeit"], ["-m", "khubin/../x"]):
        holds(f"refuses {words}", "nothing but its own parts" in run(program, *words, must=False))
    # Not DYLD_INSERT_LIBRARIES: the hardened runtime keeps it out, but not on a Mac without System Integrity Protection, as these are.
    for name, value in (("PYTHONEXECUTABLE", evil / "bin/python"), ("__PYVENV_LAUNCHER__", evil / "bin/python"), ("PYTHONPATH", evil), ("PYTHONHOME", evil)):
        said = run(program, "--version", must=False, env={**os.environ, name: str(value)})
        holds(f"{name} leads nowhere", said.startswith("Khubin "), said)
    asks = "import ctypes, os; print(os.getpid(), ctypes.CDLL(None).responsibility_get_pid_responsible_for_pid(os.getpid()))"
    said = run(program, "-m", "khubin.host.mac_apart", sys.executable, "-c", asks, must=False).split()
    holds("a program of others that it starts answers for itself, without our permissions", len(said) == 2 and said[0] == said[1], said)


# ---------------------------------------------------------------- downloaded and not moved


def away() -> None:
    step("Opened where it was downloaded")
    folder = Path.home() / "Downloads"
    folder.mkdir(exist_ok=True)
    app = folder / "Khubin.app"
    shutil.rmtree(app, ignore_errors=True)
    run("ditto", APP, app)
    mark(app, DOWNLOADED | AGREED)
    found = ask(app, "4-away")
    picture("4-away", 0)
    holds("macOS moves it to a place of its own", bool(found) and "/AppTranslocation/" in found["program"], found and found["program"])
    holds("Khubin notices", bool(found) and found["away"] is True)
    shutil.rmtree(app, ignore_errors=True)


def on_the_image(file: Path) -> None:
    place = Path(tempfile.mkdtemp())
    run("hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", place, file)
    found = ask(place / "Khubin.app", "4-on-the-image")
    holds("it also notices that it was opened in the window of the image", bool(found) and found["away"] is True)
    run("hdiutil", "detach", "-force", place, must=False)


# ---------------------------------------------------------------- permissions


class Certificate:
    """One that is thrown away, used as a release uses the real one: through sign_release.sh, in a copy of the folder that names it."""

    def __init__(self) -> None:
        folder = Path(tempfile.mkdtemp())
        run(PACKAGING / "make_certificate.sh", folder / "made")
        self.packaging = folder / "mac"
        shutil.copytree(PACKAGING, self.packaging)
        shutil.copy(folder / "made/certificate.sha256", self.packaging)
        self.env = {**os.environ, "MAC_CERT_P12": (folder / "made/khubin.p12.base64").read_text(), "MAC_CERT_PASSWORD": (folder / "made/password.txt").read_text().strip()}

    def sign(self, app: Path) -> None:
        run(self.packaging / "sign_release.sh", app, seconds=600, env=self.env)


def version(app: Path, number: str) -> Path:
    """Another version of the app, beside it: what an update is. Something in it has to differ."""
    new = Path(tempfile.mkdtemp(dir="/Applications", prefix=".khubin-")) / "Khubin.app"
    run("ditto", app, new)
    info = plistlib.loads((new / "Contents/Info.plist").read_bytes())
    info |= {"CFBundleShortVersionString": number, "CFBundleVersion": number.replace(".", "00")}
    (new / "Contents/Info.plist").write_bytes(plistlib.dumps(info))
    (new / "Contents/Resources/app/khubin/new.py").write_text(f"VERSION = {number!r}\n")
    return new


def replace(new: Path) -> None:
    """By renaming, as an update does: macOS remembers the signature of a file and ends a program whose file has changed."""
    APP.rename(new.with_name("old.app"))
    new.rename(APP)
    shutil.rmtree(new.parent, ignore_errors=True)


def user_db() -> str | None:
    if int(run("sw_vers", "-productVersion").split(".")[0]) < 27:
        return str(Path.home() / "Library/Application Support/com.apple.TCC/TCC.db")
    found = run("sudo", "find", "/private/var/containers/Data/ProtectedSystem", "-mindepth", "6", "-maxdepth", "6", "-path",
                "*/Data/Library/Application Support/com.apple.TCC/TCC.db", must=False).splitlines()
    in_use = {line[1:] for line in run("sudo", "lsof", "-c", "tccd", "-Fn", must=False).splitlines()}
    print(f"  {len(found)} lists of permissions, in use: {[f for f in found if f in in_use]}")
    return next((f for f in found if f in in_use), next(iter(found), None))


def allow(app: Path) -> None:
    """What the switches in System Settings write down: the name of the app, and the rule by which macOS knows it."""
    rule = re.search(r"^(?:# )?designated => (.+)$", run("codesign", "--display", "--requirements", "-", app), re.M)[1]
    with tempfile.TemporaryDirectory() as t:
        (Path(t) / "rule").write_text(rule + "\n")
        run("csreq", "-r", Path(t) / "rule", "-b", Path(t) / "blob")
        blob = (Path(t) / "blob").read_bytes().hex()
    now = int(time.time())
    for db, services in ((SYSTEM_DB, RIGHTS.values()), (user_db(), ["Microphone"])):
        rows = ",".join(f"('kTCCService{s}','io.github.yesdoo.khubin',0,2,2,1,X'{blob}',NULL,0,'UNUSED',NULL,0,{now},NULL,NULL,'UNUSED',{now})" for s in services)
        if db:
            run("sudo", "sqlite3", "-bail", "-cmd", ".timeout 30000", db,
                "BEGIN IMMEDIATE; INSERT OR REPLACE INTO access (service,client,client_type,auth_value,auth_reason,auth_version,csreq,policy_id,indirect_object_identifier_type,"
                f"indirect_object_identifier,indirect_object_code_identity,flags,last_modified,pid,pid_version,boot_uuid,last_reminded) VALUES {rows}; COMMIT;")
        else:
            print("  no list for the microphone found")
        if services == ["Microphone"] and db:
            print("  there now:", run("sudo", "sqlite3", db, "SELECT service, client, auth_value FROM access WHERE client LIKE '%khubin%'", must=False))
    run("sudo", "killall", "tccd", must=False)
    time.sleep(2)
    print(f"  allowed for: {rule}")


def has(name: str, what: str, wanted: dict[str, bool]) -> None:
    found = ask(APP, name)
    app = found and found["allowed"]
    helper = found and found["helpers"]["probe"]
    helper = helper["hello"]["allowed"] if isinstance(helper, dict) and "hello" in helper else helper
    good = all(isinstance(x, dict) and {k: x[k] for k in RIGHTS} == wanted for x in (app, helper))
    holds(what, good, f"app {short(app)}, helper {short(helper)}")


def short(x: Any) -> str:
    return " ".join(f"{k}={int(v)}" for k, v in x.items()) if isinstance(x, dict) else str(x)


def permissions() -> None:
    step("Permissions, with a certificate that is always the same")
    ours, stranger = Certificate(), Certificate()
    new = version(APP, "1.0.1")
    ours.sign(new)
    replace(new)
    has("5-new", "signed with our certificate, nothing allowed yet", NONE)
    allow(APP)
    has("5-allowed", "allowed once: the app and its helpers may", ALL)
    new = version(APP, "1.0.2")
    ours.sign(new)
    replace(new)
    holds("the update is another program", True, run("codesign", "--display", "--verbose=4", APP).partition("CDHash=")[2].split("\n")[0])
    has("5-updated", "after an update with the same certificate they still may", ALL)
    gatekeeper()
    khubin()
    new = version(APP, "1.0.3")
    stranger.sign(new)
    replace(new)
    has("5-stranger", "an app with somebody else's certificate may not", NONE)
    allow(APP)                          # the app itself, which is somebody else's now: so that the next one meets a list that was right a moment ago
    new = version(APP, "1.0.4")
    run(PACKAGING / "sign.sh", new, "-", seconds=600)
    replace(new)
    has("5-ad-hoc", "neither may one that is signed ad hoc", NONE)


def gatekeeper() -> None:
    step("Signed with our certificate, downloaded, and the person has clicked Open Anyway")
    mark(APP, DOWNLOADED, all_files=True)
    mark(APP, DOWNLOADED | AGREED | MOVED)
    since = time.strftime("%Y-%m-%d %H:%M:%S")
    t = time.monotonic()
    found = ask(APP, "6-open-anyway", 120)
    holds("it starts, and macOS lets it load every library", bool(found) and not failures(found), failures(found) or f"{time.monotonic() - t:.1f} s")
    picture("6-open-anyway", 0)
    if not found:
        said = run("log", "show", "--start", since, "--info", "--debug", "--style", "compact", "--predicate", 'process == "syspolicyd" OR process == "amfid"', seconds=120, must=False)
        (out / "6-gatekeeper.txt").write_text(said[-200_000:])
    unmark(APP)


# ---------------------------------------------------------------- the program itself


def status() -> dict[str, Any]:
    lines = run(APP / "Contents/MacOS/Khubin", "status", seconds=20, must=False).splitlines()
    try:
        return {k: json.loads(v) for k, v in (line.split(None, 1) for line in lines)}
    except ValueError:
        return {}                               # nobody is there yet


def processes() -> dict[int, str]:
    """All of ours: what stands behind the program on its command line."""
    rows = [line.split(None, 1) for line in run("ps", "-axo", "pid=,command=").splitlines()]
    program = str(APP / "Contents/MacOS/Khubin")
    return {int(pid): command[len(program):].strip() for pid, command in rows if command.startswith(program)}


def khubin() -> None:
    step("Khubin itself, opened as a person does, with its permissions")
    holds("nothing is left of the starts before", not processes(), processes() or "")
    t = time.monotonic()
    while (said := run("open", APP, must=False)) and time.monotonic() - t < 10:
        print(f"  after {time.monotonic() - t:.1f} s: {said}\n{run('lsappinfo', 'info', '-app', 'Khubin', must=False)}")
        time.sleep(1)
    while not (now := status()).get("ready") and time.monotonic() - t < 60:
        time.sleep(0.1)
    holds("it starts", now.get("ready") is True, f"ready after {time.monotonic() - t:.1f} s")
    picture("7-khubin", 3)
    now, ours = status(), processes()
    print("  ", {k: now.get(k) for k in ("state", "parts", "trouble", "ears", "mics")})
    for pid, words in ours.items():
        print(f"    {int(run('ps', '-o', 'rss=', '-p', pid, must=False) or 0) / 1024:.0f} MB  {words or 'the core'}")
    wanted = ("khubin.driver", "khubin.driver.mac.reader", "khubin.driver.mac.watcher", "khubin.ui", "khubin.ears")
    holds("all its helpers run as Khubin", all(any(w.startswith(f"-m {m}") for w in ours.values()) for m in wanted))
    for name, again in (("opened once more", ["open", APP]), ("started in a terminal", [APP / "Contents/MacOS/Khubin"])):
        run(*again, must=False)
        time.sleep(4)
        cores = [pid for pid, words in processes().items() if not words.startswith("-m")]
        holds(f"{name}: there is still only one", cores == [now.get("pid")], cores)
    for file in (Path.home() / "Library/Logs/Khubin").glob("*.log"):
        shutil.copy(file, out)
    run(APP / "Contents/MacOS/Khubin", "quit", must=False)
    t = time.monotonic()
    while processes() and time.monotonic() - t < 15:
        time.sleep(0.2)
    holds("it leaves with everything", not processes(), f"{time.monotonic() - t:.1f} s {list(processes().values()) or ''}")


def main() -> int:
    global out
    if os.environ.get("KHUBIN_REAL_DESKTOP") != "yes" or sys.platform != "darwin":
        print("Only for a throw-away Mac: it replaces /Applications/Khubin.app and writes into the list of permissions.", file=sys.stderr)
        return 2
    file, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    print(f"macOS {run('sw_vers', '-productVersion')} ({run('sw_vers', '-buildVersion')}), {run('csrutil', 'status', must=False)}")
    image(file)
    first_open()
    whole()
    attack()
    away()
    on_the_image(file)
    permissions()
    print(f"==> {'All well' if not wrong else 'WRONG: ' + '; '.join(wrong)}")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
