"""Our windows on macOS 15 and newer: AppKit and WebKit through PyObjC, and one private call of the window server."""
from types import SimpleNamespace

from .bar import BarHost
from .glass import GlassHost
from .keys import Keys
from .kit import Kit
from .panel import PanelHost
from .view import View

system = SimpleNamespace(Kit=Kit, View=View, BarHost=BarHost, GlassHost=GlassHost, PanelHost=PanelHost, Keys=Keys)
