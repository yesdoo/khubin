"""A Chrome for the tests of our pages: the one that is installed here, or else that of Playwright (`playwright install chromium`)."""
import os
import shutil


def ways() -> list[dict]:
    """What to tell Playwright's launch(), one after the other. Without a screen: nothing may ever open on the desktop of whoever runs the tests."""
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
    found = shutil.which("google-chrome")
    return [{**way, "env": env} for way in ([{"executable_path": found}] if found else [{"channel": "chrome"}, {}])]
