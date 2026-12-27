#!/usr/bin/env python3
"""A private virtual desktop: GNOME (or openbox) on a screen that exists only in memory.

Each desk has its own HOME, X server, session bus, system bus and process group, so nothing on it can show up
on, type into or switch off the desktop of the person who owns this computer. What runs on it may write only
to the desk's own folder and /tmp (see cage.py).

  desk.py start --name a [--wm gnome|openbox] [--size 3840x2160] [--scale 2] [--wallpaper FILE|#rrggbb]
                [--animations] [--no-a11y] [--portal]
  desk.py run   --name a [--bg] [--ai] -- cmd    run a command on that desktop; --ai: a Khubin that reaches the AI, see Desk.ai
  desk.py shot  --name a out.png                 save a picture of the virtual screen (.png or .jpg)
  desk.py env   --name a                         print its environment as KEY=VALUE lines
  desk.py killapp --name a chrome                end a program there, and only there (never use pkill)
  desk.py stop  --name a                         end everything on it and remove its folder
  desk.py list
  desk.py guard --pid 1234                       wait until that program has ended, then stop the desks it left running

`start` may be repeated: a running desk with the same options is left as it is.
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import re
import secrets
import select
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable, Iterator

HERE = Path(__file__).resolve().parent
CACHE = HERE / ".cache"
CAGE = HERE / "cage.py"
PROBE = HERE / "probe.py"
# Not inside the project: sockets live here, and a socket's path may not be longer than 107 bytes. A home
# without spaces is also what a real one looks like to the programs and to the AI.
ROOT = Path(os.environ.get("KHUBIN_DESKS") or f"/tmp/khubin-desks-{os.getuid()}")
# The bus asks the kernel here whether a program with a security profile (LibreOffice, Evince) may use it, and asking
# means writing. Without it those programs are cut off from accessibility.
APPARMOR = Path("/sys/kernel/security/apparmor/.access")
# Marks a home that the bench made and may empty again (see fixtures/home.py).
HOME_MARKER = ".khubin-bench-home"
COLOUR = "#2c2438"
LAYOUTS = ("us", "th")
DOCK = ("org.gnome.Nautilus", "google-chrome", "org.gnome.TextEditor", "libreoffice-calc", "libreoffice-writer",
        "org.gnome.Calculator", "org.gnome.Terminal", "org.gnome.Settings")
# Background services a test does not need. Together they take a dozen of the 128 inotify instances that Linux gives
# one user, and the person's own session needs those. Two of them would start the person's desktop programs (Claude,
# snaps) whenever somebody searches in the overview, and the keyring would ask for a password.
# The desktop portal cannot work in a cage: before it opens a file dialog for a program it looks at that program's
# /proc/PID/root, and the kernel denies this between two cages. Chrome then waited for a dialog that never came. Without
# the portal it opens its own; see _start_portal for the other way.
UNWANTED = re.compile(r"org\.gnome\.(evolution|OnlineAccounts|Identity|keyring|Shell\.CalendarServer|DejaDup|Rygel)|org\.freedesktop"
                      r"\.(Tracker3|portal\.(Tracker|Desktop|Documents)|secrets|impl\.portal\.(Secret|desktop))|org\.gtk\.vfs\.\w+VolumeMonitor"
                      r"|io\.snapcraft|com\.anthropic|com\.feral|org\.bluez|org\.gnome\.Nautilus\.Tracker3")
# Chrome would otherwise greet every new home with a welcome page, a keyring question and an update notice.
CHROME_FLAGS = ("--no-first-run", "--no-default-browser-check", "--password-store=basic",
                "--check-for-update-interval=31536000", "--disable-background-networking", "--disable-component-update",
                "--disable-sync", "--disable-features=Translate,OptimizationHints,MediaRouter")


class DeskError(RuntimeError):
    """Something about a virtual desktop went wrong; the message is for people."""


@dataclass(frozen=True)
class Options:
    wm: str = "gnome"
    size: str = "3840x2160"
    scale: int = 2
    a11y: bool = True
    animations: bool = False
    wallpaper: str = COLOUR
    portal: bool = False                    # Chrome's file dialogs come from the desktop portal, as on a real desktop


@contextlib.contextmanager
def _lock(path: Path) -> Iterator[None]:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


# ------------------------------------------------------------------ programs that may be missing


def tool(name: str) -> tuple[str, str]:
    """(path of a program, extra library folder or ""): the system's own, or a copy unpacked into .cache."""
    if found := shutil.which(name):
        return found, ""
    root = CACHE / "root"
    path = root / "usr/bin" / name
    if not path.exists():
        _fetch(name.lower(), root)
    if not path.exists():
        raise DeskError(f"{name} is not installed and could not be fetched. Install it: sudo apt install {name.lower()}")
    libs = next((str(p) for p in sorted((root / "usr/lib").glob("*-linux-gnu*")) if p.is_dir()), "")
    return str(path), libs


