"""Which key, layout and modifiers give which character on this keyboard, read from the X server."""
from __future__ import annotations

import ctypes as C
import unicodedata
from typing import NamedTuple

from .x11 import SHIFT, X, XKB_CORE_KEYBOARD, Display

_XKB = C.CDLL("libxkbcommon.so.0")          # GTK needs it too, so it is always there
_XKB.xkb_keysym_to_utf32.argtypes, _XKB.xkb_keysym_to_utf32.restype = [C.c_uint32], C.c_uint32
_XKB.xkb_utf32_to_keysym.argtypes, _XKB.xkb_utf32_to_keysym.restype = [C.c_uint32], C.c_uint32
X.XKeysymToString.argtypes, X.XKeysymToString.restype = [C.c_ulong], C.c_char_p

_TYPES_SYMS_MODMAP = 0b111
_MAIN_BLOCK = 94                            # keycodes above it are odd ones some layouts fill with duplicates
_CAPS_AND_NUM = 0b00010010                  # Lock and Mod2: levels that need them are not used


class Stroke(NamedTuple):
    code: int
    group: int | None                       # layout number, None when the key is the same in all of them
    mods: int                               # modifier bits that must be down


def keysym_of(ch: str) -> int:
    """The keysym for a character that no layout has."""
    return _XKB.xkb_utf32_to_keysym(ord(ch)) or 0x01000000 | ord(ch)


def named(name: str) -> int:
    """The number of a keysym such as "Return", 0 when there is no such name."""
    return X.XStringToKeysym(name.encode())


class Keymap:
    def __init__(self, d: Display, borrowed: frozenset[int] = frozenset()):
        """`borrowed` are keys we filled ourselves for a moment: they still count as unused."""
        self._chars: dict[str, list[Stroke]] = {}
        self._syms: dict[int, list[Stroke]] = {}
        self.unused: list[int] = []
        self.modifier: dict[int, int] = {}          # keycode -> modifier bits it sets
        self.groups = 1
        desc = X.XkbGetMap(d.p, _TYPES_SYMS_MODMAP, XKB_CORE_KEYBOARD)
        if not desc:
            raise RuntimeError("the X server does not tell its keyboard layout")
        try:
            self._read(desc.contents, borrowed)
        finally:
            X.XkbFreeKeyboard(desc, 0, 1)
        self.latin = next((g for g in range(self.groups) if any(s.group == g for s in self._chars.get("a", []))), 0)
        self.names = {name.lower(): name for name in map(self._name, self._syms) if len(name) > 1}

    def _read(self, desc, borrowed: frozenset[int]) -> None:
        m = desc.map.contents
        for code in range(desc.min_key_code, desc.max_key_code + 1):
            entry = m.key_sym_map[code]
            groups, empty = entry.group_info & 0x0F, True
            for g in range(groups if code not in borrowed else 0):
                levels = self._levels(m.types[entry.kt_index[g]])
                for level in range(min(entry.width, len(levels))):
                    sym = m.syms[entry.offset + g * entry.width + level]
                    if not sym:
                        continue
                    empty = False
                    if levels[level] is not None:
                        self._add(sym, Stroke(code, g if groups > 1 else None, levels[level]))
            if empty:
                self.unused.append(code)
            else:
                self.groups = max(self.groups, groups)
                if m.modmap[code]:
                    self.modifier[code] = m.modmap[code]
        for strokes in (*self._chars.values(), *self._syms.values()):
            strokes.sort(key=lambda s: (s.code > _MAIN_BLOCK, s.mods.bit_count(), s.code))

    @staticmethod
    def _levels(kind) -> list[int | None]:
        """For each shift level the modifiers that reach it, None when only Caps or Num Lock would."""
        out: list[int | None] = [0] + [None] * (kind.num_levels - 1)
        for i in range(kind.map_count):
            e = kind.map[i]
            need = e.mods.mask
            if e.active and 0 < e.level < len(out) and not need & _CAPS_AND_NUM:
                best = out[e.level]
                if best is None or need.bit_count() < best.bit_count():
                    out[e.level] = need
        return out

    def _add(self, sym: int, stroke: Stroke) -> None:
        self._syms.setdefault(sym, []).append(stroke)
        if 0xFD00 <= sym <= 0xFFFF:
            return                          # keys with a function; the plus of the number pad is not our plus
        if cp := _XKB.xkb_keysym_to_utf32(sym):
            self._chars.setdefault(chr(cp), []).append(stroke)

    @staticmethod
    def _name(sym: int) -> str:
        return (X.XKeysymToString(sym) or b"").decode()

    # ---- asking

    def char(self, ch: str, group: int) -> Stroke | None:
        """How to type a character, preferably without leaving layout `group`."""
        found = self._chars.get(ch)
        if not found:
            return None
        return next((s for s in found if s.group in (None, group)), found[0])

    def shortcut(self, key: str) -> Stroke | None:
        """How to press a key of a combination: letters always from the Latin layout, whatever is active.
        `key` is one character or the X name of a key."""
        if len(key) > 1:
            found = self._syms.get(named(key))
            return found[0] if found else None
        stroke = self.char(key, self.latin)
        if stroke and stroke.group not in (None, self.latin):
            # a letter of another alphabet (ctrl and ก): the program expects the Latin letter on that key
            return Stroke(stroke.code, self.latin, stroke.mods)
        return stroke

    def holding(self, mods: int) -> list[int]:
        """The keys to hold for these modifier bits."""
        out = []
        for bit, name in ((SHIFT, "Shift_L"), (1 << 7, "ISO_Level3_Shift"), (1 << 5, "ISO_Level5_Shift")):
            if mods & bit:
                stroke = self.shortcut(name)
                if stroke is None:
                    raise LookupError(f"no key on this keyboard holds {name}")
                out.append(stroke.code)
                mods &= ~bit
        if mods:
            raise LookupError(f"no key found for modifier bits {mods:#x}")
        return out


def typeable(text: str) -> str:
    """The text without what no key can give: line ends in one form, no control characters."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return "".join(c for c in text if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Cs"))
