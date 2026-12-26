"""Putting a new version in the place of this one, on Linux: the install.sh of the new version does the work (see there)."""
from __future__ import annotations

import os
from pathlib import Path

LOG = "update.log"


def _version() -> Path | None:
    """The folder that install.sh has made for this version: <data>/khubin/versions/<name>, with our code in app/khubin."""
    ours = Path(__file__).resolve().parents[2]
    return ours.parent if ours.name == "app" and ours.parent.parent.name == "versions" and (ours / "install.sh").is_file() else None


def kind() -> str:
    return "linux" if _version() else ""


def system() -> str:
    return ""                                   # install.sh looks for itself, and leaves the older version alone when something is missing


def hindrance() -> str:
    return "" if os.access(_version() or "/", os.W_OK) else "rights"


def prepare(file: Path, version: str) -> Path:
    """Takes a minute: the packages of the new version are fetched."""
    import subprocess
    import tarfile

    from . import state_dir
    folder = file.parent / "new"
    with tarfile.open(file) as tar:
        tar.extractall(folder, filter="data")
    state_dir().mkdir(parents=True, exist_ok=True)
    with (state_dir() / LOG).open("w") as log:
        done = subprocess.run(["bash", folder / "khubin" / "install.sh", "--prepare"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=log, text=True)
    ready = Path((done.stdout.strip().split("\n") or [""])[-1])
    if done.returncode or not (ready / "app/install.sh").is_file():
        raise OSError(f"install.sh ended with {done.returncode}, see {LOG}")
    return ready


def replace(ready: Path) -> None:
    """It ends what is running, puts the new version in its place and starts it, whatever becomes of us."""
    import subprocess

    from . import state_dir
    with (state_dir() / LOG).open("a") as log:
        subprocess.Popen(["bash", ready / "app/install.sh", "--switch", ready, "--start"], stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True, cwd="/")