def _fetch(package: str, root: Path) -> None:
    """Download an Ubuntu package and whatever it needs that is missing here, without root."""
    with _lock(CACHE / "fetch.lock"):
        if (root / "usr/bin").exists() and any(p.name.lower() == package for p in (root / "usr/bin").iterdir()):
            return                                          # another desk fetched it while we waited
        plan = subprocess.run(["apt-get", "-s", "install", "--no-install-recommends", package], capture_output=True,
                              text=True, timeout=60)
        names = re.findall(r"^Inst (\S+)", plan.stdout, re.M)
        if not names:
            raise DeskError(f"apt does not know the package {package}: {plan.stderr.strip()[-300:]}")
        debs = CACHE / "debs"
        debs.mkdir(parents=True, exist_ok=True)
        print(f"fetching {', '.join(names)} into {CACHE}", file=sys.stderr, flush=True)
        got = subprocess.run(["apt-get", "download", *names], cwd=debs, capture_output=True, text=True, timeout=300)
        if got.returncode != 0:
            raise DeskError(f"could not download {package}: {got.stderr.strip()[-300:]}")
        for n in names:
            for deb in sorted(debs.glob(f"{n.split(':')[0]}_*.deb")):
                subprocess.run(["dpkg-deb", "-x", str(deb), str(root)], check=True, timeout=120)


# ------------------------------------------------------------------ one desktop


def _unit(name: str) -> str:
    """The name as part of a systemd unit: there a dash would mean "child of", so it is escaped."""
    return "khubindesk-" + name.replace("-", "\\x2d")


# Asks the brain that a desk's Khubin will load what it needs there. In a process of its own, because loading it may change the environment.
NEEDS = "import json, sys; from khubin.core import brain; m = sys.modules[brain.load().__module__]; print(json.dumps(getattr(m, 'on_a_desk', dict)()))"


