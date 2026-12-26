"""Which addresses are opened, and what is said when a program is not found or an address refused. The same on every system."""
from __future__ import annotations

import re
from typing import Callable, Iterable
from urllib.parse import quote, unquote, urlsplit


class Refused(Exception):
    """An action that was not carried out, or not to its end. `code` is one of those in the Driver API."""

    def __init__(self, code: str, message: str = "", **details: bool):
        super().__init__(message or code)
        self.code, self.details = code, details


class NoApp(Exception):
    """No installed program is certainly the one that was meant. `suggestions` are names that come near."""

    def __init__(self, query: str, suggestions: Iterable[str] = ()):
        self.query, self.suggestions = query, list(suggestions)[:5]
        near = f"; similar: {', '.join(self.suggestions)}" if self.suggestions else ""
        super().__init__(f"no program fits {query[:80]!r}{near}")


class BadAddress(Refused, ValueError):
    """An address that is never opened."""

    def __init__(self, message: str):
        super().__init__("bad", message)


def checked(address: str, own_file: Callable[[str, str], str]) -> str:
    """The address in full and without anything a program could take for something else. Raises BadAddress. `own_file` says whether a file may be opened."""
    s = address.strip()
    if not s or len(s) > 8000 or re.search(r"[\x00-\x1f\x7f]", s):
        raise BadAddress("this is not an address")
    if re.match(r"(?:localhost|\d{1,3}(?:\.\d{1,3}){3}|\[[0-9a-f:]+\])(?::\d+)?(?:[/?#]|$)", s, re.I):
        s = "http://" + s
    elif re.match(r"(?:[\wั-๎-]+\.)+[^\W\d_]{2,}\.?(?::\d+)?(?:[/?#]|$)", s) and not s.startswith("-"):      # Thai vowels and tone marks are no \w
        s = "https://" + s
    try:
        parts = urlsplit(s)
        host = parts.hostname or ""
        if not host.isascii():
            s = s.replace(host, host.encode("idna").decode(), 1)
        s.encode()                          # half a letter cannot be sent
    except ValueError as e:                 # a UnicodeError is one too
        raise BadAddress(f"this is not an address: {e}") from None
    scheme = parts.scheme.lower()
    if scheme in ("http", "https"):
        if not re.match(r"[\w\[]", host) and not re.match(r"[0-9a-f:]+$", host) or re.search(r"\s", host):
            raise BadAddress("this web address names no site")
        if "@" in parts.netloc:             # it would sign the person in, and https://bank.com@other.com/ is no bank
            raise BadAddress("addresses with a name or a password in them are not opened")
    elif scheme == "mailto":
        if not parts.path or parts.path.startswith("-") or "attach" in unquote(parts.query + parts.fragment).lower():
            raise BadAddress("this mail address names nobody, or wants to add a file")
    elif scheme == "file":
        return own_file(s, host)
    else:
        raise BadAddress(f"addresses of the kind {scheme or s[:20]!r} are not opened")
    return quote(s, safe="%/:?#[]@!$&'()*+,;=-._~|")
