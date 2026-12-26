"""What is known about single programs of the Mac, by their ids. Everything here is a help and nothing depends on it: a
program that is not listed is treated like any other.

The ids of Apple's programs and of the browsers and terminals marked (*) were seen in the source code of AltTab, Peekaboo,
cua-driver, AeroSpace or the program itself in December 2026. The others are from memory: check them on a Mac with
`mdls -name kMDItemCFBundleIdentifier /Applications/Name.app` before anything is built on them.
"""
from __future__ import annotations

import os
import re
from functools import lru_cache

DOCK, WINDOW_MANAGER, FINDER = "com.apple.dock", "com.apple.WindowManager", "com.apple.finder"      # (*)
# These draw the desktop around the windows, and small pictures of windows. Others from the same folder have real windows: the
# Finder, and those that ask "This was downloaded from the Internet. Open it?"
NO_PROGRAMS = {DOCK, WINDOW_MANAGER, "com.apple.controlcenter", "com.apple.notificationcenterui", "com.apple.systemuiserver"}      # (*)
# macOS itself asks here for permissions and passwords. These questions are for the person and never for the AI: single programs and
# folders ("would like to access"), administrator's password and keychain, control of the Mac, Touch ID, Gatekeeper, whereabouts. The list is
# the one of cua-driver 0.86. What a person allows in System Settings > Privacy & Security is not in it, and is none of the AI's business either.
ONLY_FOR_THE_PERSON = {"com.apple.UserNotificationCenter", "com.apple.SecurityAgent", "com.apple.accessibility.universalAccessAuthWarn",
                       "com.apple.LocalAuthentication.UIAgent", "com.apple.coreservices.uiagent", "com.apple.CoreLocationAgent"}      # (*)

CHROMIUM = re.compile(r"com\.google\.Chrome|org\.chromium\.Chromium|com\.microsoft\.edgemac|com\.brave\.Browser|com\.vivaldi\.Vivaldi|"
                      r"com\.operasoftware\.Opera|company\.thebrowser\.", re.I)                     # (*) the first four
GECKO = re.compile(r"org\.mozilla\.|app\.zen-browser\.|net\.waterfox\.|io\.gitlab\.librewolf", re.I)      # (*) org.mozilla.firefox
WEBKIT = {"com.apple.Safari", "com.apple.SafariTechnologyPreview"}                                  # (*)
TERMINALS = {"com.apple.Terminal", "com.googlecode.iterm2", "com.mitchellh.ghostty", "net.kovidgoyal.kitty", "org.alacritty",
             "com.github.wez.wezterm", "dev.warp.Warp-Stable", "co.zeit.hyper", "org.tabby"}        # (*) the first three
# Programs that are Chrome inside: Slack, Visual Studio Code, Claude, Discord; and Spotify.
CHROME_INSIDE = ("Electron Framework.framework", "Chromium Embedded Framework.framework")


def sort_of(id_: str, folder: str) -> str:
    """How a program has to be read: "chromium", "gecko", "webkit", "terminal", or "" for the ordinary way."""
    if id_ in TERMINALS:
        return "terminal"
    if id_ in WEBKIT:
        return "webkit"
    if CHROMIUM.match(id_) or _chrome_inside(folder):
        return "chromium"
    return "gecko" if GECKO.match(id_) else ""


@lru_cache(256)
def _chrome_inside(folder: str) -> bool:
    return folder.endswith(".app") and any(os.path.isdir(f"{folder}/Contents/Frameworks/{name}") for name in CHROME_INSIDE)


# ------------------------------------------------------------------ sorts of programs, for apps_names.py

# The words are the ones of the freedesktop menu, which apps_names.KINDS works with.
CATEGORIES = {
    "WebBrowser": "com.apple.Safari, com.google.Chrome, org.mozilla.firefox, com.microsoft.edgemac, com.brave.Browser, com.vivaldi.Vivaldi, "
                  "com.operasoftware.Opera, company.thebrowser.Browser, company.thebrowser.dia, org.chromium.Chromium",
    "FileManager": "com.apple.finder",
    "TerminalEmulator": ", ".join(sorted(TERMINALS)),
    "TextEditor": "com.apple.TextEdit, com.coteditor.CotEditor, com.barebones.bbedit",
    "Calculator": "com.apple.calculator",
    # Apple's three have new ids in the App Store (read in December 2026); older copies keep the ones with iWork in them.
    "Spreadsheet": "com.microsoft.Excel, com.apple.Numbers, com.apple.iWork.Numbers, org.libreoffice.script",
    "WordProcessor": "com.microsoft.Word, com.apple.Pages, com.apple.iWork.Pages, org.libreoffice.script",
    "Presentation": "com.microsoft.Powerpoint, com.apple.Keynote, com.apple.iWork.Keynote, org.libreoffice.script",
    "Calendar": "com.apple.iCal", "Clock": "com.apple.clock",
    "Email": "com.apple.mail, com.microsoft.Outlook, org.mozilla.thunderbird",
    "Audio": "com.apple.Music, com.spotify.client, org.videolan.vlc", "Video": "com.apple.QuickTimePlayerX, org.videolan.vlc, com.apple.TV",
    "Player": "com.apple.Music, com.spotify.client, com.apple.QuickTimePlayerX, org.videolan.vlc, com.apple.TV",
    "Scanning": "com.apple.Image_Capture"}
# For the entries of apps_names.KINDS that go by ids: the first name of the entry -> its programs on the Mac.
IDS = {"settings": "com.apple.systempreferences", "system monitor": "com.apple.ActivityMonitor", "camera": "com.apple.PhotoBooth",
       "image viewer": "com.apple.Preview", "photo editor": "com.apple.Photos, com.apple.pixelmator, com.pixelmatorteam.pixelmator.x",
       "pdf viewer": "com.apple.Preview", "app store": "com.apple.AppStore", "libreoffice": "org.libreoffice.script",
       "disk utility": "com.apple.DiskUtility"}

# How one more window is opened in a program that runs already. Everything else is left to the AI: Command-N writes a new
# message in Mail and makes a new event in Calendar.
NEW_WINDOW_KEYS = {"com.apple.finder": "cmd+n", "com.apple.Safari": "cmd+n", "com.apple.Terminal": "cmd+n", "com.googlecode.iterm2": "cmd+n",
                   "com.mitchellh.ghostty": "cmd+n", "com.apple.TextEdit": "cmd+n", "com.microsoft.VSCode": "cmd+shift+n"}


def categories(id_: str) -> frozenset[str]:
    return _by_id().get(id_, frozenset())


@lru_cache(1)
def _by_id() -> dict[str, frozenset[str]]:
    found: dict[str, set[str]] = {}
    for category, ids in CATEGORIES.items():
        for id_ in ids.split(","):
            found.setdefault(id_.strip(), set()).add(category)
    return {id_: frozenset(all_) for id_, all_ in found.items()}


def with_ids(kinds: tuple) -> tuple:
    """apps_names.KINDS with the Mac's programs in it."""
    out = []
    for kind in kinds:
        more = IDS.get(kind.names.split(",")[0].strip())
        out.append(kind._replace(ids=", ".join(filter(None, (kind.ids, more)))) if more else kind)
    return tuple(out)
