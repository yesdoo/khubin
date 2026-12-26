#!/usr/bin/env python3
"""Makes Khubin-linux.tar.gz and install.sh, the two files of a release for Ubuntu.

    python3 packaging/linux/build.py [--out dist]

The same source gives the same bytes. Only what git knows goes in, so nothing that happens to lie around."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import shutil
import subprocess
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WHAT = ("khubin", "tools/fetch_ears_model.py", "tools/fetch_eyes_model.py", "packaging/linux/requirements.txt", "install.sh", "LICENSE", "NOTICE", "THIRD_PARTY.md", "PRIVACY.md")
# Ubuntu has Python, but its pip only in a package for which one needs an administrator. MIT License; the text is in the wheel.
PIP = "https://files.pythonhosted.org/packages/81/58/267b69da183283de67d6f1567dca30b7725f556a5a96451a096e426097e4/pip-26.3.1-py3-none-any.whl"
PIP_SHA256 = "5a08f47025d7d2502ca1434017098ba9ad26ab253cbfde8065aa4accc0d22afb"


def main() -> int:
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    a.add_argument("--out", type=Path, default=ROOT / "dist")
    out = a.parse_args().out
    out.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(PIP, timeout=60) as answer:
        pip = answer.read()
    if hashlib.sha256(pip).hexdigest() != PIP_SHA256:
        raise SystemExit(f"{PIP} is not the file we know")
    names = subprocess.run(["git", "-C", ROOT, "ls-files", "-z", "--", *WHAT], capture_output=True, text=True, check=True).stdout.split("\0")
    files = {n: (ROOT / n).read_bytes() for n in names if n} | {PIP.rpartition("/")[2]: pip}
    if missing := [w for w in WHAT if not any(n == w or n.startswith(w + "/") for n in files)]:
        raise SystemExit(f"git does not know {missing}")
    packed = io.BytesIO()
    with gzip.GzipFile(fileobj=packed, mode="wb", mtime=0) as z, tarfile.open(fileobj=z, mode="w") as tar:
        for name, data in sorted(files.items()):
            info = tarfile.TarInfo(f"khubin/{name}")
            info.size, info.mode = len(data), 0o755 if name == "install.sh" else 0o644
            tar.addfile(info, io.BytesIO(data))
    (out / "Khubin-linux.tar.gz").write_bytes(packed.getvalue())
    shutil.copyfile(ROOT / "install.sh", out / "install.sh")
    print(f"{out / 'Khubin-linux.tar.gz'}: {packed.tell() / 1e6:.1f} MB, {len(files)} files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
