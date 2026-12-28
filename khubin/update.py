"""New versions: is there one, and getting it. The installer of the system then puts it in the place of this one (host.installer).

Every release on GitHub carries `latest.json` beside the downloads, written by tools/release.py:

    {"release": "<text>", "signatures": ["<hex>", ...]}
    <text> is JSON too: {"version": "1.1.0", "files": {"mac": {"name": "Khubin-mac.dmg", "size": 50000000, "sha256": "...", "needs": "15.0"}, "win-x64": ...,
                         "win-arm64": ..., "linux": ...}, "news": {"th": "...", "en": "..."}}

What we trust is the signature (Ed25519) of exactly that text, not the server: whoever can change the files there still cannot make us install one of
theirs, nor an older one of ours. GitHub is told nothing but the address of the file; its API is not used, because it answers only 60 questions an hour for
everybody behind the same address. Nothing here is quick: call it in a thread."""
from __future__ import annotations

import hashlib
import http.client
import json
import re
import shutil
import ssl
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from . import __version__, host

SITE = "https://github.com/yesdoo/khubin/releases"
# The public halves of the owner's keys, as 64 hex digits; tools/release_key.py writes them. One signature by one of them is enough: so a new key can
# come with one release, and the old one go with a later one. As long as there is none, nobody is told about new versions.
KEYS: tuple[str, ...] = ("0c0c396e0b4e3cee0da0950e407166018dc4cbff378a2cb866a5b11b6e1f79af",)
LARGEST = 400_000_000           # bytes. Now they have 5 to 60 MB
TIMEOUT = 30                    # seconds without an answer


class CannotUpdate(Exception):
    """code: network | damaged | stranger | room | system | place | rights | failed. Its words are in core/texts.py as update_<code>; the text is for the log."""

    def __init__(self, code: str, text: str = ""):
        super().__init__(f"{code}: {text}" if text else code)
        self.code = code


@dataclass(frozen=True)
class Release:
    version: str
    name: str
    size: int
    sha256: str
    needs: str
    news: dict[str, str]


def number(version: str) -> tuple[int, ...]:
    """1.12.0 -> (1, 12), to compare. ValueError for anything that is no version."""
    if not re.fullmatch(r"[0-9]{1,6}(\.[0-9]{1,6}){0,3}", version):
        raise ValueError(f"no version: {version!r:.40}")
    parts = [int(n) for n in version.split(".")]
    while len(parts) > 1 and not parts[-1]:
        parts.pop()
    return tuple(parts)


def newer(version: str) -> bool:
    return number(version) > number(__version__)


def possible() -> bool:
    """False: it runs from its source folder, or nobody could prove that a release is ours."""
    return bool(KEYS and host.installer.kind())


def look() -> Release | None:
    """The newest release, when it is newer than this Khubin."""
    try:
        with _open(f"{SITE}/latest/download/latest.json") as answer:
            raw = answer.read(200_001)
    except (OSError, http.client.HTTPException) as e:
        raise CannotUpdate("network", repr(e)) from e
    return read(raw)


def read(raw: bytes) -> Release | None:
    try:
        outer = json.loads(raw)
        text = outer["release"].encode()
        signatures = [bytes.fromhex(s) for s in outer["signatures"]]
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise CannotUpdate("stranger", f"latest.json: {e!r}") from e
    if not signed(text, signatures):
        raise CannotUpdate("stranger", "latest.json does not carry our signature")
    d = json.loads(text)                        # from here on it is our own; nothing in it has to be doubted but our own mistakes
    if not newer(d["version"]):
        return None
    f = d["files"].get(host.installer.kind())
    if not f:
        return None                             # this release has nothing for this system
    if not re.fullmatch(r"[\w-][\w.-]*", f["name"]) or not 0 < f["size"] <= LARGEST:
        raise CannotUpdate("stranger", f"a strange file: {f['name']}")
    return Release(d["version"], f["name"], f["size"], f["sha256"], f.get("needs", ""), d.get("news") or {})


def signed(text: bytes, signatures: list[bytes]) -> bool:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    for key in KEYS:
        for signature in signatures:
            try:
                Ed25519PublicKey.from_public_bytes(bytes.fromhex(key)).verify(signature, text)
                return True
            except InvalidSignature:
                pass
    return False


def folder() -> Path:
    return host.cache_dir() / "update"


def clean() -> None:
    """What an earlier update has left. On Windows its installer may still be running, and then stays until the next time."""
    shutil.rmtree(folder(), ignore_errors=True)


def fetch(r: Release, progress: Callable[[float], None] = lambda share: None) -> Path:
    """The file of this release, complete and checked: nothing else ever has its final name."""
    system = host.installer.system()
    if r.needs and system and number(system) < number(r.needs):
        raise CannotUpdate("system", f"{r.version} needs {r.needs}, this is {system}")
    clean()
    path = folder() / r.name
    part, have, seen = path.with_name(path.name + ".part"), 0, hashlib.sha256()
    try:
        folder().mkdir(parents=True, mode=host.PRIVATE, exist_ok=True)
        if shutil.disk_usage(folder()).free < 4 * r.size:                       # it is packed
            raise CannotUpdate("room", str(folder()))
        with part.open("wb") as out:
            for piece in _pieces(f"{SITE}/download/v{r.version}/{r.name}"):
                have += len(piece)
                if have > r.size:
                    break
                seen.update(piece)
                out.write(piece)
                progress(have / r.size)
        if have < r.size:                                                       # the line broke; Python does not call that an error
            raise CannotUpdate("network", f"{have} of {r.size} bytes")
        if have > r.size or seen.hexdigest() != r.sha256:
            raise CannotUpdate("damaged", f"{r.name} is not the file that was released")
        part.replace(path)
    except OSError as e:
        raise CannotUpdate("room", repr(e)) from e
    finally:
        part.unlink(missing_ok=True)
    return path


def _pieces(address: str) -> Any:
    try:
        with _open(address) as answer:
            while piece := answer.read(1 << 18):
                yield piece
    except (OSError, http.client.HTTPException) as e:
        raise CannotUpdate("network", repr(e)) from e


def _open(address: str) -> Any:
    try:
        import truststore                       # certificates as the system judges them: a new Windows fetches most of them only when it is asked
        context: ssl.SSLContext = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except ImportError:
        context = ssl.create_default_context()
    return urllib.request.urlopen(urllib.request.Request(address, headers={"User-Agent": "Khubin"}), timeout=TIMEOUT, context=context)
