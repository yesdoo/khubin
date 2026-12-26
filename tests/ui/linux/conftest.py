"""The folder of GNOME needs GTK, WebKitGTK and Xlib, which other systems do not have."""
import sys

collect_ignore_glob = [] if sys.platform == "linux" else ["test_*.py"]
