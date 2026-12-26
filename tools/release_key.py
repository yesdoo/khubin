#!/usr/bin/env python3
"""Makes the key that signs releases. For the owner of the project, once, on their own computer:

    python -m pip install cryptography
    python tools/release_key.py ~/khubin-release-key

The file holds the secret half. The public half is written into khubin/update.py and install.sh: commit that. Every Khubin out there installs what the
secret half has signed, so:

    stolen   somebody else can send everybody a program that controls their computer
    lost     nobody gets an update any more, and everybody has to download Khubin again by hand

Keep the file in two places that are not on the internet. GitHub gets it as a secret of the environment "release", which has to ask you every time:

    gh secret set UPDATE_KEY --env release < ~/khubin-release-key

For a new key: run this again with another file. Programs then trust both. Sign with the old one until a release that knows the new one is out for some
months, then take the old one away from both files."""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parents[1]
PLACES = ((ROOT / "khubin/update.py", r"^KEYS: tuple\[str, \.\.\.\] = \((.*)\)$", 'KEYS: tuple[str, ...] = ({})', '"{}", '),
          (ROOT / "install.sh", r'^KEYS="([^"]*)"', 'KEYS="{}"', "{} "))


def public_keys(text: str) -> list[str]:
    """Those that stand in update.py or install.sh."""
    line = re.search(r"^KEYS.*$", text, re.M)
    return re.findall(r"\b[0-9a-f]{64}\b", line[0]) if line else []


def write_down(key: str) -> None:
    for path, pattern, line, one in PLACES:
        text = path.read_text("utf-8")
        keys = [*public_keys(text), key]
        new, n = re.subn(pattern, lambda m: line.format("".join(one.format(k) for k in keys).rstrip(" ")), text, flags=re.M)
        if n != 1:
            raise SystemExit(f"{path} has no line KEYS as expected")
        path.write_text(new, "utf-8", newline="\n")


def main(argv: list[str]) -> int:
    if len(argv) != 1 or argv[0].startswith("-"):
        print(__doc__)
        return 2
    file = Path(argv[0]).expanduser().absolute()
    if ROOT in file.resolve().parents:
        raise SystemExit("Not into the project: from there it would get into a commit one day.")
    key = Ed25519PrivateKey.generate()
    try:
        with open(os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            f.write(key.private_bytes_raw().hex() + "\n")
    except FileExistsError:
        raise SystemExit(f"{file} is there already. Another key needs another file.") from None
    write_down(key.public_key().public_bytes_raw().hex())
    print(f"The secret is in {file}. Keep a copy that is not on this computer.\nThe public half is in khubin/update.py and install.sh: commit both.\n"
          f"Then: gh secret set UPDATE_KEY --env release < {file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
