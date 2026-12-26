"""Finds and starts programs, and opens addresses.

    find("เครื่องคิดเลข")      -> [{"name": "Calculator", "id": "org.gnome.Calculator", "exec": "gnome-calculator"}]
    launch("chrome")          -> starts it, or brings its window to the front when it has one
    launch("new chrome")      -> one more window
    open_url("https://...")   -> in the person's own browser

`launch` raises NoApp when nothing fits well: starting something unrelated is worse than asking. Every call opens its own
X connection, so all of this may be called from any thread.
"""
from __future__ import annotations

import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from contextlib import closing
from pathlib import Path
from typing import Any, Callable, Hashable, Iterable
from urllib.parse import quote, unquote, urlsplit

from . import windows
from .apps_files import Program, command, local, programs
from .apps_names import Book
from .stop import Refused
from .windows import Window
from .x11 import Display

OURSELVES = "tandem"
# These show the contents of web pages to the accessibility system only when they are told so at their start.
CHROMIUM = re.compile(r"(google-)?chrome|chromium|msedge|microsoft-edge|brave|vivaldi|opera", re.I)
CHROMIUM_FLATPAK = re.compile(r"\b(com\.google\.Chrome|org\.chromium\.Chromium|com\.microsoft\.Edge|com\.brave\.Browser|com\.vivaldi\.Vivaldi|com\.opera\.Opera)\b")
READABLE = "--force-renderer-accessibility"
# Firefox and Thunderbird tell nothing at all, unless they find this at their start or accessibility is switched on for the
# whole session, which it is not on a fresh Ubuntu.
READABLE_MOZILLA = {"GNOME_ACCESSIBILITY": "1"}
# What our own process has set for itself and a program of the person must not inherit.
PRIVATE = ("PYTHONPATH", "PYTHONHOME", "PYTHONUNBUFFERED", "PYTHONDONTWRITEBYTECODE", "VIRTUAL_ENV", "DESKTOP_STARTUP_ID",
           "XDG_ACTIVATION_TOKEN", "INVOCATION_ID", "JOURNAL_STREAM", "NOTIFY_SOCKET")
TERMINALS = (("xdg-terminal-exec",), ("gnome-terminal", "--"), ("kgx", "-e"), ("x-terminal-emulator", "-e"), ("xterm", "-e"))
PATIENCE = 1.5          # seconds for a program to answer the message that starts it
ON_ITS_WAY = 12.0       # seconds in which a program that was started may still show its window
# What the person is at: when that is still the same once the window of a program has come, it is given the keyboard.
At = Callable[[Display], Hashable]


class NoApp(Exception):
    """No installed program is certainly the one that was meant. `suggestions` are names that come near."""

    def __init__(self, query: str, suggestions: Iterable[str] = ()):
        self.query, self.suggestions = query, list(suggestions)[:5]
        near = f"; similar: {', '.join(self.suggestions)}" if self.suggestions else ""
        super().__init__(f"no program fits {query[:80]!r}{near}")


class BadAddress(Refused, ValueError):
    """An address that is never opened."""

    def __init__(self, message: str):
        super().__init__("bad", message)


# ------------------------------------------------------------------ finding


_book: tuple[dict[str, Program], Book] | None = None
_begun: dict[str, float] = {}           # id of a program -> when it was started last


def _names() -> Book:
    """The names of what is installed; made again when that has changed."""
    global _book
    now = programs()
    if _book is None or _book[0] is not now:
        _book = now, Book({id_: p for id_, p in now.items() if id_ != OURSELVES})
    return _book[1]


def find(query: str = "", limit: int = 5) -> list[dict]:
    """Programs that could be meant, the likeliest first: the one that `launch` would take. Without a query: all by name."""
    fitting, _, opens = _names().sure(query)
    found = dict.fromkeys([*([_choose(fitting, opens, [])[0]] if fitting else []), *(g.program for g in _names().like(query, max(0, limit)))])
    return [{"name": p.name, "id": p.id, "exec": p.exec} for p in list(found)[:max(0, limit)]]


def launch(query: str, at: At | None = None) -> dict:
    """Start a program, or bring it to the front when it has a window. `query` is a name in Thai or English or an id.
    `window_comes` tells whether a window is to be expected."""
    fitting, new, opens = _names().sure(query)
    if not fitting:
        raise NoApp(query, dict.fromkeys(p["name"] for p in find(query, 8)))
    leave_overview()
    with closing(Display()) as d:
        p, its = _choose(fitting, opens, windows.windows(d))
        if its and not new:
            windows.activate(d, its[0].xid)
        elif its or time.monotonic() - _begun.get(p.id, -ON_ITS_WAY) >= ON_ITS_WAY:    # else asked twice: it is still starting
            _start(d, p, new=bool(its), at=at)
    return {"name": p.name, "id": p.id, "already_running": bool(its), "window_comes": new or not its}


