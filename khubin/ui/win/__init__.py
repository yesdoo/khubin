"""Our windows on Windows 10 22H2 and 11: Win32 and WebView2, both through ctypes, so that nothing has to be compiled or installed.

    kit      the message loop, the screen, the clipboard; tray: the icon beside the clock; front: who has the keyboard
    view     one of our pages; webview2: the browser that all of them share; com: how one speaks with it
    bar, glass, panel     the three windows, built on window; pixels: what the screen really shows
    keys     the keyboard while a shortcut is chosen
    win32    the functions of Windows

Beside them stands Microsoft's WebView2Loader.dll, which is not in the repository: tools/fetch_webview2.py gets it.
"""
from types import SimpleNamespace

from .bar import BarHost
from .glass import GlassHost
from .keys import Keys
from .kit import Kit
from .panel import PanelHost
from .view import View

system = SimpleNamespace(Kit=Kit, View=View, BarHost=BarHost, GlassHost=GlassHost, PanelHost=PanelHost, Keys=Keys)
