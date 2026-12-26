"""What the person has chosen for addresses and files, whose a window is, and what the Linux folder knows by itself, all without a screen."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from khubin.driver import keys
from khubin.driver.linux import programs, system
from khubin.driver.linux.windows import Window

PROJECT = Path(__file__).resolve().parents[3]


def in_home(home: Path, code: str, *args: str) -> list:
    """What this prints as JSON, for somebody who lives in this folder. GNOME's library looks at these variables only once in a process."""
    env = {"PATH": "/usr/bin:/bin", "HOME": str(home), "PYTHONPATH": str(PROJECT), "XDG_DATA_HOME": str(home / "share"), "XDG_CONFIG_HOME": str(home / "config"), "XDG_DATA_DIRS": "/usr/share"}
    r = subprocess.run([sys.executable, "-c", f"import json, sys\nfrom khubin.driver.linux.programs import default_for, runs_code\nprint(json.dumps({code}))", *args],
                       env=env, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@pytest.fixture
def home(tmp_path):
    """Somebody who has chosen a program for everything."""
    chosen = {"browser": "x-scheme-handler/https", "mail": "x-scheme-handler/mailto", "writer": "text/plain", "pages": "text/html", "files": "inode/directory"}
    (tmp_path / "share/applications").mkdir(parents=True)
    (tmp_path / "config").mkdir()
    for id_, kind in chosen.items():
        (tmp_path / f"share/applications/{id_}.desktop").write_text(f"[Desktop Entry]\nType=Application\nName={id_}\nExec=true %u\nMimeType={kind};\n")
    (tmp_path / "config/mimeapps.list").write_text("[Default Applications]\n" + "".join(f"{kind}={id_}.desktop\n" for id_, kind in chosen.items()))
    return tmp_path


def test_the_persons_own_choice(home):
    (home / "page.html").write_text("<p>")
    (home / "list.txt").write_text("milk")
    asked = {"https": "browser", "mailto": "mail", "text/plain": "writer", str(home / "page.html"): "pages", str(home / "list.txt"): "writer", str(home): "files",
             "no-such-thing-at-all": "", "application/x-nobody-opens-this": ""}
    assert in_home(home, "[default_for(a) for a in sys.argv[1:]]", *asked) == list(asked.values())


def test_what_would_run(tmp_path):
    runs, does_not = ("a.desktop", "a.AppImage", "a.jar", "a.exe", "a.sh", "a.py"), ("a.pdf", "a.html", "a.txt", "a.odt", "a.png", "ใบเสนอราคา.xlsx", "noname")
    for name in (*runs, *does_not):
        (tmp_path / name).write_text("x")
    got = in_home(tmp_path, "[runs_code(a) for a in sys.argv[1:]]", *(str(tmp_path / n) for n in (*runs, *does_not)))
    assert got == [True] * len(runs) + [False] * len(does_not)


# ------------------------------------------------------------------ whose window


def window(instance: str, cls: str, app_id: str = "", title: str = "") -> Window:
    return Window(7, title, instance, cls, app_id, 1, (0, 0, 10, 10))


@pytest.mark.parametrize("w,whose", [
    (window("libreoffice", "libreoffice-writer"), {"libreoffice-writer"}),                          # it says so in its desktop file, and Calc is not meant
    (window("soffice", "Soffice"), set()),
    (window("google-chrome", "Google-chrome"), {"google-chrome"}),
    (window("crx_abc", "Google-chrome"), {"chrome-abc"}),                                           # a page that runs as a program of its own is not the browser
    (window("gnome-calculator", "gnome-calculator", "org.gnome.Calculator"), {"org.gnome.Calculator"}),
    (window("gnome-calculator", "Gnome-calculator"), {"org.gnome.Calculator"}),                     # by the name of its file
    (window("nautilus", "Nautilus"), {"org.gnome.Nautilus"}),                                       # by the end of its id
    (window("", ""), set()),
])
def test_whose_a_window_is(tmp_path, monkeypatch, w, whose):
    folder = tmp_path / "applications"
    folder.mkdir()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_DIRS", "/nowhere")
    for name in ("libreoffice", "google-chrome", "gnome-calculator", "files-of-gnome"):
        (tmp_path / name).write_text("")
        (tmp_path / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    for id_, runs, cls in (("libreoffice-writer", "libreoffice --writer", "libreoffice-writer"), ("libreoffice-calc", "libreoffice --calc", "libreoffice-calc"),
                           ("google-chrome", "google-chrome %U", "google-chrome"), ("chrome-abc", "google-chrome --app-id=abc", "crx_abc"),
                           ("org.gnome.Calculator", "gnome-calculator", ""), ("org.gnome.Nautilus", "files-of-gnome", "")):
        (folder / f"{id_}.desktop").write_text(f"[Desktop Entry]\nType=Application\nName={id_}\nExec={runs}\n" + (f"StartupWMClass={cls}\n" if cls else ""))
    assert system.owners(w, system.programs()) == whose


# ------------------------------------------------------------------ what this desktop is like


@pytest.mark.parametrize("combo,kept", [
    ("super+d", True), ("super", True), ("ctrl+alt+t", True), ("alt+F2", True), ("volumeup", True), ("print", True),
    ("ctrl+c", False), ("alt+F4", False), ("alt+Tab", False), ("ctrl+shift+t", False), ("enter", False), ("a", False),
])
def test_what_gnome_keeps_for_itself(combo, kept):
    assert system.keeps(keys.parse(combo, system.COMMAND)[0]) is kept


def test_files_and_terminals_are_known_by_their_windows():
    assert system.is_files(window("org.gnome.Nautilus", "org.gnome.Nautilus")) and system.is_files(window("gjs", "Gjs", title="Desktop Icons 1"))
    assert not system.is_files(window("google-chrome", "Google-chrome", title="Building - Wikipedia"))
    assert system.is_terminal(window("gnome-terminal-server", "Gnome-terminal")) and not system.is_terminal(window("gedit", "Gedit", title="terminal.txt"))


def test_a_driver_without_a_display_says_so():
    env = {"PATH": "/usr/bin:/bin", "HOME": "/nowhere", "PYTHONPATH": str(PROJECT)}
    asks = "".join(json.dumps(m) + "\n" for m in ({"e": "gen", "p": {"n": 1}}, {"id": 1, "m": "hello", "p": {}}, {"id": 2, "m": "look", "p": {}}))
    r = subprocess.run([sys.executable, "-m", "khubin.driver"], input=asks, env=env, cwd=PROJECT, capture_output=True, text=True, timeout=30)
    answers = [json.loads(line) for line in r.stdout.splitlines()]
    assert [(a["id"], a["ok"], a["err"]) for a in answers] == [(1, False, "no_display"), (2, False, "no_display")] and r.returncode == 2, r.stderr
    assert "DISPLAY" in answers[0]["msg"] and "Traceback" not in r.stderr
