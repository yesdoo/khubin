"""Which steps wait for the person, and which are never taken.

The AI names what it clicks, but a page could try to talk it into a false name. So the decision also uses what we read
ourselves at that spot: the name the program reports through accessibility, and the text on the pixels. The most serious
of these names decides, and the card shows the words that raised the question.

Everything here is plain matching: instant, and the same answer every time. The words are in words.py, the commands of a
terminal in commands.py.
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any

from .. import host
from ..driver import keys
from ..driver.terminals import SHELLS
from .actions import Action
from .commands import harmless as harmless_command
from .commands import is_program, runs_in
from .words import (ACCEPTS_TERMS, AND_MORE, ASKS_BEFORE_PASTING, BROWSERS, CARD_FIELD, CHATS, CODE_EDITORS, CONSOLES, DOCUMENTS, GETS, JUST_NO, JUST_YES, MAILS, NOT_A_PASSWORD,
                    OPENS_A_DOWNLOAD, PART_OF_A_DOCUMENT, PASSWORD_FIELD, RUN_MENU, SAFETY_SWITCH, SCRIPT_EDITORS, STORES, SEARCH_FIELD, SENDS_WHEN_WRITTEN, TAKES_BACK, TERMINALS, TICKS, WAY_BACK, WRITES_TO_PEOPLE, asks_to_save, clean, figures, kind_of_label,
                    kind_of_question, looks_like_card, on_button, only_by_its_verb, question_in, short, tells_somebody, title_of, what_matters)

# The most serious first. Only "send" may go ahead by itself after a countdown, so it comes last.
KINDS = ("pay", "delete", "command", "answer", "power", "account", "publish", "cancel", "overwrite", "discard", "step", "send")
# A program often asks "are you sure?" itself. For these a yes to us covers that question too. Not for sending: what a mail
# program asks then is a warning, such as a forgotten attachment.
ASKED_TWICE = {"delete", "publish", "cancel", "overwrite", "discard", "power"}
# With these, what was written goes to somebody. The card shows it, and after the yes nothing of it is left to be sent.
LEAVES = {"send", "publish", "pay", "account", "step"}
ALL = re.compile(r"\ball\b|\bevery|\bempty\b|ทั้งหมด|ล้าง|ทุก", re.I)
SURELY_A_YES = re.compile(r"^(?:ok(?:ay)?|yes|confirm|ตกลง|ใช่|โอเค|ยืนยัน)$", re.I)       # unlike "ต่อไป", which may be Next
SURELY_A_DECISION = re.compile(r"^(?:confirm|ยืนยัน)$", re.I)       # unlike OK, it always confirms something
CALLS_OFF = re.compile(r"^(?:cancel|void|ยกเลิก)$", re.I)          # harmless in a dialog, but not when the AI marks it

TERMINAL_PANEL = re.compile(r"^terminal\b|เทอร์มินัล", re.I)       # inside a code editor
# The words for them are those of driver/a11y_roles.py.
TOGGLES = {"checkbox", "radio button", "toggle button", "switch"}
AT_ONCE = re.compile(r"\d|\bnow\b|เลย|ทันที", re.I)              # a page calls its button what it likes, but no tick box says this
OPENS_A_BOX = re.compile(r"^(?:ส่งข้อความ|send message)$", re.I)   # to write in, as long as nothing has been written
BUTTONS = {"button", "menu item", "link"}
# On these a click only picks something or puts the cursor in it, and a name like "ส่งเมล.docx" or "ประกาศ.txt" is that of a file.
PICKED = {"field", "document", "tab", "list item", "tree item", "row", "cell", "icon"}
FILE_NAME = re.compile(r"[^\s/\\]+\.(?:txt|md|docx?|xlsx?|pptx?|od[tsp]|pdf|csv|png|jpe?g|gif|webp|svg|zip|rar|7z|html?|json|xml|mp[34]|mov|mkv|wav|py|js|sh|log|eml)", re.I)
SITE = re.compile(r"(?:^|[\s@©])(?:[\w-]+\.)+(?:com|app)$", re.I)
ENTER = {"Return", "KP_Enter"}
CLOSES = {(frozenset(held.split()), key) for held, key in (("Alt", "F4"), ("Control", "F4"), ("Control", "w"), ("Control", "q"), ("Super", "w"), ("Super", "q"))}
# "Don't Save" in the window that may come then: a letter with or without Alt, on a Mac Cmd+D or Cmd+Backspace.
THROWS_AWAY = {(frozenset(held.split()), key) for held, key in (("", "n"), ("Alt", "n"), ("Alt", "w"), ("Alt", "d"), ("Super", "d"), ("Super", "BackSpace"))}
OPENS_THE_CONSOLE = {(frozenset(held.split()), key) for held in ("Control Shift", "Super Alt") for key in "ijck"} | {(frozenset(), "F12")}
RUNS_THE_SCRIPT = {(frozenset(held.split()), key) for held, key in (("", "F5"), ("", "F8"), ("Super", "r"))}
WINDOWS_V, WINDOWS_X = (frozenset({"Super"}), "v"), (frozenset({"Super"}), "x")
PASTE = {(frozenset(held.split()), key) for held, key in (("Control", "v"), ("Shift", "Insert"), ("Control Shift", "v"))}
PASTES = re.compile(r"^(?:paste|วาง)", re.I)
ONLY_ICONS = "Program Manager"          # on Windows the desktop is a window of the Explorer with this title, in every language

# What runs in a terminal decides what Enter does there. In an editor it begins a new line, and a pager turns to the next one.
EDITORS = {"nano", "rnano", "pico"}
PAGERS = {"less", "more", "man", "pg"}
# These take commands themselves, some of them on another computer: there the line counts, as at the prompt of a shell.
TAKES_COMMANDS = SHELLS | {"ssh", "mosh-client", "tmux", "screen", "docker", "podman", "kubectl", "python", "python3", "ipython", "node", "irb", "psql", "mysql",
                           "sqlite3", "gdb", "su", "sudo", "vim", "vi", "nvim", "emacs", "ed", "lftp", "ftp", "sftp", "telnet", "R", "bc", "powershell", "cmd", "wsl", "py"}
RUNS_FROM_A_PAGER = re.compile(r"^[^/?]*[!|:soO]")               # a command of the shell, or another file; behind a / stands what is looked for


@dataclass
class Ask:
    """Show this to the person and wait."""
    kind: str               # one of KINDS
    name: str               # what the button says, the command, or the message
    note: str = field(default="", compare=False)        # more about it, read from the screen: the dialog's question, an amount
    shown: str = field(default="", compare=False)       # everything that stood on the card they have said yes to
    at: tuple[int, int] | None = field(default=None, compare=False)     # where the button is


@dataclass
class Refuse:
    """Never do this; tell the AI why (a key of prompt.WHY)."""
    why: str                # password secret address


@dataclass
class Spot:
    """What we know about the place of a click, apart from what the AI says."""
    name: str = ""          # from accessibility
    text: str = ""          # read from the pixels right there
    near: str = ""          # read from the pixels around it (a dialog's question)
    role: str = ""
    password: bool = False
    unread: bool = False    # there is a reader, but it did not get round to the text around the button
    app: str = ""
    file: str = ""          # what the file is really called that this stands for: Windows shows "invoice.pdf" for invoice.pdf.exe


@dataclass
class Focus:
    """Where typed text goes. Without an app it is the desktop itself: its search, or the box for commands."""
    app: str = ""
    title: str = ""
    role: str = ""
    name: str = ""
    password: bool = False
    editable: bool = False
    runs: str | None = None     # in a terminal: the programs in front there, "" at the prompt of its shell, None when nobody can tell
    file: str = ""              # see Spot
    default: str = ""           # the button that Enter presses in this window, where the system names one
    commands: bool = False      # the system says that Enter runs a command here


@dataclass
class Written:
    """Text that was typed into one field and has not been sent yet."""
    where: str
    text: str
    chosen: str = ""        # what was picked from the list that opened below the field
    window: str = ""        # the site or program it was typed in, see _site


def is_terminal(f: Focus) -> bool:
    return bool(f.role == "terminal" or TERMINALS.search(f.app) or TERMINAL_PANEL.search(f.name))


Combo = tuple[frozenset[str], str]


def combos(text: str, command: str = "ctrl") -> list[Combo]:
    """The combinations that a key line presses, in one spelling whatever the AI called them: "ctrl enter" ->
    [({"Control"}, "Return")]. Empty when it is no key at all; the driver refuses it then. command: see host.COMMAND. On a Mac cmd is a
    key of its own; elsewhere it is only what somebody calls ctrl who is used to a Mac."""
    if command == "super":
        text = re.sub(r"\b(?:cmd|command)\b", "super", text, flags=re.I)
    try:
        return [(frozenset("AltGr" if m.startswith("ISO") else m[:-2] for m in c.mods), c.key) for c in keys.parse(text)]
    except keys.BadKey:
        return []


class Keys:
    """What the keys do on this system, as far as the guard has to know it. here: a module of host/."""

    def __init__(self, here: Any):
        self.command, self.shell = here.COMMAND, here.SHELL
        self.with_a = frozenset({"Super" if here.COMMAND == "super" else "Control"})         # with this key: select all, the address bar
        # And with these a terminal takes a command for itself, instead of handing it on to what runs in it.
        self.opens = {(frozenset({"Super"}), "o"), (frozenset({"Super"}), "Down")} if here.COMMAND == "super" else {(frozenset(), k) for k in ENTER}      # a file in the file manager
        self.of_terminals = self.with_a if here.COMMAND == "super" else frozenset({"Control", "Shift"})
        self.sends, self.deletes, self.leaves, self.ends, self.runs, self.searches = (
            {combo: "+".join(p.capitalize() for p in k.split("+")) for k in here.KEYS[risk].split() for combo in combos(k, here.COMMAND)} for risk in host.RISKS)

    def presses(self, a: Action) -> list[Combo]:
        """Every combination that this line presses, one after the other: "key down 3" are three. A hold is one, however long."""
        return combos(a.text, self.command) * (min(a.n, 50) if a.verb == "key" else 1)


def _writes(held: frozenset[str], key: str) -> bool:
    """Whether this puts a letter where the cursor is, and is no shortcut."""
    return not held - {"Shift"} and (len(key) == 1 or key == "space")


# ------------------------------------------------------------------ the terminal


class CommandLine:
    """What stands on the terminal's command line, as far as we can know it: what we typed since it was last empty.

    When something was pasted, fetched from the history or typed by the person, it is unsure, and then Enter always asks.
    """

    def __init__(self, keys: Keys, unsure: bool = False) -> None:
        self.keys = keys
        self.text = ""
        self.unsure = unsure
        self.busy = False               # the last command was no harmless one: it may be asking something, and Enter answers it

    def _harmless(self) -> bool:
        return harmless_command(self.text, self.keys.shell)

    def _run(self) -> tuple[str, bool]:
        """Enter. Returns the line and whether it may run without a question."""
        fine = not self.unsure and self._harmless() and not (self.busy and not self.text.strip())
        line = ("… " if self.unsure else "") + self.text
        self.text, self.unsure, self.busy = "", False, not fine
        return line, fine

    def type(self, text: str) -> list[tuple[str, bool]]:
        """Returns the lines that this runs."""
        ran = []
        for i, part in enumerate(text.split("\n")):
            if i:
                ran.append(self._run())
            self.text += part
            self.unsure = self.unsure or "\t" in part
        return ran

    def press(self, held: frozenset[str], key: str) -> list[tuple[str, bool]]:
        if key in ENTER or held == {"Control"} and key in ("m", "j", "o"):
            return [self._run()]
        if held == {"Control"} and key == "c":
            self.text, self.unsure, self.busy = "", False, False        # given up
        elif not held and key == "q" and re.fullmatch(r"[a-z /]*", self.text, re.I) and not self._harmless():
            self.text = ""                                              # letters for a pager, and out of it; no command begins like that
        elif held == {"Control"} and key == "u" and self.keys.shell != "windows":            # there it does nothing, and the line stays
            self.text = ""
        elif key == "BackSpace" and not held:
            self.text = self.text[:-1]
        elif not self.text and not held and key in ("q", "space", "Down", "Next", "Prior", "Escape"):
            pass                                                        # turning the pages of what a command shows
        elif _writes(held, key):
            self.text += " " if key == "space" else key
        elif key == "Tab" and "Control" not in held and " " in self.text and self._harmless():
            pass                                                        # it completes the name of a file
        elif not (key == "F11" or not held and key in ("End", "Prior", "Next") or key[-2:] in ("_L", "_R") or held == {"Control"} and key in ("l", "e", "+", "-", "0")
                  or held == self.keys.of_terminals and key in ("c", "f")):
            self.unsure = True                                          # everything else changes the line in ways we cannot follow
        return []


# ------------------------------------------------------------------ the decisions


class Guard:
    """Keeps in mind which field was clicked and what was typed, because a key press alone says nothing.

    before_... is asked before a step, after_... is told when it was carried out.
    """

    def __init__(self, here: Any = host) -> None:
        self.keys = Keys(here)
        self.line = CommandLine(self.keys)              # lives on from request to request, as the terminal does
        self._tabs = False                              # there are several tabs: which one we come to is not known
        self._program = ""                              # what ran in the terminal when we last had to do with it, "" for its shell
        self._leaving = False                           # that program was told to end: the shell may have the next key already
        self._asks = ""                                 # what the editor wants to know at its lower edge: a command to run, a file to write over
        self._theirs = False                            # they have typed in the terminal since then
        self.new_request()

    def new_request(self) -> None:
        self.allowed: set[str] = set()                  # kinds the person said yes to for everything that is to come
        self.asked = ""                                 # their own words in this request
        self.last_label = ""                            # what was clicked last
        self.fields: list[Written] = []                 # what was written in this request and has not been sent
        self._field: Written | None = None              # where the next typed text is added
        self._picked = ""                               # clicked right after typing: perhaps a choice from a list
        self._over = ""                                 # "line" or "all" of a field is selected: what comes next takes its place
        self._focus = Focus()
        self._after_tab = False
        self._command_box = False                       # the box is open in which Enter runs a command
        self._box_left = False                          # it has done its work, or another program was opened: it may be gone by now
        self._console = False                           # that of a web page has been opened: what Enter sends there runs with all that this page may do
        self._before: Combo | None = None               # the last key, when nothing came after it
        self._shell_text = ""                           # typed into the desktop's own search or command box
        self._pasted = False                            # and something was put in there that we have not seen
        self._agreed: Ask | None = None                 # they have just said yes to this
        self._follows: Ask | None = None                # the step right before this one was carried out with that yes
        self._looked = False                            # and there has been a new picture since: a dialog can have come

    # ---- what the person says and does

    def agree(self, ask: Ask, all_: bool = False) -> None:
        self._agreed = ask
        if all_:
            self.allowed.add(ask.kind)

    def new_instruction(self) -> None:
        """They said something new in the middle of a request: "yes to all" was not meant for that."""
        self.allowed = set()

    def person_typed(self) -> None:
        """They used the keyboard themselves, perhaps in the terminal."""
        self.line.unsure = self._theirs = True

    def looked(self) -> None:
        """There is a new picture."""
        self._looked, self._leaving = True, False

    def written(self, title: str = "") -> list[str]:
        """What was typed and not sent yet, for the question before something leaves. title: only what stands in this window."""
        def said(w: Written) -> str:
            chosen = w.chosen or (self._picked if w is self._field and _belongs(w.text, self._picked) else "")
            if not chosen or clean(w.text).lower() not in clean(chosen).lower():
                return short(w.text, 400) + (f" → {short(chosen, 120)}" if chosen else "")
            return short(chosen, 120)                           # "วิชัย" and then a click on "วิชัย ทองดี <wichai@…>"
        fields = [w for w in self.fields if not w.window or w.window == _site(title)] or self.fields
        if len(fields) == 1 and len(fields[0].text) > 24:       # a message speaks for itself, "Markdown value:" helps nobody
            return [said(fields[0])]
        out = [(f"{w.where}: " if w.where else "") + said(w) for w in fields]
        return out if len(out) <= 12 else [*out[:8], f"… +{len(out) - 11}", *out[-3:]]

    @property
    def in_terminal(self) -> bool:
        return is_terminal(self._focus)

    @property
    def wants_question(self) -> bool:
        """Whether the text around the next button matters even if the button speaks for itself; see _covered."""
        return bool(self._follows and self._follows.kind in {*ASKED_TWICE, "step"})

    # ---- clicks

    def before_click(self, a: Action, spot: Spot) -> Ask | Refuse | None:
        self._agreed = None                                     # a yes that came to nothing is over
        if a.verb == "right":                                   # in an old window of a terminal this pastes, and every line runs at once
            pastes = self.keys.shell == "windows" and TERMINALS.search(spot.app) and not ASKS_BEFORE_PASTING.search(spot.app)
            return Ask("command", "…") if pastes and spot.role in ("", "terminal", "document", "part") else self.before_other(a)
        if a.verb == "triple" and not a.serious and not _is_button(spot):
            return None                                         # it selects a line of text, whatever that says
        if spot.role == "field" and not a.serious and not spot.unread and not kind_of_label(spot.text):
            return None                                         # it puts the cursor there, whatever the field is called
        called = _names(a, spot)
        names = [n for n in called if spot.role not in PICKED or not FILE_NAME.fullmatch(clean(n))]
        shown = next((n for n in called if sum(map(str.isalnum, n)) > 1), called[0] if called else "")      # one letter is what a reader sees in an icon
        web = BROWSERS.search(spot.app)                         # there it may be a site or the title of a page: "Sign in to Booking.com", "vercel.app"
        if (file := self._runs_if_opened(spot.role, spot.file, *(n for n in called if not web or not SITE.search(n)))) \
                and (a.verb == "double" and not CODE_EDITORS.search(spot.app) or web and spot.role not in ("link", "tab")):
            return self._worst([("account", file, ""), *((k, n, "") for n in called if (k := kind_of_label(n)))])       # "Delete setup.exe" opens nothing
        if spot.role in TOGGLES and (n := next((n for n in called if SAFETY_SWITCH.search(n)), "")):
            return self._worst([("account", n, "")], a.label, spot, a)
        if _accepts_terms(names, spot.role):
            return None                                         # it counts when the form is sent, and that question names it
        if TICKS.search(clean(a.label)) and shown == a.label and not a.serious:
            return None                                         # nothing stands there but a box: "ติ๊ก ลบ" gives the right to delete
        # Only the name that a tick box gives itself is harmless. A page can lay such a box over its button "Pay".
        found = [(kind, n, "") for n in names if (kind := kind_of_label(n))
                 and (kind == "account" or spot.role not in TOGGLES or AT_ONCE.search(n) or spot.name and not same_words(n, spot.name))
                 and (a.serious or spot.role not in ("menu", "tab") and not (spot.role == "menu item" and CODE_EDITORS.search(spot.app)) or not RUN_MENU.search(clean(n)))
                 and (self.fields or a.serious or not OPENS_A_BOX.search(clean(n)))
                 and not (kind == "delete" and DOCUMENTS.search(spot.app) and PART_OF_A_DOCUMENT.search(clean(n)))]       # Ctrl+Z brings it back
        if self.opens_a_download(a, spot) and is_program(self.keys.shell, file := self._download_beside(spot.near)):
            found.append(("account", file, ""))
        if STORES.search(spot.app) and any(GETS.search(clean(n)) for n in names):
            found.append(("account", shown, ""))
        if self.fields and any(SENDS_WHEN_WRITTEN.search(clean(n)) for n in names):
            found.append(("send", shown, ""))
        if any(JUST_YES.search(on_button(n)) for n in names):
            if kind := kind_of_question(f"{a.label} {spot.near}"):
                found.append((kind, shown, question_in(spot.near)))
            elif not found and (spot.unread or any(SURELY_A_DECISION.search(clean(n)) for n in names) or _misread(a.label, spot)):
                found.append(("step", shown, what_matters(spot.near)))
        if any(JUST_NO.search(on_button(n)) for n in names) and (question := asks_to_save(spot.near)):
            found.append(("discard", shown, question))
        if a.serious and not found:                             # the AI says so itself, whatever the button is called
            kind = "cancel" if any(CALLS_OFF.search(clean(n)) for n in names) else kind_of_question(spot.near) or "step"
            found.append((kind, shown, what_matters(spot.near)))
        return self._worst(found, a.label, spot, a)

    def opens_a_download(self, a: Action, spot: Spot) -> bool:
        """What "Open file" opens stands beside it: then the text around it matters."""
        return bool(a.verb == "click" and BROWSERS.search(spot.app) and any(OPENS_A_DOWNLOAD.search(clean(n)) for n in _names(a, spot)))

    def _download_beside(self, near: str) -> str:
        """The file on the line of the button, or the last one above it: a list of downloads has others too, and opening the letter is not opening the program."""
        above, _, row = near.rpartition("\n")
        for text in (row, above):
            if files := [w for w in text.split() if FILE_NAME.fullmatch(w) or is_program(self.keys.shell, w) and not SITE.search(w)]:
                return files[-1]
        return ""

    def _worst(self, found: list[tuple[str, str, str]], label: str = "", spot: Spot | None = None, a: Action | None = None) -> Ask | None:
        found = [f for f in found if f[0] not in self.allowed]
        if not found:
            return None
        kind, name, note = min(found, key=lambda f: KINDS.index(f[0]))
        if spot and name == spot.text and _spelt_alike(label, name):
            name = label                                        # the same letters, and the AI is better at the small marks of Thai
        if self._covered(kind, name, spot.near if spot else "") or spot and a and self._once_more(kind, name, spot.near, a):
            return None
        return Ask(kind, clean(name) if spot else name, note)   # a button's name is tidied, a message keeps every letter

    def _covered(self, kind: str, name: str, near: str) -> bool:
        """Is this the program's own "are you sure?", right after the person's yes to us? Not when it names a number, or
        "everything", that the person has not agreed to."""
        before = self._follows
        if not before or not self._looked or before.kind != kind or kind_of_question(near) != kind:
            return False
        # The same thing, whatever it is: "อนุมัติ", and then "ต้องการอนุมัติรายการนี้หรือไม่".
        if kind not in ASKED_TWICE and not (only_by_its_verb(near) and title_of(kind, before.name) == title_of(kind, question_in(near))):
            return False
        if kind == "power" and not JUST_YES.search(on_button(name)) and not same_words(before.name, name):
            return False                                        # a yes to signing out is none to restarting
        question = re.sub(r"(?<=\d),(?=\d{3}\b)", "", question_in(near)).strip("… ")
        # "Delete … files?": the reader is not sure of the number, and leaves it out.
        many = "…" in question or ALL.search(question) or any(int(n) > 1 for n in re.findall(r"(?<![\d.,:/-])\d{1,9}(?![\d.,:/%-])(?!\s*(?:seconds?|minutes?|วินาที|นาที))", question))
        return not many or bool(ALL.search(f"{before.name} {before.note}"))

    def _once_more(self, kind: str, name: str, near: str, a: Action) -> bool:
        """The same for an approval and other steps, where the words do not tell a question from a warning: "Approve 3 orders,
        52,550 baht? Cancel, Approve", right after their yes to just that. The AI must not have marked it, for then it says
        something new. And we must see for ourselves that it is such a window, with the same numbers as on the card or with a
        way back beside the button, and not the next row of a list; and that it names no other amount or number."""
        before = self._follows
        if kind != "step" or not before or before.kind != kind or not self._looked or a.serious or not before.at or abs(a.x - before.at[0]) < 30:
            return False
        if not same_words(before.name, name) and not JUST_YES.search(on_button(name)):
            return False
        above, beside = near.rsplit("\n", 1) if "\n" in near else (near, "")
        counted = figures(above)
        if not above.strip() or "…" in above or not counted <= figures(before.shown):       # "…": a number that the reader is not sure of
            return False
        return bool(counted) or any(WAY_BACK.search(w) for w in clean(beside).split())

    def after_click(self, a: Action, spot: Spot) -> None:
        self._done()
        if self._field and self._picked and _belongs(self._field.text, self._picked):
            self._field.chosen = self._picked
        name = next((n for n in (spot.name, a.label, spot.text) if n.strip()), "")
        if _accepts_terms(_names(a, spot), spot.role):
            self._tick("☑ " + short(name, 160))
            name = ""
        self._picked = name if self._field else ""
        self.last_label = " ".join(dict.fromkeys(x for x in (a.label, spot.name) if x))
        self._field, self._shell_text = (self._field if self._picked else None), ""
        self._command_box = self._command_box and not spot.app      # they have clicked into the box itself
        self._pasted = bool(PASTES.search(clean(a.label)) or PASTES.search(clean(spot.name)))
        self._over = "line" if a.verb == "triple" else ""
        if a.verb in ("middle", "right", "drag") and (not spot.app or TERMINALS.search(spot.app)):
            self.line.unsure = True                             # the middle button pastes, and so does the menu
        elif self._tabs and TERMINALS.search(spot.app) and re.search(r"\btab\b|แท็บ", a.label, re.I):
            self.line = CommandLine(self.keys, unsure=True)

    def _tick(self, what: str) -> None:
        kept = [w for w in self.fields if w.text != what]
        self.fields = kept if len(kept) < len(self.fields) else [*kept, Written("", what)][-20:]

    # ---- typing

    def before_type(self, a: Action, focus: Focus) -> Ask | Refuse | None:
        self._focus, text, self._agreed = focus, a.text, None
        if self._is_password(text, focus):
            return Refuse("password")
        if looks_like_card(text) or (CARD_FIELD.search(f"{focus.name} {self.last_label}") and re.search(r"\d{4}", text)):
            return Refuse("secret")
        if is_terminal(focus):
            ask = self._enter(focus, text)
        elif re.match(r"\s*(?:javascript|vbscript)\s*:|\s*data:[\w+./-]*[;,]", text, re.I):
            return Refuse("address")
        elif re.match(r"\s*https?://\S+\s*\Z", text, re.I) and (text.endswith("\n") or SEARCH_FIELD.search(f"{focus.name} {self.last_label}")) and tells_somebody(text, self.asked):
            ask = self._worst([("step", text.strip(), "")])
        elif "\n" in text and self._may_run(focus, self._shell_text + text):
            ask = self._shell_runs(self._shell_text + text.split("\n")[0], focus)
        elif ("\n" in text and CHATS.search(f"{focus.app} {focus.title}") or text.endswith("\n") and self._enter_sends(focus)) \
                and not SEARCH_FIELD.search(f"{focus.name} {self.last_label}"):
            ask = self._worst([("send", short((self._field.text if self._field and not self._picked else "") + text, 600), "")])
        else:
            ask = None
        return ask or (self._worst([("step", a.label or short(text, 200), "")]) if a.serious else None)

    def _is_password(self, text: str, focus: Focus) -> bool:
        if focus.password or focus.role == "password field":
            return True
        where = focus.name if focus.editable else f"{focus.name} {self.last_label}"
        return bool(text.strip() and PASSWORD_FIELD.search(where) and not NOT_A_PASSWORD.search(where))

    def after_type(self, a: Action) -> None:
        self._done()
        if self._picked:                                        # that click was no choice, it went to another field
            self._field, self._picked = None, ""
        f = self._focus
        if is_terminal(f):
            self.line.type(a.text)
            self._asks = "" if "\n" in a.text else self._asks
            return
        if self._may_run(f):
            self._shell_text = (self._shell_text + a.text).rpartition("\n")[2]
            self._box_left = self._box_left or "\n" in a.text
        if a.text.strip() and not SEARCH_FIELD.search(f"{f.name} {self.last_label}"):
            where, window = self._field.where if self._field else short(f.name or self.last_label, 40), _site(f.title)
            if self._over:                                      # typed over: only the new text is there now
                self.fields = [w for w in self.fields if w is not self._field and not (where and (w.where, w.window) == (where, window) and (self._over == "all" or "\n" not in w.text))]
                self._field = None
            if self._field is None:
                self._field = Written(where, "", window=window)
                self.fields = [*self.fields, self._field][-20:]
            self._field.text = (self._field.text + a.text)[-8000:]
        self._over = ""
        if "\n" in a.text and CHATS.search(f"{f.app} {f.title}"):
            self._sent()

    # ---- keys

    def before_key(self, a: Action, focus: Focus) -> Ask | Refuse | None:
        self._focus, self._agreed = focus, None
        pressed = self.keys.presses(a)
        if SCRIPT_EDITORS.search(focus.app):
            if RUNS_THE_SCRIPT & set(pressed):
                return Ask("command", short(self._field.text if self._field else self.line.text, 600) or "…")
        elif is_terminal(focus) and self.keys.shell == "windows" and not ASKS_BEFORE_PASTING.search(focus.app) and any(
                k in PASTE and (k[0] == {"Control", "Shift"} or "powershell" not in focus.app.lower()) for k in pressed):
            return Ask("command", "…")                          # its old window runs each line of it at once; PowerShell only when it is not asked itself
        if is_terminal(focus):
            ask = self._enter(focus, pressed=pressed)
            return ask or (Ask("command", self.line.text.strip() or a.text) if a.serious else None)
        if (focus.password or focus.role == "password field") and any(_writes(*k) for k in pressed):
            return Refuse("password")
        found = []
        tab, before = self._after_tab, self._before
        for i, (held, key) in enumerate(pressed):
            if before in CLOSES and (held, key) in THROWS_AWAY and not BROWSERS.search(focus.app) and (i or held or not focus.editable):       # i: of the focus we only know what it was before
                found.append(("discard", a.label or a.text, ""))
            elif before == WINDOWS_X and key == "u" and self.keys.shell == "windows":
                found.append(("power", a.text, ""))             # the menu of Start: shut down, sign out
            elif before != WINDOWS_V or key not in ENTER or self.keys.shell != "windows":       # that takes something from the list of what was copied, and puts it where the cursor is
                found += self._press_means(held, key, focus, tab)
            tab, before = key == "Tab", (held, key)
        if a.label and (kind := kind_of_label(a.label)) and not (kind == "delete" and _comes_back(pressed, focus)):
            found.append((kind, a.label, ""))
        if a.serious and not found:
            found.append(("step", a.label or a.text, ""))
        return self._worst(found)

    def _press_means(self, held: frozenset[str], key: str, focus: Focus, after_tab: bool) -> list[tuple[str, str, str]]:
        """What pressing one combination outside a terminal asks for."""
        where, combo = f"{focus.app} {focus.title}", (held, key)
        text = short(self._field.text, 600) if self._field else ""
        if combo in self.keys.deletes and not focus.editable:
            return [("delete", self.last_label or self.keys.deletes[combo], "")]
        if combo in self.keys.leaves or combo in self.keys.ends and (not focus.app or focus.title == ONLY_ICONS):
            return [("power", (self.keys.leaves | self.keys.ends)[combo], "")]
        if combo in self.keys.opens and not focus.editable and focus.role not in BUTTONS and TAKES_BACK.search(focus.app) and not DOCUMENTS.search(focus.app) \
                and (file := self._runs_if_opened(focus.role, focus.file, focus.name, self.last_label)):
            return [("account", file, "")]
        if focus.role in BUTTONS and key == "y" and not held - {"Alt"} and not focus.editable and not BROWSERS.search(focus.app):
            return [("step", "Y", focus.title)]                             # "Yes" in a window whose question nobody has read
        if combo in self.keys.sends and MAILS.search(where):
            return [("send", text or focus.title, "")]
        if key not in ENTER and key != "space":
            return []
        if focus.default and key in ENTER and not held:
            ask = self.before_click(Action("click"), Spot(name=focus.default, role="button"))
            if isinstance(ask, Ask):
                return [(ask.kind, ask.name, ask.note)]
        if focus.role in BUTTONS and not focus.editable and not held:       # it presses the button that has the focus
            ask = self.before_click(Action("click"), Spot(name=focus.name, role=focus.role, unread=True))
            return [(ask.kind, ask.name, ask.note)] if isinstance(ask, Ask) else []
        if after_tab and self.fields and MAILS.search(where) and not held:
            return [("send", focus.title, "")]                              # after the text of a mail, Tab goes to its Send button
        if key == "space":
            return []
        if self._may_run(focus, self._shell_text):
            ask = self._shell_runs(self._shell_text or text, focus)
            return [(ask.kind, ask.name, ask.note)] if ask else []
        field_ = focus.name or self.last_label
        if held & {"Control", "Super"}:
            return [("send", text or focus.title, "")] if text or MAILS.search(where) or CHATS.search(where) or WRITES_TO_PEOPLE.search(field_) else []
        return [("send", text, "")] if text and self._enter_sends(focus) and not held and not SEARCH_FIELD.search(field_) else []

    # ---- in a terminal

    def _enter(self, focus: Focus, text: str = "", pressed: list[Combo] = ()) -> Ask | None:
        """Whether typing this, or pressing these keys, needs a yes in a terminal."""
        back = focus.runs == "" and self._program
        if back:                                                # what ran there has ended, and the shell shows a new line
            self.line = CommandLine(self.keys, unsure=self._theirs)
        if focus.runs is not None:
            self._program = focus.runs
            if focus.runs == "":
                self.line.busy = False                          # nothing waits for an answer
            else:
                self._theirs = False
        line = copy.copy(self.line)
        ran = line.type(text) + [r for held, key in pressed for r in line.press(held, key)]
        programs = set((focus.runs or "").split())
        if not ran or not programs or programs & TAKES_COMMANDS:
            return self._runs(ran)
        if self._leaving:                                       # "save it? y", or the shell already: then one letter does no harm
            return self._runs([r for r in ran if len(r[0].strip("… ")) > 1])
        if programs & EDITORS:                                  # Enter alone keeps the name that the file has
            text = "\n".join(r[0] for r in ran).strip("… ")
            return Ask(self._asks, text) if self._asks == "command" or self._asks and text else None
        if programs & PAGERS:
            return self._runs([r for r in ran if RUNS_FROM_A_PAGER.search(r[0].strip("… "))])
        if "answer" in self.allowed:
            return None
        return Ask("answer", "\n".join(r[0].strip() or "↵" for r in ran), focus.runs or "")

    def _in_program(self, held: frozenset[str], key: str) -> None:
        """A key has gone to whatever runs in the terminal."""
        programs = set(self._program.split())
        if held == {"Control"} and key in ("c", "d", "z") or programs & EDITORS and held == {"Control"} and key == "x" and not self._asks \
                or programs & PAGERS and not held and key == "q":
            self._leaving, self.line = bool(programs), CommandLine(self.keys) if programs else self.line
        if programs & EDITORS and held == {"Control"}:
            self._asks = {"t": "command", "r": "command", "o": "overwrite", "c": "", "g": ""}.get(key, self._asks)      # Ctrl+R: a file to read, or a command
        elif key in ENTER:
            self._asks = ""

    def _enter_sends(self, focus: Focus) -> bool:
        """In a chat, and in a box for comments."""
        where = f"{focus.app} {focus.title}"
        return bool(CHATS.search(where) or WRITES_TO_PEOPLE.search(focus.name or self.last_label) and not MAILS.search(where))

    def after_key(self, a: Action) -> None:
        last = self._before
        self._done()
        terminal = is_terminal(self._focus)
        for held, key in self.keys.presses(a):
            before, last = last, (held, key)
            self._before = last
            if terminal:
                if held == self.keys.of_terminals and key in ("t", "n"):
                    self.line, self._tabs = CommandLine(self.keys), True
                elif self._tabs and (held == {"Control"} and key in ("Prior", "Next") or "Control" in held and key == "Tab" or held == {"Alt"} and key.isdigit()):
                    self.line = CommandLine(self.keys, unsure=True)
                else:
                    self.line.press(held, key)
                    self._in_program(held, key)
                continue
            self._after_tab = key == "Tab"
            over, self._over = self._over, "all" if held == self.keys.with_a and key == "a" else ""
            if before == WINDOWS_V and key in ENTER and self.keys.shell == "windows":
                pass
            elif key in ENTER and "Shift" not in held:
                if held or CHATS.search(f"{self._focus.app} {self._focus.title}"):
                    self._sent()
                self._elsewhere()                               # the cursor may be in another place now
            elif key in ("Tab", "Escape"):
                kept = self._shell_text, self._pasted or self._command_box, self._command_box       # it completes the command, or goes on to the button
                stays = key == "Tab" and (self._command_box and not self._box_left or self._runs_in(self._focus))
                self._elsewhere()
                if stays:
                    self._shell_text, self._pasted, self._command_box = kept
            elif held == self.keys.with_a and key == "l" or held == {"Alt"} and key == "d":
                self._elsewhere("address bar")
            elif (held, key) in OPENS_THE_CONSOLE and BROWSERS.search(self._focus.app):
                self._elsewhere()
                self._console = key != "F12" or not self._console
            elif (held, key) in self.keys.runs or (held, key) in self.keys.searches or key == "Super_L":
                self._elsewhere()
                self._command_box, self._box_left = (held, key) in self.keys.runs, False
            elif key in ("BackSpace", "Delete") and self._field and (over or key == "BackSpace"):
                self._field.text = "" if held or over else self._field.text[:-1]
            elif key == "v" and held >= self.keys.with_a or (held, key) == WINDOWS_V and self.keys.shell == "windows" or key == "Insert" and "Shift" in held or key in ("Up", "Down") and self._command_box:
                self._pasted = True

    def _elsewhere(self, label: str = "") -> None:
        self.last_label, self._field, self._picked, self._shell_text, self._pasted, self._command_box = label, None, "", "", False, False

    # ---- everything else

    def after_other(self, a: Action) -> None:
        """Another page, program or place: what they agreed to does not reach that far."""
        self._follows = self._agreed = self._before = None
        self._console = False
        self._box_left = self._box_left or a.verb in ("open", "url")

    def before_url(self, address: str, serious: bool = False) -> Ask | Refuse | None:
        s = address.strip()
        web = re.match(r"https?://[^\s]+\Z", s, re.I) or re.match(r"mailto:[^\s]+\Z", s, re.I)
        host = re.match(r"(?:[\wั-๎-]+\.)+[^\W\d_]{2,}(?::\d+)?(?:[/?#]\S*)?\Z", s) or re.match(r"(?:localhost|\d{1,3}(?:\.\d{1,3}){3})(?::\d+)?(?:/\S*)?\Z", s, re.I)
        if not web and not host:
            return Refuse("address")
        return self._worst([("step", s, "")]) if serious or tells_somebody(s, self.asked) else None

    def before_other(self, a: Action) -> Ask | None:
        return self._worst([("step", a.label or a.text or a.raw, "")]) if a.serious else None

    # ---- helpers

    def _runs(self, ran: list[tuple[str, bool]]) -> Ask | None:
        """The question before commands run. It shows the commands themselves. Never part of a "yes to all"."""
        if all(fine for _, fine in ran):
            return None
        return Ask("command", "\n".join(line for line, _ in ran).strip() or "↵")

    def _runs_if_opened(self, role: str, *names: str) -> str:
        """The first of these names that is one of a file that runs. On a Mac the name of a row goes on: "x.command Today 4 KB"."""
        for name in names:
            words = name.split() if role in ("row", "tree item") else []
            for s in (name, *(" ".join(words[:i]) for i in range(1, len(words)))):
                if is_program(self.keys.shell, s):
                    return s
        return ""

    def _may_run(self, focus: Focus, text: str = "…") -> bool:
        """Enter goes to the desktop's own search, to the box for commands (on some desktops that is a window like others), or to another
        place where Windows runs this. A box that has been left counts only while no program has the keyboard: after a command that does not
        exist it stays open."""
        return not focus.app or self._command_box and not self._box_left or self._runs_in(focus, text)

    def _runs_in(self, focus: Focus, text: str = "…") -> bool:
        """text: what stands there. Without it: whether anything would run there."""
        if focus.commands or self._in_console(focus):
            return True
        return runs_in(self.keys.shell, focus.app, focus.title, f"{focus.name} {self.last_label}".strip(), ("… " if self._pasted else "") + text)

    def _in_console(self, focus: Focus) -> bool:
        if not BROWSERS.search(focus.app) or SEARCH_FIELD.search(f"{focus.name} {self.last_label}"):
            return False
        return bool(CONSOLES.search(focus.name) or CONSOLES.search(focus.title) or self._console and not (focus.name and focus.editable))

    def _shell_runs(self, text: str, focus: Focus) -> Ask | None:
        if self._command_box or self._runs_in(focus, text):     # whatever stands in there, also when we have not written it
            return Ask("command", (("… " if self._pasted else "") + text.strip()).strip() or "↵")
        kind = "account" if is_program(self.keys.shell, text) else kind_of_label(text)
        return self._worst([(kind, text.strip(), "")]) if text.strip() and kind else None

    def _sent(self) -> None:
        self.fields, self._field = [], None

    def _done(self) -> None:
        """A step was carried out."""
        if self._agreed and self._agreed.kind in LEAVES:
            self._sent()
        self._follows, self._agreed, self._after_tab, self._looked = self._agreed, None, False, False
        self._before = None


def _comes_back(pressed: list[Combo], focus: Focus) -> bool:
    """These keys take away nothing for good: Ctrl+Z brings back what stood in a document or a field, and from the file manager it only
    goes to the trash. Enter may confirm anything, and what goes past the trash is another matter, see _press_means."""
    return (focus.editable or bool(TAKES_BACK.search(focus.app))) and not any(key in ENTER or key == "space" for _, key in pressed)


def _names(a: Action, spot: Spot) -> list[str]:
    """What a button is called: by its program, by the pixels, and by the AI. Of two that are as serious, the card shows the
    first: what is really there."""
    return [n for n in (spot.name, spot.text, a.label) if n.strip()]


def _is_button(spot: Spot) -> bool:
    """Would a triple click press it, or select a line? Where nobody says what it is, a few words like "ชำระเงิน" are a button."""
    words = clean(spot.text)
    return spot.role in BUTTONS or spot.role not in ("field", "document") and len(words) < 25 and len(words.split()) < 4 and bool(kind_of_label(words))


def _accepts_terms(names: list[str], role: str) -> bool:
    """A box to tick below a form: "I have read the terms and accept them". A button with these words is another matter."""
    others = [n for n in names if not ACCEPTS_TERMS.search(clean(n))]
    return role == "checkbox" and len(others) < len(names) and not any(map(kind_of_label, others)) and not any(AND_MORE.search(n) for n in names)


def _belongs(typed: str, picked: str) -> bool:
    """Was it picked from a list that the typed text had opened?"""
    a, b = clean(typed).lower(), clean(picked).lower()
    return len(a) > 1 and a in b


def _misread(label: str, spot: Spot) -> bool:
    """The AI says "OK", the reader has made out something else there and no question above it: then it is not known what
    this button says yes to."""
    return bool(spot.text and not spot.near and SURELY_A_YES.search(clean(label)) and not JUST_YES.search(on_button(spot.text)))


def _site(title: str) -> str:
    """The part of a window's title that stays the same: "(3) Inbox - me - Gmail - Google Chrome" -> "Gmail | Google Chrome"."""
    return " | ".join(re.split(r"\s[-–—|·]\s", title)[-2:])


def _spelt_alike(a: str, b: str) -> bool:
    """The same letters and numbers, whatever the marks above and below them. One other letter may be another customer."""
    a, b = (re.sub(r"[^\w฿$]|[ัิ-ฺ็-๎]", "", clean(s).lower()) for s in (a, b))
    return bool(a) and a == b


def same_words(a: str, b: str) -> bool:
    """The same words, apart from what a reader of pixels gets wrong. Different numbers are never the same."""
    a, b = clean(a).lower(), clean(b).lower()
    if not a or not b:
        return False
    figures = [re.sub(r"\D", "", s.replace("฿", "8")) for s in (a, b)]
    return figures[0] == figures[1] and SequenceMatcher(None, a, b).ratio() >= 0.7
