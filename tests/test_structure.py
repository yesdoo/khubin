"""The rules of docs/PLATFORMS.md, as far as reading the source can hold them: only four places ask which system this is, and what is
shared does nothing that only one system can do."""
import ast
import re
from pathlib import Path

import pytest

import khubin

ROOT = Path(khubin.__file__).parent
PICKS = {"driver/system.py", "ui/system.py", "ears/system.py", "host/__init__.py"}
OF_ONE_SYSTEM = re.compile(r"^(?:driver|ui)/(?:linux|mac|win)/|^ears/(?:linux|mac|win)\.py$|^host/")
ASKS = re.compile(r"\bsys\.platform\b|\bos\.name\b|\bplatform\.(?:system|mac_ver|win32_ver|uname)\b|\bos\.uname\b|\bgetwindowsversion\b")
DOES = re.compile(r"\bDISPLAY\b|\bXDG_|/proc/|/tmp/|\bkillpg\b|\bstart_new_session\b|\bAF_UNIX\b|\bunix_(?:connection|server)\b|\badd_signal_handler\b|\bSIG(?:TERM|INT|HUP|KILL)\b|"
                  r"\bnotify-send\b|\bxdg-open\b|\bmalloc_trim\b|\bgsettings\b|\bpactl\b|\bosascript\b|\bAPPDATA\b|\bwinreg\b|\bwindll\b|\bstartfile\b|\bCREATE_NO_WINDOW\b")
# What only one system has.
FOREIGN = {"dbus", "gi", "Xlib", "fcntl", "pwd", "grp", "termios", "resource", "winreg", "msvcrt", "_winapi", "objc", "Quartz", "AppKit", "comtypes", "win32api"}


def shared() -> list[Path]:
    """The folders of driver and ui count from the day on which they have a folder for each system."""
    files = [p for p in sorted(ROOT.rglob("*.py")) if not OF_ONE_SYSTEM.search(p.relative_to(ROOT).as_posix())]
    return [p for p in files if (part := p.relative_to(ROOT).parts[0]) not in ("driver", "ui") or (ROOT / part / "linux").is_dir()]


def code(path: Path) -> str:
    """Without docstrings and comments, which may well explain what one system does."""
    tree = ast.parse(path.read_text("utf-8"))
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(body, list) and body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
            body[0] = ast.Pass()
    return ast.unparse(tree)


@pytest.mark.parametrize("path", shared(), ids=lambda p: p.relative_to(ROOT).as_posix())
def test_shared_code_knows_no_system(path):
    text = code(path)
    assert path.relative_to(ROOT).as_posix() in PICKS or not ASKS.findall(text), "only four places ask which system this is"
    assert "mode=448" not in text, "0o700 locks a Khubin out that was once started as administrator: host.PRIVATE"
    assert not DOES.findall(text), "this belongs to the folder of one system"


@pytest.mark.parametrize("path", shared(), ids=lambda p: p.relative_to(ROOT).as_posix())
def test_shared_code_can_be_read_everywhere(path):
    names = set()
    for node in ast.walk(ast.parse(path.read_text("utf-8"))):
        if isinstance(node, ast.Import):
            names |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and not node.level:
            names.add(node.module.split(".")[0])
    assert not names & FOREIGN
