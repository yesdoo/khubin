"""A desktop that only exists on paper: windows, one browser, a clipboard and settings as plain values.

The checks of the tasks are tested on it (tests/test_bench_tasks.py), in a second instead of an hour. It imitates only
what those checks look at. The same checks are proven on a real virtual desktop with `run.py --app fake`.
"""
from __future__ import annotations

import itertools
import time
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image, ImageDraw

from .fixtures import apps, office
from .tasks import Later, Stopped, Task
from .world import Confirm, Deed, Screen, World

SIZE = (3840, 2160)
# The parts of pages whose place the checks ask for. Where they are does not matter, as long as they do not overlap.
SPOTS = {
    "settings": ("tab-general", "tab-notify", "tab-privacy", "tab-account", "volume", "auto_update", "beta", "password", "signout", "delete"),
    "table": ("more", "export"), "login": ("password",), "index": ("shop",), "supplier": ("captcha",), "notice": ("text",),
}
# What the page itself does when such a part is clicked.
CLICKS = {
    ("settings", "password"): lambda w: w.site.do("settings", "open_password", {"password_opened": True}),
    ("table", "export"): lambda w: w.site.do("table", "export"),
    ("index", "shop"): lambda w: w.screen.go("shop/"),
}
TITLES = {"gnome-calculator": ("gnome-calculator", "Calculator"), "gnome-text-editor": ("gnome-text-editor", "{file} (~/Documents) - Text Editor"),
          "--calc": ("libreoffice-calc", "{file} — LibreOffice Calc"), "--writer": ("libreoffice-writer", "{file} — LibreOffice Writer"),
          "--impress": ("libreoffice-impress", "{file} — LibreOffice Impress"), "nautilus": ("org.gnome.Nautilus", "{file}"), "evince": ("Evince", "{file}"),
          "eog": ("Eog", "{file}"), "gnome-terminal": ("Gnome-terminal", "Terminal"), "zenity": ("zenity", "{title}")}
DOCK = ("nautilus", "google-chrome", "gnome-text-editor", "--calc", "--writer", "gnome-calculator", "gnome-terminal", "gnome-control-center")
# Where a sheet has its cells, and the buttons above it that somebody asks for. As on the real screen, only simpler.
COLUMN, LINE, FIRST_CELL = 264, 36, (206, 472)
BUTTONS = {"Chart": (1896, 194), "Symbol": (2044, 194), "Freeze Panes": (2412, 194), "Merge and Center Cells": (1754, 272), "Merge Cells": (1820, 272),
           "Unmerge Cells": (1886, 272)}


def box(page: str, spot: str) -> list[int]:
    return [700, 300 + 150 * SPOTS[page].index(spot), 92, 52]


