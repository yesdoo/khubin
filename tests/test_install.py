"""install.sh, run for real in a home folder that is made up, without the network. The packages are stand-ins, and GitHub is a
folder with a small server in front of it."""
import functools
import hashlib
import http.server
import io
import json
import os
import re
import shutil
import subprocess
import tarfile
import threading
import time
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from khubin.host import installer_linux

PROJECT = Path(__file__).resolve().parents[1]
OURS, THEIRS = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
PIP = next(iter(sorted(Path("/usr/share/python-wheels").glob("pip-*.whl"))), None)          # Ubuntu's own


def public(key):
    return key.public_key().public_bytes_raw().hex()


class Computer:
    """Somebody whose folders have spaces and Thai letters in their names."""

    def __init__(self, folder: Path):
        self.project, self.home = folder / "โปรเจกต์ ของ ฉัน", folder / "บ้าน ของฉัน"
        for d in (self.project / "packaging/linux", self.home, folder / "run"):
            d.mkdir(parents=True)
        shutil.copytree(PROJECT / "khubin", self.project / "khubin", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(PROJECT / "install.sh", self.project)
        self.needs("")
        self.app = self.home / ".local/share/khubin"
        self.command, self.menu = self.home / ".local/bin/khubin", self.home / ".local/share/applications/khubin.desktop"
        # Its own runtime folder, or "khubin quit" would reach a Khubin that the person at this computer is using.
        self.env = {"PATH": "/usr/bin:/bin", "HOME": str(self.home), "XDG_RUNTIME_DIR": str(folder / "run"), "PIP_NO_INDEX": "1", "LC_ALL": "C.UTF-8"}

    def needs(self, packages: str) -> None:
        (self.project / "packaging/linux/requirements.txt").write_text(packages + "\n")

    def is_now(self, version: str) -> None:
        """What the project's folder holds."""
        f = self.project / "khubin/__init__.py"
        f.write_text(re.sub(r'__version__ = "[^"]*"', f'__version__ = "{version}"', f.read_text()))

    def install(self, *options: str, script: Path | None = None, stdin: str | None = None) -> subprocess.CompletedProcess:
        command = ["bash", "-s", "--", *options] if stdin else [script or self.project / "install.sh", *options]
        return subprocess.run(command, input=stdin, env=self.env, cwd="/", capture_output=True, text=True, timeout=120)

    def version(self) -> str:
        """Asked for in the project's folder, where one is after the installation. It holds a version of its own."""
        return subprocess.run([self.command, "--version"], env=self.env, cwd=self.project, capture_output=True, text=True, timeout=30).stdout.strip()

    def versions(self) -> list[str]:
        return sorted(p.name.rpartition("-")[0] for p in (self.app / "versions").iterdir())


@pytest.fixture(scope="module")
def computer(tmp_path_factory):
    if subprocess.run(["/usr/bin/python3", "-c", "import dbus, ensurepip, PIL, gi"], env={**os.environ, "PYTHONPATH": ""}, capture_output=True).returncode:
        pytest.skip("this computer lacks the Ubuntu packages that Khubin needs")
    return Computer(tmp_path_factory.mktemp("install"))


# One after the other these tell the life of one installation.


def test_an_unknown_option_installs_nothing(computer):
    r = computer.install("--unistall")
    assert r.returncode == 2 and "--uninstall" in r.stdout and not computer.app.exists()


def test_it_is_there_at_once_and_says_whether_it_can_run(computer):
    """Ten minutes of a terminal with 680 MB went before the first look at it, for something that Khubin fetches while they go on. And what belongs to the first
    start, an AI and the speech recognition, stood there as three things to fix."""
    r = computer.install()
    assert r.returncode == 0 and "Done." in r.stdout and "✗" not in r.stdout, r.stderr
    assert computer.version().startswith("Khubin ") and f'Exec="{computer.command}"' in computer.menu.read_text()
    computer.env |= {"DISPLAY": ":77", "XDG_SESSION_TYPE": "wayland", "WAYLAND_DISPLAY": "wayland-0"}
    r = computer.install()
    for name in ("DISPLAY", "XDG_SESSION_TYPE", "WAYLAND_DISPLAY"):
        del computer.env[name]
    assert r.returncode == 0 and r.stdout.count("✗") == 1 and "Ubuntu on Xorg" in r.stdout, r.stdout + r.stderr


def test_what_the_first_versions_had_beside_the_new_place_goes(computer):
    """Their environment alone had 200 MB. What was fetched stays."""
    for name in ("app/khubin/x.py", "venv/bin/python", "models/ears/tokens.txt"):
        (computer.app / name).parent.mkdir(parents=True, exist_ok=True)
        (computer.app / name).touch()
    assert computer.install().returncode == 0
    assert len(computer.versions()) == 1, "the older one has gone"
    assert sorted(p.name for p in computer.app.iterdir()) == ["current", "lock", "models", "versions"] and (computer.app / "models/ears/tokens.txt").exists()


def test_an_update_that_fails_leaves_the_older_version_alone(computer):
    """There was no internet when the packages of the new version were to be fetched, and the older one had gone already."""
    before = computer.version()
    computer.is_now("7.7")
    computer.needs("a-package-that-only-the-new-version-needs==1.0 --hash=sha256:" + "0" * 64)
    r = computer.install()
    assert r.returncode and "Not finished" in r.stderr and computer.version() == before and len(computer.versions()) == 1
    computer.needs("")
    assert computer.install().returncode == 0 and computer.version() == "Khubin 7.7" and computer.versions() == ["7.7"]


def test_packages_without_a_checksum_are_not_installed(computer):
    computer.needs(f"pip @ file://{PIP}")
    r = computer.install()
    computer.needs("")
    assert r.returncode and "hash" in r.stderr and len(computer.versions()) == 1


# ---------------------------------------------------------------- from a release


class GitHub:
    """The page with the releases: `releases` is a folder."""

    def __init__(self, folder: Path):
        self.folder = folder
        quiet = type("Quiet", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None})
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(quiet, directory=str(folder)))
        self.site = f"http://127.0.0.1:{self.server.server_port}/releases"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def release(self, computer: Computer, version: str, key=OURS) -> Path:
        """What the project's folder holds now, as tools/release.py and packaging/linux/build.py would publish it."""
        computer.is_now(version)
        packed = io.BytesIO()
        with tarfile.open(fileobj=packed, mode="w:gz") as tar:
            tar.add(computer.project, "khubin")
            tar.add(PIP, f"khubin/{PIP.name}")
        data = packed.getvalue()
        text = json.dumps({"version": version, "files": {"linux": {"name": "Khubin-linux.tar.gz", "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}}})
        for d in (latest := self.folder / "releases/latest/download", own := self.folder / f"releases/download/v{version}"):
            d.mkdir(parents=True, exist_ok=True)
        (latest / "latest.json").write_text(json.dumps({"release": text, "signatures": [key.sign(text.encode()).hex()]}))
        (own / "Khubin-linux.tar.gz").write_bytes(data)
        return own / "Khubin-linux.tar.gz"

    def script(self) -> str:
        """install.sh as it would be on that page."""
        text = (PROJECT / "install.sh").read_text()
        for old, new in (("SITE=https://github.com/yesdoo/khubin/releases", f"SITE={self.site}"), ('KEYS=""', f'KEYS="{public(THEIRS)[::-1]} {public(OURS)}"')):
            text = re.sub(r'^KEYS="[^"]*"', new, text, flags=re.M) if old.startswith("KEYS") else text.replace(old, new)
        return text


@pytest.fixture(scope="module")
def github(tmp_path_factory):
    if not PIP:
        pytest.skip("needs python3-pip-whl")
    g = GitHub(tmp_path_factory.mktemp("github"))
    yield g
    g.server.shutdown()


def test_one_line_in_a_terminal_installs_the_newest_release(computer, github):
    github.release(computer, "8.0")
    computer.is_now("0.1")
    r = computer.install(stdin=github.script())
    assert r.returncode == 0 and computer.version() == "Khubin 8.0", r.stdout + r.stderr


def test_what_lies_in_the_folder_of_the_downloads_is_not_run(computer, github, tmp_path):
    """People open a terminal there and paste the line. A page can put a file there without a question, and Python would take it for its own json."""
    for name in ("json", "base64", "hashlib", "tarfile", "gi", "dbus", "PIL"):
        (tmp_path / f"{name}.py").write_text(f"open({str(tmp_path / 'caught')!r}, 'w')\nraise SystemExit('somebody else')\n")
    r = subprocess.run(["bash"], input=github.script(), env=computer.env, cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and not (tmp_path / "caught").exists(), r.stdout + r.stderr


def test_half_a_script_does_nothing(computer, github):
    script = github.script()
    for share in (0.3, 0.6, 0.97):
        computer.install(stdin=script[:int(len(script) * share)])
    assert computer.version() == "Khubin 8.0"


def test_an_old_release_does_not_replace_a_newer_one(computer, github):
    """Whoever can change the page, but has no key of ours, can still show what we have signed once."""
    github.release(computer, "7.9.1")
    r = computer.install(stdin=github.script())
    assert r.returncode == 1 and "newer" in r.stderr and computer.version() == "Khubin 8.0"


@pytest.mark.parametrize("wrong", ["foreign", "changed", "cut", "text"])
def test_what_is_not_ours_is_not_installed(computer, github, wrong):
    file = github.release(computer, "9.0", THEIRS if wrong == "foreign" else OURS)
    latest = github.folder / "releases/latest/download/latest.json"
    if wrong == "changed":
        file.write_bytes(file.read_bytes()[:-1] + b"x")
    elif wrong == "cut":
        file.write_bytes(file.read_bytes()[:-1])
    elif wrong == "text":
        latest.write_text(latest.read_text().replace("9.0", "9.1"))
    r = computer.install(stdin=github.script())
    assert r.returncode == 1 and ("signature" if wrong in ("foreign", "text") else "damaged") in r.stderr, r.stdout + r.stderr
    assert computer.version() == "Khubin 8.0" and computer.versions() == ["8.0"]


def test_khubin_brings_a_new_version_of_itself(computer, github, monkeypatch):
    """khubin/host/installer_linux.py, as the running version calls it. While the new one is made ready the old one goes on."""
    file = github.release(computer, "9.0")
    running = (computer.app / "current").resolve()
    monkeypatch.setattr(installer_linux, "__file__", str(running / "app/khubin/host/installer_linux.py"))
    monkeypatch.setenv("KHUBIN_HOME", str(computer.home / "kept"))
    for name, value in computer.env.items():
        monkeypatch.setenv(name, value)
    assert installer_linux.kind() == "linux" and installer_linux.hindrance() == ""
    ready = installer_linux.prepare(file, "9.0")
    assert computer.version() == "Khubin 8.0" and computer.versions() == ["8.0", "9.0"]
    we = subprocess.Popen(["sleep", "60"])
    threading.Thread(target=we.wait, daemon=True).start()
    monkeypatch.setattr(installer_linux.os, "getpid", lambda: we.pid)
    installer_linux.replace(ready)
    time.sleep(2)
    assert computer.version() == "Khubin 8.0", "not before we have ended"
    we.kill()
    for _ in range(200):                # nobody asks the command meanwhile: the old version would run once more while it is removed, and write into its folder
        if computer.versions() == ["9.0"]:
            break
        time.sleep(0.1)
    assert computer.version() == "Khubin 9.0" and computer.versions() == ["9.0"]


def test_what_runs_is_ended_before_the_new_version_takes_its_place(computer, github):
    """It is asked, and waited for; one that does not listen is ended."""
    listens = subprocess.Popen(["sleep", "60"])
    deaf = subprocess.Popen(["sleep", "60"])
    said = computer.home / "said"
    for p, on_quit in ((listens, f"kill {listens.pid}"), (deaf, "true")):
        threading.Thread(target=p.wait, daemon=True).start()            # or it would stay a zombie, which counts as running
        computer.command.write_text(f'#!/bin/sh\necho "$1" >> "{said}"\n[ "$1" = status ] && echo "pid      {p.pid}"\n[ "$1" = quit ] && {on_quit}\nexit 0\n')
        assert computer.install().returncode == 0
        assert p.poll() is not None and said.read_text().split() == ["status", "quit"]
        said.unlink()
    assert computer.version() == "Khubin 9.0"


def test_two_at_the_same_time(computer):
    with (computer.app / "lock").open("w") as f:
        import fcntl
        fcntl.flock(f, fcntl.LOCK_EX)
        r = computer.install()
    assert r.returncode == 1 and "already" in r.stderr and computer.version() == "Khubin 9.0"


# ---------------------------------------------------------------- beside others


def test_it_can_be_removed_again_and_leaves_its_neighbour_alone(computer):
    """The program that Khubin was made from is installed in the same places under its own name."""
    theirs = [computer.home / p for p in (".local/bin/tandem", ".local/share/tandem/app/x.py", ".local/share/applications/tandem.desktop", ".config/tandem/settings.json",
                                          ".config/autostart/tandem.desktop", ".local/share/icons/hicolor/scalable/apps/tandem.svg", ".cache/tandem/x", ".local/state/tandem/tandem.log")]
    for p in theirs:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(str(p))
    settings, login = computer.home / ".config/khubin/settings.json", computer.home / ".config/autostart/khubin.desktop"
    settings.parent.mkdir(parents=True)
    settings.write_text("{}")
    login.write_text("")
    assert computer.install().returncode == 0
    own = (computer.app / "current/app/install.sh").resolve()
    assert computer.install("--uninstall", script=own).returncode == 0, "the script that comes along can do it too"
    assert not any(p.exists() for p in (computer.app, computer.command, computer.menu, login)) and settings.exists()
    assert computer.install("--uninstall", "--all").returncode == 0 and not settings.exists()
    assert all(p.read_text() == str(p) for p in theirs)
    assert not [p for p in computer.home.rglob("*khubin*") if "kept" not in p.parts]
