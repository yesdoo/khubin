"""khubin.ui with one more ear, for mac_ui.py: on "snapshot" {page, file} WebKit itself paints the page into a file. On GitHub's machines with
macOS 27 the screen shows nothing of any web page, Safari's neither, and this does."""
from __future__ import annotations

import os

from AppKit import NSBitmapImageFileTypePNG, NSBitmapImageRep
from WebKit import WKSnapshotConfiguration

from khubin.ui import __main__ as face
from khubin.ui.app import App


def on_snapshot(app: App, p: dict) -> None:
    page = {"bar": app.bar.page, "draw": app.glass.page, "settings": app.panel.page}[p["page"]]

    def painted(image, error) -> None:
        if image is not None:
            data = NSBitmapImageRep.imageRepWithData_(image.TIFFRepresentation()).representationUsingType_properties_(NSBitmapImageFileTypePNG, {})
            data.writeToFile_atomically_(p["file"], True)
        app.conn.event("snapshot", file=p["file"], error=str(error or ""))
    page.view.widget.takeSnapshotWithConfiguration_completionHandler_(WKSnapshotConfiguration.alloc().init(), painted)


App.on_snapshot = on_snapshot
if __name__ == "__main__":
    os._exit(face.main())