def _choose(fitting: list[Program], opens: str, shown: list[Window]) -> tuple[Program, list[Window]]:
    """Several may fit: two versions of LibreOffice, or five browsers. The person's own choice comes first, then the one
    that is open, then the one the menu lists first."""
    have = {p.id: windows_of(p, shown) for p in fitting}
    chosen = _default_for(opens) if opens and len(fitting) > 1 else ""
    p = min(fitting, key=lambda p: (p.id != chosen, not have[p.id]))
    return p, have[p.id]


def windows_of(p: Program, shown: list[Window]) -> list[Window]:
    """The windows of a program, topmost first."""
    all_ = programs()
    return [w for w in shown if p.id in _owners(w, all_)]


def _owners(w: Window, all_: dict[str, Program]) -> set[str]:
    """The ids of the programs a window can belong to. Whoever claims its class in the desktop file comes before those
    that are only called the same, so that a window of LibreOffice Writer is not taken for one of Calc."""
    if w.app_id in all_:
        return {w.app_id}
    called = {w.cls.lower(), w.instance.lower()} - {""}
    if len(called) > 1 and CHROMIUM.match(w.cls):
        called.remove(w.cls.lower())    # a site that runs as a program of its own is not the browser
    claimed = {p.id for p in all_.values() if p.wm_class.lower() in called}
    return claimed or {p.id for p in all_.values() if called & {p.id.lower(), p.id.lower().rsplit(".", 1)[-1], p.runs.lower()}}


def _default_for(type_: str) -> str:
    """The id of the program the person has chosen for a type of file or address, "" when there is none."""
    from gi.repository import Gio
    app = Gio.AppInfo.get_default_for_type(type_, False)
    return (app.get_id() or "").removesuffix(".desktop") if app else ""


# ------------------------------------------------------------------ starting


def _start(d: Display, p: Program, urls: tuple[str, ...] = (), new: bool = False, at: At | None = None) -> None:
    _begun[p.id] = begun = time.monotonic()
    before = at(d) if at else None
    try:
        if not (p.dbus and not new and _wake(p, urls)):
            _run(_command(p, urls, new), p)
    except (OSError, ValueError) as e:              # the second: its desktop file makes no sense
        _begun.pop(p.id, None)
        print(f"apps: cannot start {p.id}: {e}", file=sys.stderr)
        raise NoApp(p.name) from e
    threading.Thread(target=_see_come, args=(p, begun, (lambda d: at(d) == before) if at and not new else None), name="app comes", daemon=True).start()


def _see_come(p: Program, begun: float, waits_for_it: Callable[[Display], bool] | None) -> None:
    """Once its window has been there it is not on its way any more: whoever closes it may ask for it again at once. GNOME opens
    some without the keyboard, such as LibreOffice and the terminal, and only says that they are ready. The person has asked for
    this one, and would write into the program behind it."""
    d, all_ = None, programs()
    try:
        while not time.sleep(0.2) and _begun.get(p.id) == begun and time.monotonic() - begun < ON_ITS_WAY:
            d = d or Display()
            its = [w for w in windows.windows(d) if p.id in _owners(w, all_)]
            if its:
                _begun.pop(p.id, None)
                time.sleep(windows.WITHOUT_KEYBOARD)
                if waits_for_it and waits_for_it(d):
                    windows.activate(d, its[0].xid)
    finally:
        if d:
            d.close()


def _command(p: Program, urls: tuple[str, ...] = (), new: bool = False) -> list[str]:
    # A browser that is running already ignores the option.
    chromium = CHROMIUM.match(p.runs) or p.runs == "flatpak" and CHROMIUM_FLATPAK.search(p.exec)
    argv = command(p, p.new_window if new and p.new_window else p.exec, urls, [READABLE] if chromium else [])
    return [*_terminal(p), *argv] if p.terminal else argv


def _call(to: str, path: str, interface: str, method: str, args: Any, seconds: float) -> None:
    """A message on the session bus. Raises GLib.Error."""
    from gi.repository import Gio
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    bus.set_exit_on_close(False)            # GLib's own habit is to end the process together with the bus
    bus.call_sync(to, path, interface, method, args, None, Gio.DBusCallFlags.NONE, round(seconds * 1000))


