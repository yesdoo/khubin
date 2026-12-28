"""Reads the names of buttons on the desktop of pretend.py, in a process of its own like a real reader: see khubin/driver/a11y.py.

What is there stands in the file that KHUBIN_PRETEND names, in desktop places. The desk writes it with write_down()."""
import json
import os
import sys
from pathlib import Path

from khubin.driver.a11y_items import inside
from khubin.wire import Conn


def snapshot(there: list[dict], xid: int, limit: int, skip: list[int]) -> list[dict]:
    return [{"role": "button", **{k: t[k] for k in ("name", "x", "y", "w", "h")}, "state": ""} for t in there if t["xid"] == xid and xid not in skip][:limit]


def at(there: list[dict], x: int, y: int, skip: list[int]) -> dict:
    return next((told(t) for t in there if t["xid"] not in skip and inside((t["x"], t["y"], t["w"], t["h"]), x, y)), {})


def focused(there: list[dict], skip: list[int]) -> dict:
    return next((told(t, "field") for t in there if t["front"] and t["xid"] not in skip), {})


def told(t: dict, role: str = "button") -> dict:
    return {"role": role, "name": t["name"], "app": t["app"], "window": t["window"], "password": t["name"] == "Password", "editable": role == "field"}


def main() -> None:
    conn, file = Conn(), Path(os.environ["KHUBIN_PRETEND"])
    conn.event("ready", bus=True)
    for m, _ in conn.messages():
        there = json.loads(file.read_text("utf-8")) if file.exists() else []
        conn.answer(m["id"], {"bus": True, "value": {"snapshot": snapshot, "at": at, "focused": focused}[m["m"]](there, **m["p"])})


if __name__ == "__main__":
    sys.exit(main())