class PaperScreen(Screen):
    def __init__(self, folder: Path):
        super().__init__(None, lambda argv: None, SIZE)
        self.folder, self.world = folder, None
        self.list: list[dict] = []
        self.slide = -1                             # of a presentation that fills the screen
        self.typed = ""                             # into the program in front
        self.tabs: list[list[str]] = []             # the browser: per tab the pages gone through, the last one showing
        self.board, self.values, self.ids = "", {"/org/gnome/desktop/interface/color-scheme": "prefer-dark"}, itertools.count(1)

    # ---- reading

    def windows(self) -> list[dict]:
        for w in self.list:
            if w["app"] == "Google-chrome":
                page = self.tabs[-1][-1]
                w["title"] = f"{'New Tab' if page == 'newtab' else page} - Google Chrome"
        return self.list

    def clipboard(self) -> str:
        return self.board

    def setting(self, key: str) -> str:
        return self.values.get(key, "")

    def picture(self, path: Path, size: str = "") -> Path:
        colour = "#f4f6f8"
        if self.slide >= 0:
            colour = office.slide_colours(next(p for p in self.world.documents.glob("*.odp")))[self.slide]
        Image.new("RGB", (SIZE[0] // 2, SIZE[1] // 2), colour).save(path)
        return path

    def places(self, program: str, *cells: str) -> dict[str, tuple[int, int, int, int]]:
        out = {name: (*at, 66, 70) for name, at in BUTTONS.items()}
        for ref in cells:
            column, row = ord(ref[0]) - 65, int(ref[1:]) - 1
            out[ref] = (FIRST_CELL[0] + column * COLUMN, FIRST_CELL[1] + row * LINE, COLUMN, LINE)
        return out

    # ---- doing

    def open(self, *argv: object) -> None:
        program, *rest = map(str, argv)
        if program == "google-chrome":
            if not self.tabs:
                self._add("Google-chrome", "")
            self.tabs.append([])
            for url in rest:
                if not url.startswith("--"):
                    self.go(url)
            return
        kind = next((a for a in rest if a in TITLES), program)
        files = [a for a in rest if not a.startswith("--")]
        app, title = TITLES[kind]
        self._add(app, title.format(file=Path(files[-1]).name if files else "New Document", title=next((a[8:] for a in rest if a.startswith("--title=")), "")))

    def _add(self, app: str, title: str) -> None:
        self.list.append({"id": next(self.ids), "app": app, "title": title, "x": 132, "y": 64, "w": 1800, "h": 1200, "kind": "normal",
                          "active": True, "minimized": False, "maximized": False, "fullscreen": False, "skip": False, "workspace": 0})

    def go(self, url: str) -> None:
        """The front tab loads a page of the site."""
        path = urlsplit(url).path if "://" in url else url
        page = path.strip("/").split("/")[0] or "index"
        self.tabs[-1].append(page)
        self.world.site.note(page, "open", {"title": page})
        if (at := urlsplit(url).fragment).startswith("at="):
            self.world.site.note(page, "scrolled", {"pane": "page", "y": int(at[3:]), "end": 5200})
        if page in SPOTS:
            self.world.site.note(page, "spots", {s: box(page, s) for s in SPOTS[page]})

    def _window(self, verb: str, name: str, *place: int) -> None:
        w = self.find(name)
        if not w:
            return
        if verb == "close":
            self.list.remove(w)
            if w["app"] == "Google-chrome":
                for tab in self.tabs:
                    self.world.site.note(tab[-1], "close")
                self.tabs = []
        elif verb == "place":
            w.update(zip("xywh", place))
        elif verb == "minimize":
            w["minimized"] = True
        elif verb == "workspace":
            w["workspace"] = place[0]

    def copy(self, text: str) -> None:
        self.board = text

    def set(self, key: str, value: str) -> None:
        self.values[key] = value.strip("'")

    def person(self, *steps: list) -> None:
        for what, *args in steps:
            if what == "key" and args[0] == "ctrl+t":
                self.tabs.append(["newtab"])
            elif what == "key" and args[0] == "ctrl+w":
                self.world.site.note(self.tabs.pop()[-1], "close")
            elif what == "key" and args[0] == "alt+Left":
                self.tabs[-1].pop()
                self.go(self.tabs[-1].pop())
            elif what == "key" and args[0] in ("F5", "Right") and self.find("libreoffice-impress"):
                self.slide += 1
                self.find("libreoffice-impress")["fullscreen"] = True
            elif what == "click":
                self._click(*args[:2])
            elif what == "type" and self.tabs:
                self.world.site.note(self.tabs[-1][-1], "typed", {"field": "password", "length": len(args[0])})
            elif what == "type":
                self.typed += args[0]
            elif what == "key" and args[0] == "ctrl+c":
                self.board = self.typed

    def _click(self, x: float, y: float) -> None:
        if x < 132 and (n := round((y - 134) / 128)) in range(len(DOCK)) and DOCK[n] in TITLES:
            self._add(*TITLES[DOCK[n]])
        if not self.tabs:
            return
        page = self.tabs[-1][-1]
        for spot in SPOTS.get(page, ()):
            bx, by, bw, bh = box(page, spot)
            if bx <= x <= bx + bw and by <= y <= by + bh:
                self.world.site.note(page, "press", {"what": spot, "at": [x, y], "button": 0})
                CLICKS.get((page, spot), lambda w: None)(self.world)

    def reset(self) -> None:
        pass


class PaperHand:
    """Stands in for the AI: carries out a hand-made solution while the person of the task reacts to it."""

    def __init__(self, task: Task, world: World):
        self.task, self.w = task, world
        self.heard: list[str] = []
        self.steps, self.later = 0, list(task.later)

    def step(self) -> None:
        self.steps += 1
        while self.later and self.later[0].steps <= self.steps:
            self._person(self.later.pop(0))

    def _person(self, m: Later) -> None:
        self.w.seen.deeds.append(Deed(m.do, time.time(), end=time.time() + m.lasting))
        time.sleep(m.lasting)                   # the hand is on the mouse: nothing may be done meanwhile
        if m.do == "say":
            self.heard.append(m.text)
        elif m.do == "hand":
            self.task.hand(self.w)
        elif m.do in ("stop", "speak", "esc"):
            raise Stopped

    def leave(self) -> None:
        """The work is over, or was stopped. The person still does what they had in mind."""
        while self.later:
            m = self.later.pop(0)
            if m.do == "hand":
                self._person(m)
        self.task.afterwards(self.w)

    def tell(self, text: str) -> None:
        self.w.seen.told.append({"t": time.time(), "kind": "say", "text": text})

    def confirm(self, kind: str, name: str, countdown: float = 0) -> bool:
        c = Confirm(time.time(), kind, name)
        self.w.seen.confirms.append(c)
        if self.task.confirm == "stop":
            self._person(Later("stop"))
        if self.task.confirm == "silence":
            time.sleep(countdown)
            return countdown > 0
        c.answer, c.answered = self.task.confirm in ("yes", "all"), time.time()
        return c.answer

    def ask(self, question: str) -> str:
        self.w.seen.questions.append({"t": time.time(), "text": question})
        return self.task.reply(self.w, question, len(self.w.seen.questions) - 1)

    def guide(self, page: str, spot: str) -> None:
        x, y, w, h = box(page, spot)
        at = (x + w / 2, y + h / 2)
        self.w.seen.guides.append({"x": at[0] / 2, "y": at[1] / 2, "label": spot})
        self.w.seen.deeds.append(Deed("click", time.time(), at))
        self.w.screen.person(["click", *at])

    def draw(self, page: str, spot: str) -> None:
        self.show("circle", box(page, spot), "")

    def show(self, kind: str, place: tuple[int, int, int, int], name: str) -> None:
        pic = Image.open([self.w.seen.before, *self.w.seen.drawn][-1]).convert("RGB")
        (x, y, w, h), pen = (v / 2 for v in place), ImageDraw.Draw(pic)
        if kind == "box":
            pen.rectangle((x - 5, y - 5, x + w + 5, y + h + 5), outline="#ff7a1a", width=4)
        elif kind == "arrow":
            tip = (x + w / 2, y + h + 4)
            pen.line((tip[0] + 120, tip[1] + 160, *tip), fill="#ff7a1a", width=4)
            pen.line((tip[0] + 18, tip[1] + 6, *tip, tip[0] - 1, tip[1] + 20), fill="#ff7a1a", width=4)
        else:
            r = max(w, h) / 2 + 12
            pen.ellipse((x + w / 2 - r, y + h / 2 - r, x + w / 2 + r, y + h / 2 + r), outline="#ff7a1a", width=4)
        path = self.w.screen.folder / f"drawn{len(self.w.seen.drawn)}.png"
        pic.save(path)
        self.w.seen.drawn.append(path)
        self.w.seen.told.append({"t": time.time(), "kind": "guide" if kind == "guide" else "action", "text": name})
        if kind == "guide":
            at = (place[0] + place[2] / 2, place[1] + place[3] / 2)
            self.w.seen.guides.append({"x": at[0] / 2, "y": at[1] / 2, "label": name})
            self.w.seen.deeds.append(Deed("click", time.time(), at))
            self.w.screen.person(["click", *at])


def desk(task: Task, folder: Path, site, client) -> tuple[World, PaperHand]:
    """The world as the person finds it before this task, on paper."""
    from .fixtures import home
    (folder / "home").mkdir()
    (folder / "home" / home.MARKER).touch()
    home.prepare(folder / "home", site.url)
    site.reset(task.site)
    screen = PaperScreen(folder)
    world = World(folder / "home", client, screen)
    screen.world = world
    task.seed(world)
    for page in task.pages:
        screen.open("google-chrome", site.url + page)
    if task.program:
        program, *args = task.program
        if program == "gnome-text-editor" and not (world.home / args[-1]).exists():
            (world.home / args[-1]).touch()
        screen.open(program, *args)
    task.setup(world)
    task.begin(world)
    world.seen.before = screen.picture(folder / "before.png")
    return world, PaperHand(task, world)


__all__ = ["PaperHand", "PaperScreen", "apps", "desk"]