class Desk:
    def __init__(self, state: dict):
        self.name: str = state["name"]
        self.env: dict[str, str] = state["env"]
        self.display: str = state["display"]
        self.options = Options(**state["options"])
        self.cgroup: str = state["cgroup"]
        self.dir = ROOT / self.name
        self.home = self.dir / "home"

    # ---- finding

    @staticmethod
    def _state(name: str) -> Path:
        return ROOT / name / "state.json"

    @classmethod
    def find(cls, name: str) -> "Desk | None":
        try:
            return cls(json.loads(cls._state(name).read_text()))
        except (FileNotFoundError, json.JSONDecodeError, KeyError, TypeError):
            return None

    @classmethod
    def load(cls, name: str) -> "Desk":
        desk = cls.find(name)
        if desk is None:
            raise DeskError(f"no desk called {name!r}")
        return desk

    @classmethod
    def all(cls) -> list["Desk"]:
        return [d for p in sorted(ROOT.glob("*/state.json")) if (d := cls.find(p.parent.name))]

    @property
    def size(self) -> tuple[int, int]:
        w, h = self.options.size.split("x")
        return int(w), int(h)

    # ---- running things on it

    def command(self, argv: Iterable[object], env: dict[str, str] | None = None, write: Iterable[Path] = ()) -> list[str]:
        """The command line that runs `argv` on this desk, in its process group and inside the cage."""
        argv = [str(a) for a in argv]
        folders = [str(self.dir), "/tmp", "/dev", "/proc", *(str(p) for p in write)]
        if APPARMOR.exists():
            folders.append(str(APPARMOR))
        job = json.dumps({"env": {**self.env, **(env or {})}, "write": folders}, sort_keys=True)
        path = self.dir / "jobs" / f"{hashlib.sha256(job.encode()).hexdigest()[:16]}.json"
        if not path.exists():
            part = path.with_suffix(f".{secrets.token_hex(3)}")
            part.write_text(job)
            part.replace(path)
        unit = _unit(self.name)
        return ["systemd-run", "--user", "--scope", "--quiet", "--collect", f"--slice={unit}.slice",
                f"--unit={unit}-{secrets.token_hex(4)}", f"--description=desk {self.name}: {Path(argv[0]).name}",
                "--", sys.executable, "-I", str(CAGE), str(path), *argv]

    def spawn(self, argv: Iterable[object], *, log: str = "apps", env: dict[str, str] | None = None,
              write: Iterable[Path] = (), cwd: Path | str | None = None, stdout: int | None = None) -> subprocess.Popen:
        """Start a program and leave it running."""
        with open(self.dir / "log" / f"{log}.log", "ab") as f:
            return subprocess.Popen(self.command(argv, env, write), stdin=subprocess.DEVNULL, stdout=stdout or f, stderr=f,
                                    cwd=cwd or self.home, start_new_session=True)

    def ai(self) -> dict:
        """Let the Khubin on this desk reach the AI: the file that KHUBIN_BRAIN names becomes the brain.py of its settings. Returns what that
        brain needs besides, for `spawn`: {"env": {...}, "write": [folders]}. It says so itself, in its function on_a_desk(); the bench looks
        into nothing of it. Give this to Khubin and to nothing else."""
        if named := os.environ.get("KHUBIN_BRAIN"):
            folder = self.home / ".config/khubin"
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            shutil.copyfile(named, folder / "brain.py")
        env = {k: v for k, v in os.environ.items() if k != "KHUBIN_HOME"} | {"XDG_CONFIG_HOME": str(self.home / ".config")}
        r = subprocess.run([sys.executable, "-c", NEEDS], cwd=HERE.parent, env=env, capture_output=True, text=True, timeout=60)
        if r.returncode != 0 and named:
            raise DeskError(f"{named} cannot be used: {r.stderr.strip()[-400:]}")
        return json.loads(r.stdout) if r.returncode == 0 else {}            # without any brain, Khubin itself has to say so

    def run(self, argv: Iterable[object], *, timeout: float = 30, **kw: object) -> subprocess.CompletedProcess:
        """Run a program to its end and return what it printed."""
        return subprocess.run(self.command(argv), stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              timeout=timeout, cwd=self.home, **kw)

    def probe(self, *args: object, input: str | None = None, timeout: float = 15) -> dict | list | None:
        """Ask probe.py something about the screen. It is our own code, so it needs no cage."""
        r = subprocess.run([sys.executable, "-I", str(PROBE), *map(str, args)], env=self.env, input=input,
                           capture_output=True, text=True, timeout=timeout)
        if r.returncode != 0:
            raise DeskError(f"probe {args[0]} failed: {r.stderr.strip()[-400:]}")
        return json.loads(r.stdout) if r.stdout.strip() else None

    def shot(self, out: Path | str, max_size: str = "") -> None:
        self.probe("shot", Path(out).resolve(), *([max_size] if max_size else []))

    def dconf(self, *args: str, input: str | None = None) -> str:
        """Read or change this desk's GNOME settings."""
        r = subprocess.run(["dconf", *args], env=self.env, input=input, text=True, capture_output=True, timeout=20)
        if r.returncode != 0:
            raise DeskError(f"dconf {args[0]} failed: {r.stderr.strip()[-300:]}")
        return r.stdout

    # ---- its processes

    def processes(self) -> list[tuple[int, str]]:
        """(pid, program name) of everything on this desk. The person's own programs can never be in this list."""
        return members(self.cgroup)

    def memory(self) -> int:
        """Bytes that its programs hold, without what the kernel only keeps to read files faster."""
        try:
            stat = dict(line.split() for line in Path(f"/sys/fs/cgroup{self.cgroup}/memory.stat").read_text().splitlines())
        except (OSError, ValueError):
            return 0
        return int(stat.get("anon", 0)) + int(stat.get("shmem", 0))

    def end(self, pids: Iterable[int], grace: float = 2.0) -> int:
        """Ask these processes of the desk to leave, then make them. Returns how many there were."""
        left = set(pids) & {p for p, _ in self.processes()}
        n = len(left)
        for sig, wait in ((signal.SIGTERM, grace), (signal.SIGKILL, 2.0)):
            for pid in left:
                try:
                    os.kill(pid, sig)
                except ProcessLookupError:
                    pass
                except PermissionError:             # Evince has a security profile that takes signals from few; it goes with its window
                    for w in [w for w in self.probe("windows") if w["pid"] == pid]:
                        self.probe("window", "close", w["id"])
            until = time.monotonic() + wait
            while left and time.monotonic() < until:
                time.sleep(0.05)
                left &= {p for p, _ in self.processes()}
            if not left:
                break
        return n

    def alive(self) -> bool:
        """True while the screen, the bus and the window manager all run."""
        wm = "gnome-shell" if self.options.wm == "gnome" else "openbox"
        return {"Xvfb", "dbus-daemon", wm} <= {c for _, c in self.processes()}

    def stop(self) -> None:
        _stop(self.name, self.cgroup, self.display)


