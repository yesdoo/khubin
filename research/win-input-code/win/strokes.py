"""Which key of Windows belongs to a name of tandem/driver/keys.py, or to a character.

A key is told by its virtual key (what programs look at) and its scan code (what remote desktops, virtual machines and games
look at). We always send both. The scan codes are those of Microsoft's table "Scan Codes" in "Keyboard Input Overview"; 0xE0
in front means the extended key, without which the arrows would be those of the number pad.
"""
from __future__ import annotations

import ctypes as C
import unicodedata
from typing import Iterable, NamedTuple

from .api import HKL, MAPVK_VK_TO_VSC_EX, MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, user32


class Stroke(NamedTuple):
    vk: int
    scan: int                       # with 0xE000 for an extended key
    shift: bool = False             # Shift has to be down as well


NAMED: dict[str, Stroke] = {name: Stroke(vk, scan) for name, vk, scan in (
    ("Return", 0x0D, 0x1C), ("KP_Enter", 0x0D, 0xE01C), ("Escape", 0x1B, 0x01), ("Tab", 0x09, 0x0F), ("space", 0x20, 0x39),
    ("BackSpace", 0x08, 0x0E), ("Delete", 0x2E, 0xE053), ("Insert", 0x2D, 0xE052), ("Up", 0x26, 0xE048), ("Down", 0x28, 0xE050),
    ("Left", 0x25, 0xE04B), ("Right", 0x27, 0xE04D), ("Home", 0x24, 0xE047), ("End", 0x23, 0xE04F), ("Prior", 0x21, 0xE049),
    ("Next", 0x22, 0xE051), ("Caps_Lock", 0x14, 0x3A), ("Num_Lock", 0x90, 0xE045), ("Scroll_Lock", 0x91, 0x46),
    ("Print", 0x2C, 0xE037), ("Pause", 0x13, 0x45), ("Menu", 0x5D, 0xE05D),
    ("Control_L", 0xA2, 0x1D), ("Control_R", 0xA3, 0xE01D), ("Alt_L", 0xA4, 0x38), ("ISO_Level3_Shift", 0xA5, 0xE038),
    ("Shift_L", 0xA0, 0x2A), ("Shift_R", 0xA1, 0x36), ("Super_L", 0x5B, 0xE05B), ("Super_R", 0x5C, 0xE05C),
    ("XF86AudioPlay", 0xB3, 0xE022), ("XF86AudioPause", 0xB3, 0xE022), ("XF86AudioNext", 0xB0, 0xE019), ("XF86AudioPrev", 0xB1, 0xE010),
    ("XF86AudioStop", 0xB2, 0xE024), ("XF86AudioRaiseVolume", 0xAF, 0xE030), ("XF86AudioLowerVolume", 0xAE, 0xE02E),
    ("XF86AudioMute", 0xAD, 0xE020), ("XF86Back", 0xA6, 0xE06A), ("XF86Forward", 0xA7, 0xE069), ("XF86Refresh", 0xA8, 0xE067),
    ("XF86Search", 0xAA, 0xE065), ("XF86HomePage", 0xAC, 0xE032), ("XF86Mail", 0xB4, 0xE06C), ("XF86Calculator", 0xB7, 0xE021),
)}
NAMED |= {f"F{n}": Stroke(0x6F + n, scan) for n, scan in enumerate((*range(0x3B, 0x45), 0x57, 0x58, *range(0x64, 0x6F), 0x76), 1)}
NAMED |= {f"KP_{n}": Stroke(0x60 + n, scan) for n, scan in enumerate((0x52, 0x4F, 0x50, 0x51, 0x4B, 0x4C, 0x4D, 0x47, 0x48, 0x49))}

# The American keyboard: what shortcuts mean when no layout with Latin letters is there. Row by row, the scan codes run on.
US: dict[str, Stroke] = {}
for scan, plain, shifted in ((0x02, "1234567890-=", "!@#$%^&*()_+"), (0x10, "qwertyuiop[]", "QWERTYUIOP{}"),
                             (0x1E, "asdfghjkl;'`", 'ASDFGHJKL:"~'), (0x2B, "\\zxcvbnm,./", "|ZXCVBNM<>?")):
    for i, (a, b) in enumerate(zip(plain, shifted)):
        vk = {"-": 0xBD, "=": 0xBB, "[": 0xDB, "]": 0xDD, ";": 0xBA, "'": 0xDE, "`": 0xC0, "\\": 0xDC, ",": 0xBC, ".": 0xBE, "/": 0xBF}.get(a) or ord(a.upper())
        US[a], US[b] = Stroke(vk, scan + i), Stroke(vk, scan + i, True)
US[" "] = NAMED["space"]

MODIFIERS = {0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0x5C}            # shift, ctrl, alt, win; left and right each
MOD_BITS = {0x10: MOD_SHIFT, 0x11: MOD_CONTROL, 0x12: MOD_ALT, 0x5B: MOD_WIN, 0x5C: MOD_WIN}          # what a shortcut calls them, by sided()
SHIFTS, WIN_OR_ALT = {0xA0, 0xA1}, {0xA4, 0xA5, 0x5B, 0x5C}


def sided(vk: int) -> int:
    """Shift, Ctrl and Alt as raw input names them, whichever side they are on: 0x10, 0x11, 0x12."""
    return 0x10 + (vk - 0xA0 >> 1) if 0xA0 <= vk <= 0xA5 else vk


def mod_bits(vks: Iterable[int]) -> int:
    bits = 0
    for vk in vks:
        bits |= MOD_BITS.get(sided(vk), 0)
    return bits


def layouts() -> list[int]:
    """The keyboard layouts of the person."""
    n = user32.GetKeyboardLayoutList(0, None)
    found = (HKL * n)()
    return [h for h in found[:user32.GetKeyboardLayoutList(n, found)] if h]


def of_character(ch: str, layout: int) -> Stroke | None:
    """The key for a character on this layout; None when there is none, or only one with AltGr, which no shortcut means."""
    found = user32.VkKeyScanExW(ch, layout)
    vk, shifts = found & 0xFF, found >> 8 & 0xFF
    if found == -1 or shifts & ~1:
        return None
    return Stroke(vk, user32.MapVirtualKeyExW(vk, MAPVK_VK_TO_VSC_EX, layout), bool(shifts))


def stroke(key: str, layout: int) -> Stroke | None:
    """How to press a key of a combination. `key` is a character or one of the names in keys.py. `layout` is that of the window
    in front. Shortcuts are written with Latin letters, whatever the person is typing in: with a Thai layout, "/" is the key
    that gives "/" on the American one, and not the one below the 2, where the Thai layout has it."""
    if len(key) > 1:
        return NAMED.get(key)
    all_ = layouts()
    for latin in (h for h in (layout, *all_) if h and _is_latin(h)):
        if found := of_character(key, latin):
            return found
    if key in US:
        return US[key]
    return next((s for h in (layout, *all_) if h and (s := of_character(key, h))), None)       # a Thai letter: the key it is on


def _is_latin(layout: int) -> bool:
    found = of_character("a", layout)
    return found is not None and not found.shift


def typeable(text: str) -> str:
    """Line ends in one form, nothing that is no character. Half a surrogate pair cannot be typed."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return "".join(c for c in text if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Cs"))


def units(ch: str) -> tuple[int, ...]:
    """A character as Windows types it: one number of 16 bits, or two for an emoji."""
    raw = ch.encode("utf-16-le")
    return tuple(C.c_uint16.from_buffer_copy(raw, i).value for i in range(0, len(raw), 2))
