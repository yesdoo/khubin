"""Putting a new version in the place of this one, on a Mac.

Only what browsers fetch gets the mark that makes macOS ask about it, and we are none. So nobody sees a warning, and it is on us to be careful: the file has
the checksum that our signature stands for (khubin/update.py), and the app in it is compared once more with the one that runs. macOS keeps the permissions
of the person when both are signed with the same certificate; a build without one loses them, as with every other way of installing it."""
from __future__ import annotations

import os
import plistlib
import re
import sys
from pathlib import Path
from typing import Any

# Waits for us to end, then renames. Never writes over files: macOS remembers the signature of one that it has open, and ends a program whose file has
# changed. The app is started by `open` and not by us, or its permissions would be looked for at whoever has started it; -n, because a helper that is still
# leaving is the same program, and `open` alone would only bring that to the front.
SWAP = """pid=$1 app=$2 new=$3 stage=$4
for i in $(seq 150); do kill -0 "$pid" 2>/dev/null || break; sleep 0.2; done
if ! kill -0 "$pid" 2>/dev/null; then
  mv "$app" "$stage/old.app" && { mv "$new" "$app" || mv "$stage/old.app" "$app"; }
  /usr/bin/open -n "$app"
fi
rm -rf "$stage"
"""


def _app() -> Path | None:
    program = Path(sys.executable)
    app = program.parents[2] if len(program.parents) > 2 else program
    return app if app.suffix == ".app" and program.parent.name == "MacOS" else None


def kind() -> str:
    return "mac" if _app() else ""


def system() -> str:
    import platform
    return platform.mac_ver()[0]


def hindrance() -> str:
    """place: it was opened in the window of the disk image, or macOS runs it from a hidden folder because nobody has moved it since the download."""
    app = _app()
    if app is None or os.statvfs(app).f_flag & os.ST_RDONLY:
        return "place"
    return "" if os.access(app.parent, os.W_OK) and os.stat(app).st_uid == os.getuid() else "rights"


def _run(*command: str | Path) -> str:
    import subprocess
    done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace")
    if done.returncode:
        raise OSError(f"{Path(command[0]).name}: {done.stderr.strip()[-300:]}")
    return done.stdout


def _info(app: Path) -> dict[str, Any]:
    with (app / "Contents/Info.plist").open("rb") as f:
        return plistlib.load(f)


def _rule(app: Path) -> str:
    """By what macOS knows it again, if that is more than this one build: "" for one without a certificate."""
    m = re.search(r"^designated => (.+)$", _run("/usr/bin/codesign", "--display", "--requirements", "-", app), re.M)
    return m[1].strip() if m and "certificate" in m[1] else ""


def check(new: Path, old: Path, version: str) -> None:
    info = _info(new)
    if info.get("CFBundleIdentifier") != _info(old).get("CFBundleIdentifier") or info.get("CFBundleShortVersionString") != version:
        raise OSError(f"another app: {info.get('CFBundleIdentifier')} {info.get('CFBundleShortVersionString')}")
    rule = _rule(old)
    _run("/usr/bin/codesign", "--verify", "--deep", "--strict", *([f"-R={rule}"] if rule else []), new)


def prepare(file: Path, version: str) -> Path:
    """The new app, in a hidden folder beside the old one: renaming works only within one disk."""
    import shutil
    import tempfile
    app = _app()
    for left in app.parent.glob(".Khubin-update-*"):
        shutil.rmtree(left, ignore_errors=True)
    stage = Path(tempfile.mkdtemp(prefix=".Khubin-update-", dir=app.parent))
    image, new = stage / "image", stage / "Khubin.app"
    try:
        image.mkdir()
        _run("/usr/bin/hdiutil", "attach", "-nobrowse", "-readonly", "-noautoopen", "-mountpoint", image, file)
        try:
            _run("/usr/bin/ditto", image / "Khubin.app", new)
        finally:
            _run("/usr/bin/hdiutil", "detach", "-force", image)
        check(new, app, version)
    except BaseException:
        if not os.path.ismount(image):
            shutil.rmtree(stage, ignore_errors=True)
        raise
    return new


def replace(ready: Path) -> None:
    import subprocess
    subprocess.Popen(["/bin/sh", "-c", SWAP, "khubin", str(os.getpid()), _app(), ready, ready.parent], cwd="/", start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