def members(cgroup: str) -> list[tuple[int, str]]:
    """(pid, program name) of everything in a process group of the kernel and in the groups below it."""
    out = []
    for f in Path("/sys/fs/cgroup" + cgroup).rglob("cgroup.procs") if cgroup else ():
        with contextlib.suppress(OSError):
            for pid in f.read_text().split():
                with contextlib.suppress(OSError):
                    out.append((int(pid), Path(f"/proc/{pid}/comm").read_text().strip()))
    return out


def _systemctl(*args: str, timeout: float = 20) -> subprocess.CompletedProcess:
    return subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=timeout)


def _stop(name: str, cgroup: str = "", display: str = "") -> None:
    slice_ = _unit(name) + ".slice"
    for sig, wait in (("SIGTERM", 1.5), ("SIGKILL", 5.0)):
        _systemctl("kill", f"--signal={sig}", slice_)
        until = time.monotonic() + wait
        while cgroup and time.monotonic() < until and _busy(cgroup):
            time.sleep(0.05)
        if cgroup and not _busy(cgroup):
            break
    _systemctl("stop", slice_)
    if display:
        n = display.lstrip(":")
        for left in (f"/tmp/.X11-unix/X{n}", f"/tmp/.X{n}-lock"):
            Path(left).unlink(missing_ok=True)
    shutil.rmtree(ROOT / name, ignore_errors=True)
    if (ROOT / name).exists():
        time.sleep(0.3)                     # a program was still writing its last file while it was ended
        shutil.rmtree(ROOT / name, ignore_errors=True)


def _busy(cgroup: str) -> bool:
    try:
        return "populated 1" in Path(f"/sys/fs/cgroup{cgroup}/cgroup.events").read_text()
    except OSError:
        return False


# ------------------------------------------------------------------ no desk outlives the program that needed it


def _process(pid: int) -> str:
    """A process, so that a later one with the same number is not taken for it."""
    return f"{pid} {Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[19]}"


def in_use(name: str) -> bool:
    """Whether a running program other than this one needs the desk of this name."""
    try:
        who = (ROOT / name / "owner").read_text()
        return who == _process(int(who.split()[0])) and who != _process(os.getpid())
    except (OSError, ValueError, IndexError):
        return False


def disown(name: str) -> None:
    """Leave this desk running although the program that started it ends."""
    (ROOT / name / "owner").unlink(missing_ok=True)


_guarded: set[str] = set()


