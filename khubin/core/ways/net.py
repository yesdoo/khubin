"""The way out of this computer, the same for every AI: whom to trust, through which proxy, and what is left of a key that somebody has pasted."""
from __future__ import annotations

import ipaddress
import logging
import socket
import ssl
from contextlib import suppress
from functools import cache
from urllib.parse import urlsplit
from urllib.request import getproxies, proxy_bypass

log = logging.getLogger("khubin")
TAILNET = ipaddress.ip_network("100.64.0.0/10")         # Tailscale's addresses: one's own computers, and encrypted on the way


@cache
def trusted() -> ssl.SSLContext:
    """Whom to trust is for the system to say. On macOS Python knows no certificates of its own, and there and on Windows a company's or a
    virus scanner's own certificate is known only to the system."""
    try:
        import truststore
    except ImportError:
        return ssl.create_default_context()
    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


def at_home(host: str) -> bool:
    """On this computer or in the person's own network."""
    with suppress(OSError, ValueError):                 # as the system reads it: 134744072 is 8.8.8.8, and no name of a computer
        host = socket.inet_ntoa(socket.inet_aton(host))
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:                                  # other letters may hide a dot: "evil。example" is evil.example for whoever looks it up
        return host.isascii() and ("." not in host or host.endswith((".localhost", ".local", ".lan", ".internal", ".home.arpa", ".ts.net")))
    if ip.version == 6 and (ip.sixtofour or ip.teredo):         # these lead to somebody on the internet
        return False
    return ip.is_private or ip.is_loopback or ip.is_link_local or ip in TAILNET


def way_out(address: str) -> str | None:
    """The proxy that the system prescribes for this address: from the environment, or from the settings of Windows and macOS. (aiohttp could look
    by itself, but it would also read ~/.netrc.) A script that decides about proxies is not carried out: where there is only that, HTTPS_PROXY has to
    name one."""
    u = urlsplit(address)
    if at_home(u.hostname or "") or proxy_bypass(u.hostname or ""):
        return None
    if not (proxy := getproxies().get(u.scheme)):
        return None
    proxy = proxy if "://" in proxy else "http://" + proxy
    if proxy.startswith(("http://", "https://")):
        return proxy
    log.warning("a proxy of a kind that we cannot use: %s", proxy.split("://")[0])
    return None


def tidy(key: str) -> str:
    """What is copied from a web page or a chat brings spaces, line ends and invisible signs along."""
    return "".join(c for c in key if "!" <= c <= "~")
