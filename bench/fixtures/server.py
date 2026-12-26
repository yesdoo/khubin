"""The web server behind the bench's pages. It only listens on this computer, on a free port.

    site = Site(); url = site.start()
    client = SiteClient(url, site.key)         # may live in another process
    client.state("mail"), client.log("mail", "send"), client.do("mail", "send", {...})

Every change a page makes and every click, scroll and field entry on it ends up in one log with the time it reached
the server. The checks read that log and the state, never the screen.
"""
from __future__ import annotations

import copy
import json
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from . import apps

WEB = Path(__file__).resolve().parent / "web"
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".svg": "image/svg+xml", ".png": "image/png"}
LATE = {"header": 0.9, "list": 2.2, "coupon": 3.6}         # seconds until the parts of the slow page arrive
HOLD = 60.0                                                # and the longest that they wait for the bench to say "now"
MAX_BODY = 4 * 1024 * 1024


class Site:
    """All websites, their state and the log, served by one local web server."""

    def __init__(self) -> None:
        self.key = secrets.token_hex(12)                    # part of the bench's own addresses, unknown to the pages
        self._lock = threading.RLock()
        self._state = apps.fresh()
        self._log: list[dict] = []
        self._server: _Server | None = None
        self.url = ""

    def start(self) -> str:
        site = self

        class Handler(_Handler):
            pass

        Handler.site = site
        self._server = _Server(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever, name="fixture-site", daemon=True).start()
        self.url = f"http://localhost:{self._server.server_port}/"
        return self.url

    def stop(self) -> None:
        if self._server:
            self._server.shutdown()
            self._server.server_close()
            self._server = None

    # ---- what the pages and the bench may do

    def reset(self, changes: dict[str, dict] | None = None) -> None:
        """Back to the beginning, with some values of some websites changed for the next task."""
        with self._lock:
            self._state = apps.fresh()
            self._log.clear()
            for app, values in (changes or {}).items():
                self._state[app].update(copy.deepcopy(values))

    def state(self) -> dict:
        with self._lock:
            return copy.deepcopy(self._state)

    def log(self) -> list[dict]:
        with self._lock:
            return copy.deepcopy(self._log)

    def note(self, page: str, event: str, data: dict) -> None:
        with self._lock:
            self._log.append({"t": time.time(), "page": page, "event": event, "data": data})

    def do(self, app: str, action: str, data: dict) -> dict:
        act = apps.ACTIONS.get(app, {}).get(action)
        if act is None:
            raise apps.Refused(f"{app} cannot {action}")
        with self._lock:
            try:
                answer = act(self._state[app], data) or {}
            except apps.Refused as e:
                self.note(app, "refused", {"action": action, "why": str(e), **data})
                raise
            except (KeyError, TypeError, ValueError) as e:
                raise apps.Refused(f"{app}.{action}: {e!r}") from e
            self.note(app, "rejected" if "errors" in answer else action, {**data, **answer})
            return answer


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request: Any, client_address: Any) -> None:
        if not isinstance(sys.exc_info()[1], ConnectionError):      # a browser that is ended breaks off in mid-sentence
            super().handle_error(request, client_address)


class _Handler(BaseHTTPRequestHandler):
    site: Site
    protocol_version = "HTTP/1.1"

    def log_message(self, *args: object) -> None:          # the site keeps its own log
        pass

    def _answer(self, code: int, body: bytes, kind: str = "application/json; charset=utf-8") -> None:
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass                                            # the page was closed while we answered

    def _json(self, value: Any, code: int = 200) -> None:
        self._answer(code, json.dumps(value, ensure_ascii=False).encode())

    def do_GET(self) -> None:
        parts = [p for p in unquote(urlsplit(self.path).path).split("/") if p]
        if parts[:1] == [self.site.key]:
            if parts[1:] == ["state"]:
                return self._json(self.site.state())
            if parts[1:] == ["log"]:
                return self._json(self.site.log())
        elif parts[:1] == ["api"] and len(parts) == 2 and parts[1] in apps.ACTIONS:
            return self._json(self.site.state()[parts[1]])
        elif parts[:2] == ["api", "slow"] and len(parts) == 3 and parts[2] in LATE:
            until = time.monotonic() + HOLD
            while self.site.state()["slow"]["held"] and time.monotonic() < until:
                time.sleep(0.05)
            time.sleep(LATE[parts[2]])
            return self._json({"part": parts[2]})
        elif parts[:1] == ["static"] and len(parts) == 2:
            return self._file(parts[1])
        elif not parts:
            return self._file("index.html")
        elif parts[0] in apps.ACTIONS:
            return self._file(f"{parts[0]}.html")
        self._answer(404, "ไม่พบหน้านี้ / Not found".encode(), "text/plain; charset=utf-8")

    def _file(self, name: str) -> None:
        path = WEB / name
        if "/" in name or path.suffix not in TYPES or not path.is_file():
            return self._answer(404, b"not found", "text/plain")
        self._answer(200, path.read_bytes(), TYPES[path.suffix])

    def do_POST(self) -> None:
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            return self._json({"error": "too large"}, 413)
        try:
            data = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return self._json({"error": "not JSON"}, 400)
        parts = [p for p in urlsplit(self.path).path.split("/") if p]
        try:
            if parts == [self.site.key, "reset"]:
                self.site.reset(data)
                return self._json({})
            if parts[:1] == ["log"] and len(parts) == 2:
                for entry in data if isinstance(data, list) else [data]:
                    self.site.note(parts[1], str(entry.get("event", "?")), entry.get("data") or {})
                return self._json({})
            if parts[:1] == ["api"] and len(parts) == 3:
                return self._json(self.site.do(parts[1], parts[2], data))
        except apps.Refused as e:
            return self._json({"error": str(e)}, 400)
        self._json({"error": "no such address"}, 404)


class SiteClient:
    """The bench's view of a running site, from any process."""

    def __init__(self, url: str, key: str):
        self.url, self.key = url, key
        # "localhost" may resolve to ::1 first, where nothing listens
        self._base = url.replace("//localhost:", "//127.0.0.1:")

    def _call(self, path: str, data: Any = None) -> Any:
        req = urllib.request.Request(self._base + path, method="GET" if data is None else "POST",
                                     data=None if data is None else json.dumps(data, ensure_ascii=False).encode())
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            raise apps.Refused(json.loads(e.read()).get("error", str(e))) from None

    def state(self, app: str) -> dict:
        return self._call(f"{self.key}/state")[app]

    def log(self, page: str = "", *events: str) -> list[dict]:
        return [e for e in self._call(f"{self.key}/log") if (not page or e["page"] == page) and (not events or e["event"] in events)]

    def do(self, app: str, action: str, data: dict | None = None) -> dict:
        return self._call(f"api/{app}/{action}", data or {})

    def note(self, page: str, event: str, data: dict | None = None) -> None:
        self._call(f"log/{page}", {"event": event, "data": data or {}})

    def reset(self, changes: dict[str, dict] | None = None) -> None:
        self._call(f"{self.key}/reset", changes or {})