def _call_guard(owner: int) -> None:
    """A closed terminal or `timeout` must not leave desktops behind, and neither must a kill that nobody hears of."""
    if (who := _process(owner)) not in _guarded:
        _guarded.add(who)
        subprocess.Popen([sys.executable, "-I", __file__, "guard", "--pid", str(owner)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)


def guard(pid: int) -> None:
    """Wait until the program has ended, however it did, and stop every desk that still belongs to it."""
    try:
        who, fd = _process(pid), os.pidfd_open(pid)
    except (OSError, IndexError):
        return
    select.select([fd], [], [])
    for f in ROOT.glob("*/owner"):
        name = f.parent.name
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            if f.read_text() == who:
                with _lock(ROOT / f".{name}.lock"):
                    old = Desk.find(name)
                    _stop(name, old.cgroup if old else "", old.display if old else "")


# ------------------------------------------------------------------ starting


def _base_env(d: Path, options: Options) -> dict[str, str]:
    home = d / "home"
    keep = {k: os.environ[k] for k in ("LANG", "USER", "LOGNAME", "SHELL") if k in os.environ}
    return {
        **keep,
        "PATH": f"{d / 'bin'}:{os.environ.get('PATH', '/usr/bin:/bin')}",
        "HOME": str(home),
        "TMPDIR": str(d / "tmp"),
        "XDG_RUNTIME_DIR": str(d / "run"),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_DATA_HOME": str(home / ".local/share"),
        "XDG_CACHE_HOME": str(home / ".cache"),
        "XDG_STATE_HOME": str(home / ".local/state"),
        "XDG_SESSION_TYPE": "x11",
        "XDG_CURRENT_DESKTOP": "ubuntu:GNOME",
        "XDG_SESSION_DESKTOP": "ubuntu",
        "DESKTOP_SESSION": "ubuntu",
        "GNOME_SHELL_SESSION_MODE": "ubuntu",
        "XDG_DATA_DIRS": "/usr/share/ubuntu:/usr/share/gnome:/usr/local/share:/usr/share",      # snaps cannot run here
        "XAUTHORITY": str(d / "Xauthority"),
        "DBUS_SESSION_BUS_ADDRESS": f"unix:path={d / 'run/bus'}",
        # An empty system bus of its own. On the real one, "Suspend" in this desktop's menu would suspend the
        # computer, and its settings window could change the real network.
        "DBUS_SYSTEM_BUS_ADDRESS": f"unix:path={d / 'run/system_bus'}",
        "LIBGL_ALWAYS_SOFTWARE": "1",
        "GALLIUM_DRIVER": "llvmpipe",
        "__GLX_VENDOR_LIBRARY_NAME": "mesa",
        "LP_NUM_THREADS": "4",
        # As in the person's own session: text goes through ibus, and GTK 3 programs load the accessibility bridge.
        "XMODIFIERS": "@im=ibus",
        "QT_IM_MODULE": "ibus",
        "GTK_MODULES": "gail:atk-bridge",
        "NO_AT_BRIDGE": "0",
        "GTK_A11Y": "atspi",
        "QT_ACCESSIBILITY": "1",
        "GDK_BACKEND": "x11",
        "QT_QPA_PLATFORM": "xcb",
        "MOZ_ENABLE_WAYLAND": "0",
        "DESK_NAME": d.name,
        # GNOME's newer programs ask the portal whether the desktop is dark, and stay light when there is none.
        **({} if options.portal else {"ADW_DISABLE_PORTAL": "1"}),
    }


SYSTEM_BUS = """<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig><type>system</type><listen>unix:path={path}</listen><auth>EXTERNAL</auth>
<policy context="default"><allow user="*"/><allow own="*"/><allow send_destination="*" eavesdrop="true"/>
<allow eavesdrop="true"/></policy></busconfig>
"""


def _settings(o: Options) -> str:
    """The desktop's settings as `dconf load` reads them: close to the person's own GNOME, minus what disturbs a test."""
    if o.wallpaper.startswith("#"):
        picture = f"picture-options='none'\nprimary-color='{o.wallpaper}'"
    else:
        uri = Path(o.wallpaper).resolve().as_uri()
        picture = f"picture-options='zoom'\npicture-uri='{uri}'\npicture-uri-dark='{uri}'"
    dock = [f"{n}.desktop" for n in DOCK if Path(f"/usr/share/applications/{n}.desktop").exists()]
    flag = {True: "true", False: "false"}
    return f"""[org/gnome/desktop/interface]
toolkit-accessibility={flag[o.a11y]}
scaling-factor=uint32 {o.scale}
color-scheme='prefer-dark'
gtk-theme='Yaru-dark'
icon-theme='Yaru-dark'
font-name='Ubuntu Sans 11'
enable-animations={flag[o.animations]}

[org/gnome/desktop/background]
{picture}

[org/gnome/desktop/input-sources]
sources=[{', '.join(f"('xkb', '{x}')" for x in LAYOUTS)}]

[org/gnome/desktop/screensaver]
lock-enabled=false

[org/gnome/desktop/session]
idle-delay=uint32 0

[org/gnome/desktop/notifications]
show-banners=false

[org/gnome/shell]
welcome-dialog-last-shown-version='999'
favorite-apps={dock!r}
"""


def _wait(what: str, ready, seconds: float, log: Path | None = None) -> None:
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if ready():
            return
        time.sleep(0.05)
    tail = log.read_text(errors="replace")[-1500:] if log and log.exists() else ""
    raise DeskError(f"{what} did not come up within {seconds:g} s\n{tail}")


def _start_screen(desk: Desk) -> None:
    """Start Xvfb on a free display number, high enough to stay clear of real screens."""
    xvfb, libs = tool("Xvfb")
    o, d = desk.options, desk.dir
    log = d / "log/xvfb.log"
    with _lock(ROOT / "display.lock"):
        for n in range(200, 400):
            if Path(f"/tmp/.X11-unix/X{n}").exists() or Path(f"/tmp/.X{n}-lock").exists():
                continue
            subprocess.run(["xauth", "-q", "-f", desk.env["XAUTHORITY"], "add", f":{n}", "MIT-MAGIC-COOKIE-1",
                            secrets.token_hex(16)], check=True, capture_output=True, timeout=10)
            p = desk.spawn([xvfb, f":{n}", "-screen", "0", f"{o.size}x24", "-dpi", 96 * o.scale, "-auth",
                            desk.env["XAUTHORITY"], "-nolisten", "tcp", "+extension", "GLX", "+extension", "RANDR",
                            "+extension", "XTEST", "+extension", "Composite", "+extension", "DAMAGE", "-noreset"],
                           log="xvfb", env={"LD_LIBRARY_PATH": libs} if libs else None)
            _wait("the virtual screen", lambda: Path(f"/tmp/.X11-unix/X{n}").exists() or p.poll() is not None, 10, log)
            if p.poll() is None:
                desk.display = desk.env["DISPLAY"] = f":{n}"
                return
        raise DeskError(f"no free display number between 200 and 399\n{log.read_text(errors='replace')[-800:]}")


def _chrome_entry(d: Path) -> None:
    """Make every way of starting Chrome on this desk (dock, search, terminal) use CHROME_FLAGS."""
    system = Path("/usr/share/applications/google-chrome.desktop")
    if not system.exists():
        return
    flags = " ".join(CHROME_FLAGS)
    text = re.sub(r"^(Exec=\S+)", rf"\1 {flags}", system.read_text(), flags=re.M)
    apps = d / "home/.local/share/applications"
    apps.mkdir(parents=True, exist_ok=True)
    (apps / system.name).write_text(text)
    for name in ("google-chrome", "google-chrome-stable"):
        script = d / "bin" / name
        script.write_text(f'#!/bin/sh\nexec /usr/bin/google-chrome-stable {flags} "$@"\n')
        script.chmod(0o755)


def _user_folders(d: Path) -> None:
    """What xdg-user-dirs does at a first login: file dialogs and the file manager list these folders."""
    names = {"DESKTOP": "Desktop", "DOWNLOAD": "Downloads", "TEMPLATES": "Templates", "PUBLICSHARE": "Public",
             "DOCUMENTS": "Documents", "MUSIC": "Music", "PICTURES": "Pictures", "VIDEOS": "Videos"}
    for folder in names.values():
        (d / "home" / folder).mkdir(parents=True, exist_ok=True)
    (d / "home/.config/user-dirs.dirs").write_text("".join(f'XDG_{k}_DIR="$HOME/{v}"\n' for k, v in names.items()))
    (d / "home/.config/user-dirs.locale").write_text("en_US")
    # The system's own choice may be a snap, and those refuse to run with a home outside /home.
    web = ("text/html", "x-scheme-handler/http", "x-scheme-handler/https")
    (d / "home/.config/mimeapps.list").write_text("[Default Applications]\n" + "".join(f"{m}=google-chrome.desktop\n" for m in web))
    (d / "home" / HOME_MARKER).touch()


def _start_portal(desk: Desk) -> None:
    """The desktop portal, for desks that want the same file dialogs as a real desktop.

    It is the one service that has to run outside the cage (see UNWANTED). It draws nothing itself: the dialogs belong to
    its helpers, which the bus starts inside. The part of it that starts programs is switched off, so nothing gets out.
    """
    conf = desk.home / ".config/xdg-desktop-portal/portals.conf"
    conf.parent.mkdir(parents=True, exist_ok=True)
    conf.write_text("[preferred]\ndefault=gnome;gtk;\norg.freedesktop.impl.portal.AppChooser=none\norg.freedesktop.impl.portal.Secret=none\n")
    unit = _unit(desk.name)
    with open(desk.dir / "log/portal.log", "ab") as log:
        subprocess.Popen(["systemd-run", "--user", "--scope", "--quiet", "--collect", f"--slice={unit}.slice", f"--unit={unit}-{secrets.token_hex(4)}",
                          "--", "/usr/bin/env", "-i", *(f"{k}={v}" for k, v in desk.env.items()), "/usr/libexec/xdg-desktop-portal"],
                         stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)


def _mask_services(d: Path, portal: bool) -> None:
    folder = d / "run/dbus-1/services"
    for f in (folder.parent, folder):
        f.mkdir(mode=0o700)                  # the bus ignores this folder when others could read it
    for f in Path("/usr/share/dbus-1/services").glob("*.service"):
        if UNWANTED.match(f.stem) and not (portal and ".impl.portal.desktop." in f.stem):
            (folder / f.name).write_text(f"[D-BUS Service]\nName={f.stem}\nExec=/bin/false\n")


def inotify_use() -> tuple[int, int]:
    """(in use, allowed) file-watching instances of this user. Every desk and the person's own session share them,
    and a program that gets none misses new files or, like the desktop icons, does not start."""
    limit = int(Path("/proc/sys/fs/inotify/max_user_instances").read_text())
    used = 0
    for fds in Path("/proc").glob("[0-9]*/fd"):
        with contextlib.suppress(OSError):
            for fd in fds.iterdir():
                with contextlib.suppress(OSError):
                    used += "inotify" in os.readlink(fd)
    return used, limit


def _limit(name: str) -> str:
    """Create the desk's process group with a ceiling, so that a runaway program cannot take the whole computer.
    Returns its cgroup path."""
    slice_ = _unit(name) + ".slice"
    r = _systemctl("start", slice_)
    if r.returncode != 0:
        raise DeskError(f"systemd --user is needed to keep the virtual desktop apart from the real one: {r.stderr.strip()}")
    _systemctl("set-property", "--runtime", slice_, "MemoryMax=9G", "TasksMax=6000", "CPUWeight=50")
    return _systemctl("show", "-p", "ControlGroup", "--value", slice_).stdout.strip()


def start(name: str = "main", options: Options = Options(), owner: int = 0) -> tuple[Desk, bool]:
    """Return a running desk with these options, and whether it was running already.

    `owner` is the program that needs it: `guard` stops the desk when that one is gone.
    """
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,24}", name):
        raise DeskError("a desk's name is 1 to 24 letters, digits, - or _")
    if not re.fullmatch(r"\d{3,5}x\d{3,5}", options.size):
        raise DeskError("--size looks like 3840x2160")
    if not options.wallpaper.startswith("#") and not Path(options.wallpaper).is_file():
        raise DeskError(f"no such wallpaper: {options.wallpaper}")
    with _lock(ROOT / f".{name}.lock"):
        if owner and in_use(name):
            raise DeskError(f"the desk {name} belongs to another running program; choose another name")
        if owner:
            _call_guard(owner)
        old = Desk.find(name)
        if old and old.options == options and old.alive():
            if owner:
                (old.dir / "owner").write_text(_process(owner))
            return old, True
        _stop(name, old.cgroup if old else "", old.display if old else "")
        try:
            return _start(name, options, owner), False
        except (DeskError, OSError, subprocess.SubprocessError) as e:
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                _stop(name)
            raise e if isinstance(e, DeskError) else DeskError(f"could not start desk {name}: {e}") from e


