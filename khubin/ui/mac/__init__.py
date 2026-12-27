"""Our windows on macOS 15 and newer: AppKit and WebKit through PyObjC, and one private call of the window server."""
from types import SimpleNamespace

from ...host import mac_lazy  # noqa: F401  (before the first framework)
from .bar import BarHost
from .glass import GlassHost
from .keys import Keys
from .kit import Kit
from .panel import PanelHost
from .view import View

system = SimpleNamespace(Kit=Kit, View=View, BarHost=BarHost, GlassHost=GlassHost, PanelHost=PanelHost, Keys=Keys)