def leave_overview() -> None:
    """While GNOME shows its overview, every window is only a small picture in it, also one that is new or brought to the
    front. The overview closes by itself only for what is started from it."""
    from gi.repository import Gio, GLib
    closed = GLib.Variant("(ssv)", ("org.gnome.Shell", "OverviewActive", GLib.Variant("b", False)))
    try:
        _call("org.gnome.Shell", "/org/gnome/Shell", "org.freedesktop.DBus.Properties", "Set", closed, 0.5)
    except GLib.Error as e:
        if not e.matches(Gio.dbus_error_quark(), Gio.DBusError.SERVICE_UNKNOWN):        # that is another desktop
            print(f"apps: the overview may still be open: {e.message}", file=sys.stderr)


def _wake(p: Program, urls: tuple[str, ...]) -> bool:
    """Start a program, or tell it to show itself, with a message on the session bus. False when that is not possible."""
    from gi.repository import Gio, GLib
    if not Gio.dbus_is_name(p.id):
        return False                        # GLib would complain, but tell us nothing
    outcome: list[str] = []

    def call() -> None:
        method, args = ("Open", GLib.Variant("(asa{sv})", (urls, {}))) if urls else ("Activate", GLib.Variant("(a{sv})", ({},)))
        try:
            _call(p.id, "/" + p.id.replace(".", "/").replace("-", "_"), "org.freedesktop.Application", method, args, 20)
        except GLib.Error as e:
            outcome.append(e.message)

    # Some answer only when they have finished starting. An error comes at once, and only that is worth waiting for.
    t = threading.Thread(target=call, name="wake", daemon=True)
    t.start()
    t.join(PATIENCE)
    if outcome:
        print(f"apps: {p.id} cannot be started over the bus ({outcome[0]}); trying its command", file=sys.stderr)
    return not outcome


def _terminal(p: Program) -> tuple[str, ...]:
    for t in TERMINALS:
        if shutil.which(t[0]):
            return t
    raise NoApp(p.name)


