"""Typing and pressing keys.

Text does not go through the keys at all: a stroke carries its own characters. So Thai, emoji and everything else work whatever keyboard is chosen,
an input method for Chinese does not turn our Latin letters into something else, and nobody's keyboard has to be switched. New lines and tabs are
the exception: a stroke that begins with one loses everything behind it, and the address bar of Chrome does not go anywhere.

Each stroke carries one character. Safari puts longer pieces down in another order when they come quickly, and nobody can tell which other programs show
their texts with WebKit. The few that have been seen to take pieces get them: that is three times as fast.

A few programs pass on keys and not characters, because another computer is in their window. They get the keys that type the text.

A modifier that the person holds changes nothing: every event says itself what is held.
"""
from __future__ import annotations

import threading
import time
import unicodedata
from contextlib import contextmanager
from typing import TYPE_CHECKING, Callable, Iterator, Sequence

from ..keys import PACES, Combo, typeable
from ..person import wait_for_modifiers
from ..stop import Refused, Stop
from . import ax, carbon, fields, quartz
from .apps_files import TERMINALS
from .keymap import MEDIA, MODIFIERS, NAMED, OWN, RETURN, STATES, TAB, TYPING, Layout, Stroke
from .mainloop import on_main

if TYPE_CHECKING:
    from .screen import Screen

MOST = 16                       # UTF-16 units in one stroke. Older systems cut off what comes after the 20th, without a word
AFTER = 0.001                   # seconds between two characters, besides the 2 ms that each is down. Safari lost some at 1 ms together
ASK = 6                         # characters after which we ask again whether the keyboard is still there
AHEAD = 48                      # characters that a program may be behind: what waits for it is not kept for ever
GAP = 0.008                     # between the strokes of a shortcut; closer together some programs miss that a key went up
REPEAT_AFTER, REPEAT = 0.4, 0.033       # a key that is held: only real keyboards repeat by themselves
IN_PIECES = frozenset({"com.google.Chrome", "com.apple.Terminal", "com.apple.TextEdit"})
IN_A_FIELD = frozenset({Combo(("Super_L",), "a"), Combo(("Super_L",), "v"), Combo((), "BackSpace"), Combo((), "Delete")})      # else they would act on something else
PROPOSES = frozenset({"com.apple.Safari", "com.apple.SafariTechnologyPreview"})         # see _proposed
PROPOSED = 0.3                  # seconds after the last letter until Safari has done with it. Wrong of 270 addresses: 24 without, 4 at 0.2, 1 at 0.3
ENTER = frozenset({Combo((), "Return"), Combo((), "KP_Enter")})
KEYS_ONLY = frozenset({"com.apple.ScreenSharing", "com.apple.ScreenContinuity", "com.apple.iphonesimulator", "com.microsoft.rdc.macos",
                       "com.parallels.desktop.console",
                       "com.vmware.fusion", "com.utmapp.UTM", "org.virtualbox.app.VirtualBoxVM", "com.philandro.anydesk", "com.teamviewer.TeamViewer",
                       "com.carriez.rustdesk", "com.citrix.receiver.icaviewer.mac", "com.p5sys.jump.mac.viewer"})


def clusters(text: str) -> Iterator[str]:
    """What a person takes for one character: a Thai consonant with its vowel and tone mark, a flag, a family of four."""
    out, flags = "", 0
    for ch in text:
        n = ord(ch)
        flag = 0x1F1E6 <= n <= 0x1F1FF
        joins = out and (unicodedata.category(ch) in ("Mn", "Me", "Mc") or ch in "‍ำຳ" or 0x1F3FB <= n <= 0x1F3FF or 0xE0020 <= n <= 0xE007F
                         or out[-1] == "‍" or flag and flags % 2 == 1)
        if joins:
            out += ch
        else:
            if out:
                yield out
            out, flags = ch, 0
        flags = flags + 1 if flag else 0
    if out:
        yield out


