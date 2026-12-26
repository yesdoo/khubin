"""Who may use the page: the first look at every request, pairing codes, device keys, limits and signed approvals.

Nothing here touches a file or a socket, so every rule can be tested on its own. The order in which the server applies
them: gate, pairing code or device key, then for each approval a signature over exactly what was shown.
"""
from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import json
import re
import secrets
import time
from collections import deque
from dataclasses import dataclass
from email.errors import HeaderParseError
from email.header import decode_header, make_header
from typing import AsyncIterator, Mapping

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

# Why a connection is closed. The page shows a different sentence for each (web/link.js).
BAD, REFUSED, REMOVED, IDLE, TAKEN, CLOSED, TOO_MANY, TROUBLE = 4400, 4401, 4403, 4408, 4409, 4410, 4429, 4500

SIGNS = "ABCDEFGHJKMNPQRSTVWXYZ23456789"            # 30 signs that nobody mixes up: no I, L, O, U, 0 or 1
CODE_LENGTH = 8


@dataclass(frozen=True)
class Limits:
    code_s: float = 120             # a pairing code is good for this long
    code_tries: int = 5             # wrong tries that kill it
    failures: int = 10              # refused sign-ins from one address ...
    failures_s: float = 900         # ... within this time block it
    devices: int = 5
    device_s: float = 30 * 86400    # a device that was away for longer has to be paired again
    sign_in_s: float = 3            # time to sign in after connecting
    card_s: float = 60              # an approval that takes longer does not count
    idle_s: float = 600             # without a sign of the person for this long, the page locks
    ping_s: float = 15              # two of these without an answer: the phone is gone
    sound_s: float = 8              # listening, but no sound arrives for this long: stop listening
    message: int = 64 * 1024        # bytes
    commands: int = 60
    commands_s: float = 10
    strangers: int = 8              # connections from one address that have not signed in yet ...
    strangers_all: int = 64         # ... and from all of them


def headers(origin: str) -> dict[str, str]:
    """Sent with every answer. No HSTS: it would also force https on every other port of this computer's name."""
    socket = "ws" + origin.removeprefix("http")
    return {
        "Content-Security-Policy": "; ".join((
            "default-src 'none'", "script-src 'self'", "style-src 'self'", "font-src 'self'", "img-src 'self' blob:",
            f"connect-src 'self' {socket}", "manifest-src 'self'", "frame-ancestors 'none'", "base-uri 'none'",
            "form-action 'none'", "require-trusted-types-for 'script'", "trusted-types tandem")),
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "no-referrer",
        "Cross-Origin-Opener-Policy": "same-origin",
        "Cross-Origin-Resource-Policy": "same-origin",
        "Permissions-Policy": "microphone=(self), screen-wake-lock=(self), camera=(), geolocation=(), display-capture=()",
        "Cache-Control": "no-store",
    }


class Gate:
    """The first look at every request, before anything in it is used."""

    def __init__(self, origin: str, owner: str | None):
        self.origin = origin
        self.host = origin.split("://", 1)[1]
        self.owner = owner or None
        self.local = origin.startswith("http://") and self.host.rsplit(":", 1)[0] in ("localhost", "127.0.0.1")

    def refuse(self, sent: Mapping[str, str], path: str) -> int | None:
        """The status to refuse with, or None."""
        if sent.get("Host", "").lower() != self.host:
            return 421                              # another name for this computer: ends DNS rebinding
        if "Tailscale-Funnel-Request" in sent:
            return 403                              # came from the open internet
        if self.owner:
            if _login(sent.get("Tailscale-User-Login", "")) != self.owner:
                return 403
        elif not self.local:
            return 403                              # we do not know whose computer this is, so nobody gets in
        if path != "/" and sent.get("Sec-Fetch-Site", "none") not in ("none", "same-origin"):
            return 403
        return None

    def refuse_socket(self, sent: Mapping[str, str], query: str) -> bool:
        """Browsers let any site open a WebSocket to any other, so the page's own address has to match to the port.
        Nothing belongs into the query: addresses end up in histories and logs."""
        return sent.get("Origin") != self.origin or bool(query)


def _login(value: str) -> str:
    """Tailscale writes a login with other than ASCII letters the way mail headers do."""
    if "=?" not in value:
        return value
    try:
        return str(make_header(decode_header(value)))
    except (HeaderParseError, LookupError, ValueError):
        return ""


class Window:
    """At most `most` events within `seconds`."""

    def __init__(self, most: int, seconds: float):
        self.most, self.seconds = most, seconds
        self._at: deque[float] = deque()

    def _forget(self) -> None:
        old = time.monotonic() - self.seconds
        while self._at and self._at[0] <= old:
            self._at.popleft()

    def add(self) -> bool:
        """Count one more. False when that is too many."""
        self._forget()
        if len(self._at) < self.most * 2:           # enough to know; an attacker must not fill the memory
            self._at.append(time.monotonic())
        return len(self._at) <= self.most

    @property
    def full(self) -> bool:
        self._forget()
        return len(self._at) >= self.most

    @property
    def empty(self) -> bool:
        self._forget()
        return not self._at


class Failures:
    """Refused sign-ins, counted for each address."""

    KEPT = 1000                                     # a program on this computer can make up addresses

    def __init__(self, limits: Limits):
        self._limits = limits
        self._by: dict[str, Window] = {}

    def blocked(self, address: str) -> bool:
        w = self._by.get(address)
        return w is not None and w.full

    def add(self, address: str) -> None:
        if address not in self._by:
            for a in [a for a, w in self._by.items() if w.empty]:
                del self._by[a]
            if len(self._by) >= self.KEPT:
                del self._by[next(iter(self._by))]
        self._by.setdefault(address, Window(self._limits.failures, self._limits.failures_s)).add()