def _run(argv: list[str], p: Program) -> None:
    """Start a command that lives on when Tandem ends."""
    env = {k: v for k, v in os.environ.items() if k not in PRIVATE and not k.startswith("GIO_LAUNCHED")} | READABLE_MOZILLA
    home = str(Path.home())
    # The shell in front only waits for one line, so that the program begins after it has been set apart. It is handed
    # the command as separate words and never looks at them.
    proc = subprocess.Popen(["/bin/sh", "-c", 'read -r _; exec "$@" </dev/null', "sh", *argv], env=env, start_new_session=True,
                            cwd=p.folder if p.folder and os.path.isdir(p.folder) else home,
                            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        _set_apart(proc.pid, p)
    finally:
        try:
            proc.stdin.write(b"\n")
            proc.stdin.close()
        except BrokenPipeError:
            pass                            # it was ended while it waited, which _see_off reports
    threading.Thread(target=_see_off, args=(proc, p), name="app", daemon=True).start()


def _see_off(proc: subprocess.Popen, p: Program) -> None:
    """Without somebody who waits for its end, a program that has ended stays in the process list."""
    begun = time.monotonic()
    if (code := proc.wait()) and time.monotonic() - begun < ON_ITS_WAY:
        _begun.pop(p.id, None)              # there will be no window; it may be tried again
        print(f"apps: {p.id} ended at once with code {code}", file=sys.stderr, flush=True)


def _set_apart(pid: int, p: Program) -> None:
    """Give the program a place of its own in systemd, as GNOME does for what it starts. Otherwise it would count as a
    part of Tandem: it would end with it, and when memory runs out both would be ended together."""
    if not Path(os.environ.get("XDG_RUNTIME_DIR", "/nowhere"), "systemd/private").exists():
        return                              # no systemd in this session
    from gi.repository import GLib
    name = "".join(c if c.isascii() and c.isalnum() or c in "._" else f"\\x{b:02x}" for c in p.id for b in c.encode()[:1])
    unit = f"app-tandem-{name}-{secrets.token_hex(4)}.scope"
    v = GLib.Variant
    try:
        _call("org.freedesktop.systemd1", "/org/freedesktop/systemd1", "org.freedesktop.systemd1.Manager", "StartTransientUnit",
              v("(ssa(sv)a(sa(sv)))", (unit, "fail", [("PIDs", v("au", [pid])), ("Slice", v("s", "app.slice")),
                                                      ("Description", v("s", p.name)), ("CollectMode", v("s", "inactive-or-failed"))], [])), 1)
        # The answer comes before it is done. A program that ends sooner would leave an empty unit behind for good.
        until = time.monotonic() + 0.3
        while unit not in Path(f"/proc/{pid}/cgroup").read_text() and time.monotonic() < until:
            time.sleep(0.002)
    except (GLib.Error, OSError) as e:
        print(f"apps: {p.id} runs as a part of Tandem: {e}", file=sys.stderr)


# ------------------------------------------------------------------ addresses


def open_url(address: str, at: At | None = None) -> dict:
    """Open a web or mail address, or a file in the person's home folder. Raises BadAddress for anything else."""
    url = checked(address)
    p = _opener(url)
    if p is None:
        raise NoApp("web browser" if url.startswith("http") else url.split(":", 1)[0])
    leave_overview()
    with closing(Display()) as d:
        its = windows_of(p, windows.windows(d))
        if its:
            windows.activate(d, its[0].xid)         # the page opens in the window that was in front last
        _start(d, p, (url,), at=at)
    return {"name": p.name, "id": p.id, "already_running": bool(its), "window_comes": not its}


def _opener(url: str) -> Program | None:
    """The program the person has chosen for this. A page is always shown by a browser: other programs have the habit of
    making themselves the one for addresses and pages."""
    if path := local(url):
        from gi.repository import Gio
        type_ = "inode/directory" if os.path.isdir(path) else Gio.content_type_guess(path, None)[0]
        web = type_ in ("text/html", "application/xhtml+xml")
    else:
        type_ = "x-scheme-handler/" + url.split(":", 1)[0].lower()
        web = type_.endswith(("http", "https"))
    p = programs().get(_default_for("x-scheme-handler/https" if web else type_))
    if web and (p is None or "WebBrowser" not in p.categories):
        p = next(iter(_names().sure("web browser")[0]), None)
    return p


def checked(address: str) -> str:
    """The address in full and without anything a program could take for something else. Raises BadAddress."""
    s = address.strip()
    if not s or len(s) > 8000 or re.search(r"[\x00-\x1f\x7f]", s):
        raise BadAddress("this is not an address")
    if re.match(r"(?:localhost|\d{1,3}(?:\.\d{1,3}){3}|\[[0-9a-f:]+\])(?::\d+)?(?:[/?#]|$)", s, re.I):
        s = "http://" + s
    elif re.match(r"(?:[\wั-๎-]+\.)+[^\W\d_]{2,}\.?(?::\d+)?(?:[/?#]|$)", s) and not s.startswith("-"):      # Thai vowels and tone marks are no \w
        s = "https://" + s
    try:
        parts = urlsplit(s)
        host = parts.hostname or ""
        if not host.isascii():
            s = s.replace(host, host.encode("idna").decode(), 1)
        s.encode()                          # half a letter cannot be sent
    except ValueError as e:                 # a UnicodeError is one too
        raise BadAddress(f"this is not an address: {e}") from None
    scheme = parts.scheme.lower()
    if scheme in ("http", "https"):
        if not re.match(r"[\w\[]", host) and not re.match(r"[0-9a-f:]+$", host) or re.search(r"\s", host):
            raise BadAddress("this web address names no site")
        if "@" in parts.netloc:             # it would sign the person in, and https://bank.com@other.com/ is no bank
            raise BadAddress("addresses with a name or a password in them are not opened")
    elif scheme == "mailto":
        if not parts.path or parts.path.startswith("-") or "attach" in unquote(parts.query + parts.fragment).lower():
            raise BadAddress("this mail address names nobody, or wants to add a file")
    elif scheme == "file":
        return _own_file(s, host)
    else:
        raise BadAddress(f"addresses of the kind {scheme or s[:20]!r} are not opened")
    return quote(s, safe="%/:?#[]@!$&'()*+,;=-._~|")


def _own_file(url: str, host: str) -> str:
    """Only what the person sees in their own folder: not the system's files, and not the hidden folders, which hold keys
    and sign-ins. Nothing that would run."""
    if host not in ("", "localhost"):
        raise BadAddress("files of other computers are not opened")
    if "\0" in local(url):
        raise BadAddress("this is not a file")
    path, home = os.path.realpath(local(url)), os.path.realpath(Path.home())
    if path != home and not path.startswith(home + "/"):
        raise BadAddress("only files in the home folder are opened")
    if any(part.startswith(".") for part in path[len(home):].split("/")):
        raise BadAddress("hidden files are not opened")
    if not os.path.exists(path):
        raise BadAddress("there is no such file")
    from gi.repository import Gio
    kind = Gio.content_type_guess(path, None)[0]
    if not os.path.isdir(path) and any(Gio.content_type_is_a(kind, k) for k in (
            "application/x-executable", "application/x-sharedlib", "application/x-pie-executable", "application/x-desktop",
            "application/vnd.appimage", "application/x-java-archive", "application/x-ms-dos-executable", "application/vnd.microsoft.portable-executable")):
        raise BadAddress("programs are not started this way")
    return "file://" + quote(path)
