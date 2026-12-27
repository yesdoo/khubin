"""Installed programs and their windows: which belongs to which, which one the person has chosen for something, and starting them."""
from __future__ import annotations

import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Sequence

from ..apps import ON_ITS_WAY
from .apps_files import Program, command
from .lock import call
from .windows import Window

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
CODE = ("application/x-executable", "application/x-sharedlib", "application/x-pie-executable", "application/x-desktop",
        "application/vnd.appimage", "application/x-java-archive", "application/x-ms-dos-executable", "application/vnd.microsoft.portable-executable")


# ------------------------------------------------------------------ which one


def owners(w: Window, all_: dict[str, Program]) -> set[str]:
    """The ids of the programs a window can belong to. Whoever claims its class in the desktop file comes before those
    that are only called the same, so that a window of LibreOffice Writer is not taken for one of Calc."""
    if w.app_id in all_:
        return {w.app_id}
    called = {w.cls.lower(), w.instance.lower()} - {""}
    if len(called) > 1 and CHROMIUM.match(w.cls):
        called.remove(w.cls.lower())    # a site that runs as a program of its own is not the browser
    claimed = {p.id for p in all_.values() if p.wm_class.lower() in called}
    return claimed or {p.id for p in all_.values() if called & {p.id.lower(), p.id.lower().rsplit(".", 1)[-1], p.runs.lower()}}


def default_for(what: str) -> str:
    """The id of the program the person has chosen for a kind of address, a type of file or a file, "" when there is none."""
    from gi.repository import Gio
    app = Gio.AppInfo.get_default_for_type(_type_of(what) if what.startswith("/") else what if "/" in what else "x-scheme-handler/" + what, False)
    return (app.get_id() or "").removesuffix(".desktop") if app else ""


def runs_code(path: str) -> bool:
    from gi.repository import Gio
    kind = _type_of(path)
    return any(Gio.content_type_is_a(kind, k) for k in CODE)


def _type_of(path: str) -> str:
    from gi.repository import Gio
    return "inode/directory" if os.path.isdir(path) else Gio.content_type_guess(path, None)[0]


# ------------------------------------------------------------------ starting


def start(p: Program, urls: Sequence[str] = (), new: bool = False, failed: Callable[[], None] = lambda: None) -> None:
    """See System.start. Raises ValueError as well when the desktop file makes no sense."""
    if not (p.dbus and not new and _wake(p, urls)):
        _run(_command(p, urls, new), p, failed)


def _command(p: Program, urls: Sequence[str] = (), new: bool = False) -> list[str]:
    # A browser that is running already ignores the option.
    chromium = CHROMIUM.match(p.runs) or p.runs == "flatpak" and CHROMIUM_FLATPAK.search(p.exec)
    argv = command(p, p.new_window if new and p.new_window else p.exec, urls, [READABLE] if chromium else [])
    return [*_terminal(p), *argv] if p.terminal else argv


def _wake(p: Program, urls: Sequence[str]) -> bool:
    """Start a program, or tell it to show itself, with a message on the session bus. False when that is not possible."""
    from gi.repository import Gio, GLib
    if not Gio.dbus_is_name(p.id):
        return False                        # GLib would complain, but tell us nothing
    outcome: list[str] = []

    def ask() -> None:
        method, args = ("Open", GLib.Variant("(asa{sv})", (urls, {}))) if urls else ("Activate", GLib.Variant("(a{sv})", ({},)))
        try:
            call(p.id, "/" + p.id.replace(".", "/").replace("-", "_"), "org.freedesktop.Application", method, args, 20)
        except GLib.Error as e:
            outcome.append(e.message)

    # Some answer only when they have finished starting. An error comes at once, and only that is worth waiting for.
    t = threading.Thread(target=ask, name="wake", daemon=True)
    t.start()
    t.join(PATIENCE)
    if outcome:
        print(f"apps: {p.id} cannot be started over the bus ({outcome[0]}); trying its command", file=sys.stderr)
    return not outcome


def _terminal(p: Program) -> tuple[str, ...]:
    for t in TERMINALS:
        if shutil.which(t[0]):
            return t
    raise OSError("there is no terminal that it could run in")


def _run(argv: list[str], p: Program, failed: Callable[[], None]) -> None:
    """Start a command that lives on when Khubin ends."""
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
    threading.Thread(target=_see_off, args=(proc, p, failed), name="app", daemon=True).start()


def _see_off(proc: subprocess.Popen, p: Program, failed: Callable[[], None]) -> None:
    """Without somebody who waits for its end, a program that has ended stays in the process list."""
    begun = time.monotonic()
    if (code := proc.wait()) and time.monotonic() - begun < ON_ITS_WAY:
        failed()
        print(f"apps: {p.id} ended at once with code {code}", file=sys.stderr, flush=True)


def _set_apart(pid: int, p: Program) -> None:
    """Give the program a place of its own in systemd, as GNOME does for what it starts. Otherwise it would count as a
    part of Khubin: it would end with it, and when memory runs out both would be ended together."""
    if not Path(os.environ.get("XDG_RUNTIME_DIR", "/nowhere"), "systemd/private").exists():
        return                              # no systemd in this session
    from gi.repository import GLib
    name = "".join(c if c.isascii() and c.isalnum() or c in "._" else f"\\x{b:02x}" for c in p.id for b in c.encode()[:1])
    unit = f"app-khubin-{name}-{secrets.token_hex(4)}.scope"
    v = GLib.Variant
    try:
        call("org.freedesktop.systemd1", "/org/freedesktop/systemd1", "org.freedesktop.systemd1.Manager", "StartTransientUnit",
             v("(ssa(sv)a(sa(sv)))", (unit, "fail", [("PIDs", v("au", [pid])), ("Slice", v("s", "app.slice")),
                                                     ("Description", v("s", p.name)), ("CollectMode", v("s", "inactive-or-failed"))], [])), 1)
        # The answer comes before it is done. A program that ends sooner would leave an empty unit behind for good.
        until = time.monotonic() + 0.3
        while unit not in Path(f"/proc/{pid}/cgroup").read_text() and time.monotonic() < until:
            time.sleep(0.002)
    except (GLib.Error, OSError) as e:
        print(f"apps: {p.id} runs as a part of Khubin: {e}", file=sys.stderr)
