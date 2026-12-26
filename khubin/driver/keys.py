"""Key names the way people and models write them, turned into what X calls them; and how fast text is typed.

    parse("ctrl+shift+t")  -> [Combo(("Control_L", "Shift_L"), "t")]
    parse("cmd+c")         -> [Combo(("Control_L",), "c")]          Mac habit; alone, cmd is the Super key
    parse("cmd+c", "super") -> [Combo(("Super_L",), "c")]           on a Mac, where the Super key is the Command key
    parse("ctrl+k ctrl+s") -> two combinations, one after the other

Each system turns these names into its own numbers. Any of NAMES may come, and any single character.
"""
from __future__ import annotations

import re
import unicodedata
from typing import NamedTuple


class BadKey(ValueError):
    """Not a key we know; the message names it."""


class Combo(NamedTuple):
    mods: tuple[str, ...]       # X names of the keys to hold
    key: str                    # one character, or the X name of a key


class Pace(NamedTuple):
    batch: int                  # characters sent at once; 48 stay well inside Xlib's 16 KB buffer: one write
    pause: float                # seconds from one batch to the next
    ahead: int                  # characters the program may be behind with showing


# The core has to know how long a text may take, so they are the same on every system.
PACES = {"slow": Pace(1, 0.020, 24), "normal": Pace(6, 0.012, 48), "fast": Pace(48, 0.0, 144)}
PATIENCE = 0.25                 # how long to wait until it shows them (a password prompt never does)


_MODIFIERS = {
    "ctrl": "Control_L", "control": "Control_L", "ctl": "Control_L", "ctrlleft": "Control_L", "leftctrl": "Control_L",
    "ctrlright": "Control_R", "rightctrl": "Control_R", "strg": "Control_L",
    "alt": "Alt_L", "option": "Alt_L", "opt": "Alt_L", "altleft": "Alt_L", "leftalt": "Alt_L",
    "altgr": "ISO_Level3_Shift", "altright": "ISO_Level3_Shift", "rightalt": "ISO_Level3_Shift",
    "shift": "Shift_L", "shiftleft": "Shift_L", "leftshift": "Shift_L", "shiftright": "Shift_R", "rightshift": "Shift_R",
    "super": "Super_L", "win": "Super_L", "windows": "Super_L", "meta": "Super_L", "superleft": "Super_L",
    "superl": "Super_L", "winkey": "Super_L", "cmd": "cmd", "command": "cmd",
}

_KEYS = {
    "enter": "Return", "return": "Return", "newline": "Return", "numpadenter": "KP_Enter", "kpenter": "KP_Enter",
    "esc": "Escape", "escape": "Escape", "tab": "Tab", "space": "space", "spacebar": "space",
    "backspace": "BackSpace", "bksp": "BackSpace", "delete": "Delete", "del": "Delete", "forwarddelete": "Delete",
    "insert": "Insert", "ins": "Insert",
    "up": "Up", "down": "Down", "left": "Left", "right": "Right",
    "arrowup": "Up", "arrowdown": "Down", "arrowleft": "Left", "arrowright": "Right",
    "uparrow": "Up", "downarrow": "Down", "leftarrow": "Left", "rightarrow": "Right",
    "home": "Home", "end": "End", "pageup": "Prior", "pgup": "Prior", "prior": "Prior",
    "pagedown": "Next", "pgdn": "Next", "pgdown": "Next",
    "capslock": "Caps_Lock", "caps": "Caps_Lock", "numlock": "Num_Lock", "scrolllock": "Scroll_Lock",
    "printscreen": "Print", "print": "Print", "prtsc": "Print", "prtscn": "Print", "printscr": "Print",
    "sysrq": "Print", "pause": "Pause", "break": "Pause",
    "menu": "Menu", "apps": "Menu", "contextmenu": "Menu", "context": "Menu",
    # characters that have a name, or that would be read as punctuation of the combination
    "plus": "+", "minus": "-", "hyphen": "-", "dash": "-", "equal": "=", "equals": "=", "comma": ",", "period": ".",
    "dot": ".", "fullstop": ".", "slash": "/", "forwardslash": "/", "backslash": "\\", "semicolon": ";", "colon": ":",
    "quote": "'", "apostrophe": "'", "singlequote": "'", "doublequote": '"', "backtick": "`", "backquote": "`",
    "grave": "`", "tilde": "~", "underscore": "_", "asterisk": "*", "star": "*", "question": "?", "questionmark": "?",
    "exclamation": "!", "at": "@", "hash": "#", "pound": "#", "dollar": "$", "percent": "%", "caret": "^",
    "ampersand": "&", "pipe": "|", "bar": "|", "bracketleft": "[", "leftbracket": "[", "bracketright": "]",
    "rightbracket": "]", "braceleft": "{", "braceright": "}", "parenleft": "(", "parenright": ")", "less": "<",
    "greater": ">",
    # media and browser keys
    "playpause": "XF86AudioPlay", "mediaplaypause": "XF86AudioPlay", "mediaplay": "XF86AudioPlay",
    "play": "XF86AudioPlay", "audioplay": "XF86AudioPlay", "mediapause": "XF86AudioPause",
    "nexttrack": "XF86AudioNext", "mediatracknext": "XF86AudioNext", "medianext": "XF86AudioNext",
    "audionext": "XF86AudioNext", "medianexttrack": "XF86AudioNext",
    "previoustrack": "XF86AudioPrev", "prevtrack": "XF86AudioPrev", "mediatrackprevious": "XF86AudioPrev",
    "mediaprevious": "XF86AudioPrev", "mediaprev": "XF86AudioPrev", "audioprev": "XF86AudioPrev",
    "mediaprevioustrack": "XF86AudioPrev",
    "mediastop": "XF86AudioStop", "audiostop": "XF86AudioStop",
    "volumeup": "XF86AudioRaiseVolume", "volup": "XF86AudioRaiseVolume", "audiovolumeup": "XF86AudioRaiseVolume",
    "volumedown": "XF86AudioLowerVolume", "voldown": "XF86AudioLowerVolume",
    "audiovolumedown": "XF86AudioLowerVolume",
    "mute": "XF86AudioMute", "volumemute": "XF86AudioMute", "audiovolumemute": "XF86AudioMute",
    "audiomute": "XF86AudioMute", "micmute": "XF86AudioMicMute",
    "brightnessup": "XF86MonBrightnessUp", "brightnessdown": "XF86MonBrightnessDown",
    "browserback": "XF86Back", "browserforward": "XF86Forward", "browserrefresh": "XF86Refresh",
    "browsersearch": "XF86Search", "browserhome": "XF86HomePage", "launchmail": "XF86Mail",
    "calculator": "XF86Calculator",
}
_KEYS |= {f"f{n}": f"F{n}" for n in range(1, 25)}
_KEYS |= {f"{pad}{n}": f"KP_{n}" for n in range(10) for pad in ("kp", "numpad")}
NAMES = frozenset(n for n in (*_MODIFIERS.values(), *_KEYS.values()) if len(n) > 1) - {"cmd"}


