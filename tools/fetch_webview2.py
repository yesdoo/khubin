"""Fetch WebView2Loader.dll from Microsoft's package on nuget.org, for a Khubin that runs from its source folder and for the tests on Windows.
And the header, with which tests/ui/win/test_webview2.py compares our tables of functions, into build/.

    python tools/fetch_webview2.py [x64|arm64]

Its licence (BSD) allows passing it on as long as the text goes along, so both files are written. The checksum is that of the package; another
version needs another one."""
from __future__ import annotations

import hashlib
import io
import sys
import sysconfig
import urllib.request
import zipfile
from pathlib import Path

VERSION, SHA256 = "1.0.4402.50", "ce932a5fc2e49a050839434eec3d31f8ff0b7cb8e2ffcc79cb541b256f4b1f2b"
URL = f"https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/{VERSION}/microsoft.web.webview2.{VERSION}.nupkg"
PROJECT = Path(__file__).resolve().parents[1]
PLACE = PROJECT / "khubin/ui/win"


def main(arch: str) -> None:
    data = urllib.request.urlopen(URL, timeout=120).read()
    if (found := hashlib.sha256(data).hexdigest()) != SHA256:
        raise SystemExit(f"this is not the package we know: {found}")
    package = zipfile.ZipFile(io.BytesIO(data))
    (PLACE / "WebView2Loader.dll").write_bytes(package.read(f"runtimes/win-{arch}/native/WebView2Loader.dll"))
    (PLACE / "WebView2Loader.LICENSE.txt").write_bytes(package.read("LICENSE.txt"))
    (PROJECT / "build").mkdir(exist_ok=True)
    (PROJECT / "build/WebView2.h").write_bytes(package.read("build/native/include/WebView2.h"))
    print(f"WebView2Loader.dll {VERSION} for {arch}")


if __name__ == "__main__":
    # It is the Python that loads the file, and on an Arm computer that may well be one for x64.
    main(sys.argv[1] if len(sys.argv) > 1 else "arm64" if sysconfig.get_platform() == "win-arm64" else "x64")
