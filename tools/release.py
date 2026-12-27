#!/usr/bin/env python3
"""The small files of a release, beside the downloads: latest.json, which every Khubin asks for once a day, with its signature, and SHA256SUMS.

    UPDATE_KEY=... python tools/release.py dist --tag v1.1.0          (release.yml does this)

All the downloads have to be in the folder. What the new version brings stands in packaging/news.json, in both languages."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from khubin import __version__, update  # noqa: E402  (found only after the line above)
from tools.release_key import public_keys  # noqa: E402

# Which computer gets which file (host.installer.kind), and the oldest system that it runs on: what the installers themselves ask for.
FILES = {"mac": ("Khubin-mac.dmg", "15.0"), "win-x64": ("Khubin-Setup.exe", "10.0.19045"), "win-arm64": ("Khubin-Setup-arm64.exe", "10.0.19045"), "linux": ("Khubin-linux.tar.gz", "")}
OTHERS = ("install.sh",)
NEWS = ROOT / "packaging/news.json"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def news(path: Path = NEWS) -> dict[str, str]:
    d = json.loads(path.read_text("utf-8"))
    if d["version"] != __version__:
        raise SystemExit(f"{path.name} tells about {d['version']}, but this is {__version__}")
    if not all(0 < len(d[k]) <= 200 for k in ("th", "en")):
        raise SystemExit(f"{path.name}: one or two sentences in each language, please")
    return {k: d[k] for k in ("th", "en")}


def describe(dist: Path) -> bytes:
    files = {kind: {"name": name, "size": (dist / name).stat().st_size, "sha256": sha256(dist / name), "needs": needs} for kind, (name, needs) in FILES.items()}
    return json.dumps({"version": __version__, "files": files, "news": news()}, ensure_ascii=False).encode()


def main() -> int:
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    a.add_argument("dist", type=Path)
    a.add_argument("--tag", required=True)
    o = a.parse_args()
    if o.tag != f"v{__version__}":
        raise SystemExit(f"the tag is {o.tag}, but khubin/__init__.py says {__version__}")
    update.number(__version__)                  # it has to be one that programs can compare
    if public_keys((ROOT / "install.sh").read_text("utf-8")) != list(update.KEYS):
        raise SystemExit("install.sh and khubin/update.py have different KEYS")
    if not (secret := os.environ.get("UPDATE_KEY", "").strip()):
        raise SystemExit("There is no UPDATE_KEY. The owner makes one with tools/release_key.py, see there.")
    key = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(secret))
    if key.public_key().public_bytes_raw().hex() not in update.KEYS:
        raise SystemExit("UPDATE_KEY does not belong to the KEYS in khubin/update.py: nobody could install this release")
    text = describe(o.dist)
    (o.dist / "latest.json").write_text(json.dumps({"release": text.decode(), "signatures": [key.sign(text).hex()]}, ensure_ascii=False), "utf-8")
    names = [*(name for name, _ in FILES.values()), *OTHERS, "latest.json"]
    (o.dist / "SHA256SUMS").write_text("".join(f"{sha256(o.dist / n)}  {n}\n" for n in names), "ascii", newline="\n")
    print(json.dumps(json.loads(text), indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