def _plain(name: str) -> str:
    return re.sub(r"[\s_-]", "", name) if len(name) > 1 else name


def _parts(token: str) -> list[str]:
    """Split at the plus signs, except where the plus sign is itself the key: "ctrl++", "+"."""
    if token.endswith("+"):
        head = token[:-1].removesuffix("+")
        return [*(p for p in head.split("+") if p), "+"]
    if "+" not in token and re.match(r"[a-z]+-.", token):
        head, _, tail = token.partition("-")                    # ctrl-c, as in many manuals
        if head in _MODIFIERS:
            return [head, *_parts(tail)]
    return token.split("+")


def _join(parts: list[str]) -> list[str]:
    """Put names that are written as two words together again: "page up", "caps lock"."""
    out: list[str] = []
    for p in map(_plain, parts):
        if out and len(out[-1]) > 1 and out[-1] not in _MODIFIERS and out[-1] + p in _KEYS:
            out[-1] += p
        else:
            out.append(p)
    return out


def parse(text: str, command: str = "ctrl") -> list[Combo]:
    """The combinations in `text`, in order. command: which key copies and pastes on this system, "ctrl" or "super"."""
    if len(text) == 1 and not text.isspace():
        return [Combo((), text)]
    parts: list[str] = []
    for token in re.sub(r"\s*\+\s*(?=\S)", "+", text.strip().lower()).split():
        if len(token) > 1 and token.endswith(",") and not token.endswith("+,"):
            token = token[:-1]
        parts += _parts(token)
    if not parts or not all(parts):
        raise BadKey(f"cannot read the key combination: {text!r}")
    combos: list[Combo] = []
    held: list[str] = []
    for part in _join(parts):
        if part in _MODIFIERS:
            held.append(_MODIFIERS[part])
            continue
        if len(part) > 1 and part not in _KEYS:
            raise BadKey(f"unknown key: {part}")
        combos.append(Combo(_hold(held, command), part if len(part) == 1 else _KEYS[part]))
        held = []                           # "g i" and "ctrl+k ctrl+s" are read as one after the other
    if held:                                # only modifiers: the last one is the key that is tapped
        combos.append(Combo(_hold(held[:-1], command), "Super_L" if held[-1] == "cmd" else held[-1]))
    return combos


def _hold(mods: list[str], command: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(_MODIFIERS[command] if m == "cmd" else m for m in mods))


def typeable(text: str) -> str:
    """The text without what no key can give: line ends in one form, no control characters."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return "".join(c for c in text if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Cs"))