def _start(name: str, options: Options, owner: int = 0) -> Desk:
    d = ROOT / name
    for sub in ("home/.config", "home/.local/share", "home/.cache", "home/.local/state", "run", "log", "tmp", "bin", "jobs"):
        (d / sub).mkdir(parents=True, exist_ok=True)
    if owner:
        (d / "owner").write_text(_process(owner))
    os.chmod(d, 0o700)
    os.chmod(d / "run", 0o700)
    desk = Desk({"name": name, "env": _base_env(d, options), "display": "", "options": asdict(options),
                 "cgroup": _limit(name)})
    _start_screen(desk)
    _chrome_entry(d)
    _user_folders(d)
    _mask_services(d, options.portal)

    conf = d / "system-bus.conf"
    conf.write_text(SYSTEM_BUS.format(path=d / "run/system_bus"))
    desk.spawn(["dbus-daemon", "--nofork", "--nopidfile", f"--config-file={conf}"], log="dbus")
    desk.spawn(["dbus-daemon", "--session", "--nofork", "--nopidfile", f"--address={desk.env['DBUS_SESSION_BUS_ADDRESS']}"],
               log="dbus")
    _wait("the session bus", lambda: (d / "run/bus").exists() and (d / "run/system_bus").exists(), 10, d / "log/dbus.log")
    desk.dconf("load", "/", input=_settings(options))

    # Remembered before the slow part, so that `stop` can clean up whatever happens next.
    Desk._state(name).write_text(json.dumps({
        "name": name, "display": desk.display, "options": asdict(options), "cgroup": desk.cgroup, "env": desk.env,
        "wm": options.wm, "size": options.size, "scale": options.scale}, indent=1))
    if options.portal:
        _start_portal(desk)
    if options.wm == "gnome":
        desk.spawn(["/usr/libexec/gsd-xsettings"], log="gsd-xsettings")
        desk.spawn(["gnome-shell", "--x11"], log="wm")
    else:
        openbox, libs = tool("openbox")
        root = CACHE / "root"                       # a copy of our own also needs its own menu and theme, or it leaves at once
        desk.spawn([openbox], log="wm", env={"LD_LIBRARY_PATH": libs, "XDG_CONFIG_DIRS": str(root / "etc/xdg"),
                                             "XDG_DATA_DIRS": f"{root / 'usr/share'}:{desk.env['XDG_DATA_DIRS']}"} if libs else None)
        desk.run(["xsetroot", "-solid", options.wallpaper if options.wallpaper.startswith("#") else COLOUR])

    def managed() -> bool:
        r = subprocess.run(["xprop", "-root", "_NET_SUPPORTING_WM_CHECK"], env=desk.env, capture_output=True, text=True, timeout=10)
        return "window id" in r.stdout

    _wait(f"{options.wm}", managed, 40, d / "log/wm.log")
    if options.wm == "gnome":
        # The shell manages windows a moment before its panel, dock and desktop icons are there.
        try:
            _wait("the desktop icons", lambda: any(w["kind"] == "desktop" for w in desk.probe("windows")), 12)
        except DeskError:
            used, limit = inotify_use()
            why = f"{used} of the {limit} inotify instances of this user are taken; stop other desks" if used > limit - 5 else \
                f"see {d / 'log/wm.log'}"
            print(f"desk {name}: running, but without icons on its desktop: {why}", file=sys.stderr)
        time.sleep(0.5)
        # Switched off until now because the shell complains at every start that there is no login screen.
        desk.dconf("write", "/org/gnome/desktop/notifications/show-banners", "true")
    return desk


