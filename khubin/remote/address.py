"""Under which address the person's other devices reach the page, and who the person is, according to Tailscale.

We only ask. Publishing the page is one command that the person runs once; it may need their password, and other services
on this computer may be published the same way, so nothing here ever changes the configuration.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any, Iterator

from .. import host

log = logging.getLogger("khubin.remote")

PORTS = (8443, *range(8444, 8454))          # the first of these that nothing else uses


async def find_address(port: int = 8899) -> dict:
    """{"origin", "owner", "published", "command", "problem"}.

    `origin` is the page's address, or the one it will have once `command` was run. `problem` is empty or one of
    no_tailscale, no_answer (it is there and says nothing useful), signed_out, no_https (certificates are off for this tailnet), no_owner (the computer belongs to a tag,
    not to a person), public (this address is open to the whole internet; the page refuses such visitors).
    """
    status, serve = await asyncio.gather(_ask("status", "--json"), _ask("serve", "status", "--json"))
    answer = read(status, serve or {}, port)
    return answer | {"problem": "no_answer"} if status is None and host.tailscale()[0] else answer


async def _ask(*what: str) -> dict | None:
    program, _ = host.tailscale()
    if not program:
        return None
    try:
        # On a Mac app and command are one program. Without the variables of a terminal it opens as the app and never answers:
        # Khubin, opened with a double click, has none of them.
        p = await asyncio.create_subprocess_exec(program, *what, env=os.environ | {"TAILSCALE_BE_CLI": "1"}, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                                                 stderr=asyncio.subprocess.DEVNULL, **host.spawn())
        try:
            out, _ = await asyncio.wait_for(p.communicate(), 5)
        except asyncio.TimeoutError:
            host.kill_tree(p)
            await p.wait()
            raise
        said = json.loads(out or b"{}")
        return said if isinstance(said, dict) else None
    except (OSError, ValueError, asyncio.TimeoutError) as e:
        log.warning("tailscale %s: %s", what[0], type(e).__name__)
        return None


def read(status: dict | None, serve: dict, port: int) -> dict:
    """What the two answers of Tailscale mean for a page on this port."""
    # Without Tailscale the page still works on this computer itself, and through an ssh tunnel to this very port.
    answer: dict[str, Any] = {"origin": f"http://localhost:{port}", "owner": None, "published": False, "command": "", "problem": ""}
    if status is None:
        return answer | {"problem": "no_tailscale"}
    me = status.get("Self") or {}
    name = (me.get("DNSName") or "").rstrip(".").lower()
    if status.get("BackendState") != "Running" or not name:
        return answer | {"problem": "signed_out"}

    ours, public = _published_at(serve, name, port)
    https = ours or next((p for p in PORTS if p not in set(_taken(serve))), PORTS[0])
    answer["origin"] = f"https://{name}" + (f":{https}" if https != 443 else "")
    answer["published"] = ours is not None
    answer["command"] = f"{host.tailscale()[1]} serve --bg --https={https} http://127.0.0.1:{port}"
    if not me.get("Tags"):
        person = (status.get("User") or {}).get(str(me.get("UserID"))) or {}
        answer["owner"] = person.get("LoginName") or None
    if public:
        answer["problem"] = "public"
    elif not answer["owner"]:
        answer["problem"] = "no_owner"
    elif not status.get("CertDomains"):
        answer["problem"] = "no_https"
    return answer


def _configurations(serve: dict) -> Iterator[dict]:
    """The lasting one, and those of `tailscale serve` commands that are still running in some terminal."""
    yield serve
    for c in (serve.get("Foreground") or {}).values():
        if isinstance(c, dict):
            yield c


def _taken(serve: dict) -> Iterator[int]:
    for c in _configurations(serve):
        for p in c.get("TCP") or {}:
            if str(p).isdigit():
                yield int(p)


def _published_at(serve: dict, name: str, port: int) -> tuple[int | None, bool]:
    """(the https port that leads to our page or None, whether it is open to the internet)"""
    ours = {f"http://{h}:{port}" for h in ("127.0.0.1", "localhost")}
    for c in _configurations(serve):
        for where, site in (c.get("Web") or {}).items():
            host, _, https = where.rpartition(":")
            to = ((site.get("Handlers") or {}).get("/") or {}).get("Proxy") or ""
            if host.lower() == name and https.isdigit() and to.rstrip("/") in ours:
                return int(https), bool((c.get("AllowFunnel") or {}).get(where))
    return None, False