class Strangers:
    """Connections that have not said yet who they are. Nobody is turned away because of them: when there are too many, the
    oldest from the address with the most has to go. So a device that opens lines and says nothing is only in its own way,
    and a phone gets in although it has left dead lines behind on its way from Wi-Fi to mobile data."""

    def __init__(self, limits: Limits):
        self._limits = limits
        self._by: dict[str, list[asyncio.Timeout]] = {}

    @contextlib.asynccontextmanager
    async def patience(self, address: str) -> AsyncIterator[None]:
        """Raises TimeoutError when the time is up, or when the place is needed."""
        async with asyncio.timeout(self._limits.sign_in_s) as mine:
            self._by.setdefault(address, []).append(mine)
            self._make_room()
            try:
                yield
            finally:
                if mine in (here := self._by.get(address, [])):
                    self._forget(address, here.index(mine))

    def _make_room(self) -> None:
        address = max(self._by, key=lambda a: len(self._by[a]))
        if len(self._by[address]) > self._limits.strangers or sum(map(len, self._by.values())) > self._limits.strangers_all:
            oldest = self._forget(address, 0)
            if not oldest.expired():
                oldest.reschedule(asyncio.get_running_loop().time())

    def _forget(self, address: str, n: int) -> asyncio.Timeout:
        gone = self._by[address].pop(n)
        if not self._by[address]:
            del self._by[address]
        return gone


class PairingCode:
    """The one code that can be open at a time. It works once."""

    def __init__(self, limits: Limits):
        self._limits = limits
        self._code = ""
        self._until = 0.0
        self._tries = 0

    def new(self) -> tuple[str, float]:
        """(the code, seconds it is good for)"""
        self._code = "".join(secrets.choice(SIGNS) for _ in range(CODE_LENGTH))
        self._until = time.monotonic() + self._limits.code_s
        self._tries = 0
        return self._code, self._limits.code_s

    def matches(self, typed: object) -> bool:
        """Counts as a try. A match does not use the code up yet: pairing can still fail because there are five devices
        already, and then the person should not need another code."""
        self._tries += 1
        good = (isinstance(typed, str) and bool(self._code) and time.monotonic() < self._until
                and secrets.compare_digest(typed.encode("utf-8", "replace"), self._code.encode()))
        if not good and self._tries >= self._limits.code_tries:
            self.end()
        return good

    def end(self) -> None:
        self._code = ""


NAME = re.compile(r"[A-Za-z0-9 ().\-]{1,40}\Z")


class Devices:
    """The paired phones and computers. `list` goes into the settings file as it is: it holds public keys, no secret."""

    def __init__(self, stored: list[dict], limits: Limits):
        self._limits = limits
        self.list: list[dict] = [dict(d) for d in stored if _sound(d)]
        self._drop_old()

    def _drop_old(self) -> None:
        old = time.time() - self._limits.device_s
        self.list[:] = [d for d in self.list if max(d["seen_at"], d["paired_at"]) > old]

    @property
    def full(self) -> bool:
        self._drop_old()
        return len(self.list) >= self._limits.devices

    def find(self, id_: object) -> dict | None:
        self._drop_old()
        return next((d for d in self.list if d["id"] == id_), None)

    def add(self, name: object, key: str) -> dict:
        """The name is shown on the desktop, so only harmless letters pass."""
        name = name.strip() if isinstance(name, str) and NAME.match(name.strip()) else "Browser"
        taken, n, plain = {d["name"] for d in self.list}, 2, name
        while name in taken:
            name, n = f"{plain} {n}", n + 1
        now = round(time.time())
        device = {"id": secrets.token_urlsafe(12), "name": name, "key": key, "paired_at": now, "seen_at": now}
        self.list.append(device)
        return device

    def remove(self, id_: str) -> bool:
        before = len(self.list)
        self.list[:] = [d for d in self.list if d["id"] != id_]
        return len(self.list) < before


def _sound(d: object) -> bool:
    """Whether an entry of the settings file is a device; the file can be edited by hand."""
    return (isinstance(d, dict) and all(isinstance(d.get(k), str) and d[k] for k in ("id", "name", "key"))
            and all(isinstance(d.get(k), (int, float)) for k in ("paired_at", "seen_at")) and _public(d["key"]) is not None)


def _public(key: object) -> ec.EllipticCurvePublicKey | None:
    try:
        return ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), base64.b64decode(key, validate=True))
    except (ValueError, TypeError, UnsupportedAlgorithm):
        return None


def signed(key: str, signature: object, text: str) -> bool:
    """Whether `text` was signed with the private half of this key (P-256, r and s in 64 bytes, as browsers write it)."""
    public = _public(key)
    try:
        raw = base64.b64decode(signature, validate=True)
        if public is None or len(raw) != 64:
            return False
        public.verify(encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")),
                      text.encode(), ec.ECDSA(hashes.SHA256()))
        return True
    except (ValueError, TypeError, InvalidSignature, UnsupportedAlgorithm):
        return False


def fingerprint(id_: str, kind: str, title: str, detail: str, note: str = "") -> str:
    """Of a question exactly as it is shown. The page works it out by itself from what it shows and signs that, so a yes
    can never count for other words than the ones the person read."""
    shown = json.dumps([id_, kind, title, detail, note], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(shown.encode()).hexdigest()