# ------------------------------------------------------------------ command line


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def command(name: str, **kw: object) -> argparse.ArgumentParser:
        p = sub.add_parser(name, **kw)
        p.add_argument("--name", default="main")
        return p

    p = command("start")
    p.add_argument("--wm", default="gnome", choices=["gnome", "openbox"])
    p.add_argument("--size", default="3840x2160")
    p.add_argument("--scale", type=int, default=2)
    p.add_argument("--wallpaper", default=COLOUR, help="a picture file or a colour such as #2c2438")
    p.add_argument("--no-a11y", dest="a11y", action="store_false")
    p.add_argument("--animations", action="store_true")
    p.add_argument("--portal", action="store_true", help="file dialogs through the desktop portal, as on a real desktop")
    command("env")
    command("stop")
    command("killapp").add_argument("comm", help="process name, e.g. chrome")
    p = command("run")
    p.add_argument("--bg", action="store_true", help="do not wait for the command")
    p.add_argument("--ai", action="store_true", help="give it the brain that KHUBIN_BRAIN names and what that needs (for Khubin only)")
    p.add_argument("rest", nargs=argparse.REMAINDER)
    command("shot").add_argument("out")
    sub.add_parser("list")
    sub.add_parser("guard").add_argument("--pid", type=int, required=True)
    a = ap.parse_args()
    try:
        return _main(a)
    except DeskError as e:
        print(f"desk: {e}", file=sys.stderr)
        return 1