def units(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def strokes(text: str, most: int = 1) -> Iterator[str | int]:
    """The text cut into strokes: about so many characters each, or key codes for new lines and tabs. No character is cut in two."""
    piece = ""
    for c in clusters(text):
        key = {"\n": RETURN, "\t": TAB}.get(c)
        if piece and (key is not None or len(piece) + len(c) > most or units(piece + c) > MOST):
            yield piece
            piece = ""
        if key is not None:
            yield key
            continue
        for ch in c:                            # a very long one goes in several pieces, but no surrogate pair is torn apart
            if units(piece + ch) > MOST:
                yield piece
                piece = ""
            piece += ch
    if piece:
        yield piece


class Keyboard:
    """See Keyboard in driver/system.py."""

    def __init__(self, screen: Screen, stop: Stop, modifier_at: Callable[[], float]):
        self._screen, self._hands, self._stop, self._modifier_at = screen, screen.hands(), stop, modifier_at
        self._layout = Layout(lambda: on_main(lambda: carbon.translate_layout(STATES, TYPING)))
        self._down: list[tuple[int, int]] = []          # (key code, flags once it is up again), in the order in which they went down
        self._hanging = 0                               # modifiers that somebody left, such as a remote desktop: they have no effect on what we send

    # ---- text

    def type(self, text: str, speed: str, generation: int, window: int, same_place: Callable[[], None], check: Callable[[], None] | None = None) -> None:
        """Raises "garbled" when it does not stand in the field that was clicked. What it says goes to the AI."""
        pace, text = PACES[speed], typeable(text)
        self.free(generation)
        w = self._screen.describe(window)
        tells = fields.ready(w.pid, self._stop, generation) if w and self._clicked(w.pid) and not (KEYS_ONLY | TERMINALS) & set(w.names) else None
        due = time.monotonic()
        asked = seen = 0                                # so many characters ago
        most = pace.batch if w and IN_PIECES & set(w.names) else 1
        for stroke in self._keys_for(text) if w and KEYS_ONLY & set(w.names) else strokes(text, most):
            self._stop.wait(due - time.monotonic(), generation)
            if not asked:                               # asking takes longer than writing
                self._visible()
                same_place()
                if check:
                    check()
            if w and most == 1 and seen >= min(pace.ahead, AHEAD):
                ax.get(ax.app(w.pid), "AXRole")         # it answers when it has worked off what came before. Chrome has not needed that, and is slow to answer
                seen = 0
            self._stop.check(generation)
            if isinstance(stroke, str):
                self._hands.text(stroke)
            else:
                if stroke == RETURN and w and PROPOSES & set(w.names):
                    self._proposed(w.pid, generation)
                self._tap(*(stroke if isinstance(stroke, Stroke) else Stroke(stroke)))
            quartz.nap(AFTER)
            now = len(stroke) if isinstance(stroke, str) else 1
            asked, seen = (asked + now if asked + now < min(pace.batch, ASK) else 0), seen + now
            due = max(due + pace.pause * now / pace.batch, time.monotonic())
        if tells:
            fields.look(text, tells, self._stop, generation)

    def _keys_for(self, text: str) -> list[Stroke]:
        found = [Stroke({"\n": RETURN, "\t": TAB}[c]) if c in "\n\t" else self._layout.find(c) for c in text]
        if None in found:
            raise Refused("bad", f"this window takes only keys, and no key of the keyboard types {text[found.index(None)]!r}")
        return found

    @staticmethod
    def _visible() -> None:
        if carbon.secure_input():
            raise Refused("blind", "a program hides the keyboard, so nobody could stop us by pressing a key")

    # ---- combinations

    def _clicked(self, pid: int) -> bool:
        """Was the last thing that we did a click on the place where the mouse is, in this program?"""
        return self._hands.clicked is not None and self._hands.clicked[1] == pid and quartz.near(self._hands.clicked[0], quartz.pointer())

    def press(self, combo: Combo, generation: int, check: Callable[[], None] | None = None) -> None:
        clicked = None
        if self._hands.clicked and combo in IN_A_FIELD and (w := self._screen.describe(self._screen.active())) and self._clicked(w.pid):
            clicked = self._hands.clicked
            fields.ready(w.pid, self._stop, generation)
        if combo in ENTER and self._hands.written and (w := self._screen.describe(self._screen.active())) and PROPOSES & set(w.names):
            self._proposed(w.pid, generation)
        with self._pressed(combo, generation, check):
            quartz.nap(GAP)                     # not to be interrupted: a press must become a whole stroke
        self._hands.clicked = clicked           # with these the keyboard stays in the field

    def _proposed(self, pid: int, generation: int) -> None:
        """Right before an Enter. Safari proposes an address for the letters so far, and Enter takes the proposal. That comes late: one time in eleven it was
        still one for the first letters, and another page was opened, although the right address had stood in the field for 0.2 s. So nobody sees in the
        field when it is over; only time helps."""
        if self._hands.written and fields.addresses(pid):
            self._stop.wait(self._hands.written + PROPOSED - time.monotonic(), generation)

    @contextmanager
    def hold(self, combo: Combo, generation: int, check: Callable[[], None] | None = None) -> Iterator[None]:
        """The key repeats like one that a finger rests on."""
        with self._pressed(combo, generation, check) as code:
            over = threading.Event()
            repeats = threading.Thread(target=self._repeat, args=(code, self._hands.flags, generation, over), name="repeat", daemon=True)
            if code is not None:
                repeats.start()
            try:
                yield
            finally:
                over.set()
                if code is not None:
                    repeats.join()

    def _repeat(self, code: int, flags: int, generation: int, over: threading.Event) -> None:
        over.wait(REPEAT_AFTER)
        while not over.is_set():
            try:
                self._stop.check(generation)
            except Refused:
                return
            self._hands.key(code, True, flags, OWN.get(code, 0), repeat=True)
            quartz.nap(REPEAT)

    @contextmanager
    def _pressed(self, combo: Combo, generation: int, check: Callable[[], None] | None) -> Iterator[int | None]:
        """Gives the code of the key that is down, None when that is no key that repeats."""
        self._visible()
        mods, stroke = self._resolve(combo)
        if check:
            check()
        self._stop.check(generation)
        try:
            if combo.key in MEDIA:
                self._hands.media(MEDIA[combo.key])
                yield None
                return
            for name in mods:
                self._press_modifier(name, generation)
            if stroke:
                self._hands.key(stroke.code, True, self._hands.flags, OWN.get(stroke.code, 0))
                self._down.append((stroke.code, self._hands.flags))
            elif combo.key not in MODIFIERS:            # a character that no key types: it can only be written
                self._hands.text(combo.key)
            yield stroke.code if stroke else None
        finally:
            self.release()

    @contextmanager
    def modifiers(self, names: Sequence[str], generation: int) -> Iterator[None]:
        """The mouse events carry the flags as well: some programs ask for the one, some for the other."""
        try:
            for name in names:
                self._press_modifier(name, generation)
            yield
        finally:
            self.release()

    def _resolve(self, combo: Combo) -> tuple[list[str], Stroke | None]:
        mods = list(dict.fromkeys(combo.mods))
        if combo.key in MEDIA:
            return [], None
        if combo.key in MODIFIERS:                      # nothing but modifiers
            return [*mods, combo.key], None
        if combo.key in NAMED:
            stroke = Stroke(NAMED[combo.key])
        elif len(combo.key) == 1:
            stroke = self._layout.find(combo.key, tuple(mods))
        else:
            raise Refused("bad", f"a Mac has no such key: {combo.key}")
        if stroke and stroke.shift and not {"Shift_L", "Shift_R"} & set(mods):
            mods.append("Shift_L")
        return mods, stroke

    def _press_modifier(self, name: str, generation: int) -> None:
        code, flag, side = MODIFIERS[name]
        before = self._hands.flags
        if before & flag:
            return
        self._stop.check(generation)
        self._hands.flags = before | flag | side
        self._hands.key(code, True, self._hands.flags)
        self._down.append((code, before))
        quartz.nap(GAP)

    def _tap(self, code: int, shift: bool = False) -> None:
        if shift:
            self._hands.key(MODIFIERS["Shift_L"][0], True, MODIFIERS["Shift_L"][1])
        flags = MODIFIERS["Shift_L"][1] if shift else 0
        self._hands.key(code, True, flags, OWN.get(code, 0))
        quartz.nap(0.002)
        self._hands.key(code, False, flags)
        if shift:
            self._hands.key(MODIFIERS["Shift_L"][0], False, 0)

    # ---- keys that are down

    def free(self, generation: int) -> None:
        """The person holds Cmd or the like, perhaps for a shortcut: they finish it first. What hangs after that has no effect on our events."""
        def held() -> bool:
            return quartz.held() not in (0, self._hanging)
        if not self._down and held():
            self._hanging = 0 if wait_for_modifiers(held, self._modifier_at, self._stop, generation) else quartz.held()

    def release(self) -> None:
        while self._down:
            code, flags = self._down.pop()
            self._hands.flags = flags
            self._hands.key(code, False, flags)
            if self._down:
                quartz.nap(GAP)

    def tidy(self) -> float | None:
        return None                                     # nothing is borrowed

    def layout_changed(self) -> None:
        self._layout.forget()

    def close(self) -> None:
        self.release()
        quartz.nap(0.1)                                 # what is still on its way when the source of the events goes away is lost
