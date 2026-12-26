"""Fetch WebView2Loader.dll from Microsoft's package on nuget.org, for the build and for the tests on GitHub.

    python tools/fetch_loader.py tandem_win [x64|arm64]

Its licence (BSD) allows shipping it as long as the text goes along, so both files are written. The checksum is that of the package
as it was read on 26 December 2026; another version needs another one."""
from __future__ import annotations

import hashlib
import io
import sys
import sysconfig
import urllib.request
import zipfile
from pathlib import Path

VERSION, SHA256 = "1.0.4402.50", "ce932a5fc2e49a050839434eec3d31f8ff0b7cb8e2ffcc79cb541b256f4b1f2b"     # goes with runtime 159
URL = f"https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/{VERSION}/microsoft.web.webview2.{VERSION}.nupkg"


def main(folder: Path, arch: str) -> None:
    data = urllib.request.urlopen(URL, timeout=120).read()
    if (found := hashlib.sha256(data).hexdigest()) != SHA256:
        raise SystemExit(f"this is not the package we know: {found}")
    package = zipfile.ZipFile(io.BytesIO(data))
    (folder / "WebView2Loader.dll").write_bytes(package.read(f"runtimes/win-{arch}/native/WebView2Loader.dll"))
    (folder / "WebView2Loader.LICENSE.txt").write_bytes(package.read("LICENSE.txt"))
    print(f"WebView2Loader.dll {VERSION} for {arch}")


if __name__ == "__main__":
    # It is the Python that loads the file, and on an Arm computer that may well be one for x64.
    main(Path(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else "arm64" if sysconfig.get_platform() == "win-arm64" else "x64")