def _main(a: argparse.Namespace) -> int:
    if a.cmd == "start":
        o = Options(a.wm, a.size, a.scale, a.a11y, a.animations, a.wallpaper, a.portal)
        desk, reused = start(a.name, o)
        print(json.dumps({"ok": True, "display": desk.display, "wm": o.wm, "reused": reused, "home": str(desk.home)}))
    elif a.cmd == "stop":
        old = Desk.find(a.name)
        with _lock(ROOT / f".{a.name}.lock"):
            _stop(a.name, old.cgroup if old else "", old.display if old else "")
        (ROOT / f".{a.name}.lock").unlink(missing_ok=True)
        print(f"stopped {a.name}")
    elif a.cmd == "guard":
        guard(a.pid)
    elif a.cmd == "list":
        for d in Desk.all():
            print(d.name, d.display, d.options.wm, d.options.size, f"x{d.options.scale}", "" if d.alive() else "(dead)")
    elif a.cmd == "env":
        for k, v in Desk.load(a.name).env.items():
            print(f"{k}={v}")
    elif a.cmd == "killapp":
        desk = Desk.load(a.name)
        # the kernel keeps only 15 letters of a program's name
        n = desk.end([pid for pid, comm in desk.processes() if comm == a.comm[:15]])
        print(f"ended {n} {a.comm} process(es) in desk {a.name}")
    elif a.cmd == "shot":
        Desk.load(a.name).shot(a.out)
    elif a.cmd == "run":
        rest = a.rest[1:] if a.rest[:1] == ["--"] else a.rest
        if not rest:
            raise DeskError("nothing to run: desk.py run --name a -- command")
        desk = Desk.load(a.name)
        extra = desk.ai() if a.ai else {}
        if a.bg:
            print(desk.spawn(rest, **extra).pid)
        else:
            return subprocess.run(desk.command(rest, **extra)).returncode
    return 0


if __name__ == "__main__":
    sys.exit(main())
