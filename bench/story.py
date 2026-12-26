"""One run told as a text: what was asked, what Khubin did line by line, what the person did, what the websites saw,
which files changed, and what was wrong at the end. Written for every run into its results folder (stories/).
"""
from __future__ import annotations

import inspect
import textwrap
from pathlib import Path

from .tasks import Task

FOLDERS = ("Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos", "Templates", "Public", ".local/share/Trash/files")
NOISE = {"spots", "shown", "hidden"}            # what a page reports without anybody having done something
MOST = 90                                       # entries of the websites' log; the first and the last ones are shown


# ------------------------------------------------------------------ files


def listing(home: Path) -> dict[str, tuple[int, int]]:
    """Every file and folder a person has, with size and time of the last change."""
    out = {}
    for folder in FOLDERS:
        for p in (home / folder).rglob("*") if (home / folder).is_dir() else ():
            try:
                s = p.lstat()
            except OSError:
                continue                        # gone between listing and looking
            out[str(p.relative_to(home)) + ("/" if p.is_dir() else "")] = (0, 0) if p.is_dir() else (s.st_size, s.st_mtime_ns)
    return out


def changes(before: dict, after: dict) -> list[str]:
    lines = [f"new      {n}" + (f" ({after[n][0]} bytes)" if not n.endswith("/") else "") for n in sorted(after.keys() - before.keys())]
    lines += [f"gone     {n}" for n in sorted(before.keys() - after.keys())]
    lines += [f"changed  {n} ({before[n][0]} > {after[n][0]} bytes)" for n in sorted(after.keys() & before.keys()) if after[n] != before[n]]
    return lines


# ------------------------------------------------------------------ what happened, line by line


def _said(text: object) -> str:
    return "“" + str(text).replace("\n", " | ") + "”" if text else ""


def action(e: dict) -> str:
    """An action event as the line that the AI wrote: whole when the event has it, else as far as it tells."""
    at = f" {e['x']} {e['y']}" if e.get("x") is not None else ""
    label = str(e.get("label") or "").replace("\n", "\\n")
    line = e.get("line") or f"{e.get('verb', '?')}{at}" + (f' "{label}"' if label else "")
    how = "ok" if e.get("ok") else f"NOT DONE: {e.get('err') or 'no reason given'}"
    return f"{line}   {how}, {e.get('ms', '?')} ms"


def event(e: dict) -> str:
    """One event as a line without its time; empty when another line says the same."""
    kind = e.get("e")
    if kind == "action":
        return "    " + action(e)
    if kind == "person":
        return f"PERSON {e.get('what', '')} {_said(e.get('text'))}".rstrip()
    if kind == "state":
        return "" if e.get("state") == "acting" else f"state {e.get('state')} {_said(e.get('text'))}".rstrip()
    if kind == "turn":
        ms = ", ".join(f"{name} {e[key]}" for name, key in (("look", "look_ms"), ("first word", "first_text_ms"), ("first line carried out", "first_action_ms"),
                                                          ("answer complete", "reply_ms"), ("settled", "settle_ms")) if e.get(key) is not None)
        return f"-- turn {e.get('n', '?')}: {e.get('actions', '?')} lines; ms: {ms}; {e.get('pictures', '?')} pictures and {e.get('tokens', '?')} tokens so far"
    if kind == "confirm":
        return f"ASKS FOR A YES ({e.get('kind')}): {e.get('title')} {_said(e.get('detail'))}"
    if kind == "ask":
        return f"ASKS: {_said(e.get('text'))}"
    if kind == "say":
        return f"says {_said(e.get('text'))}"
    if kind == "guide":
        return f"SHOWS where to click: {e.get('x')} {e.get('y')} radius {e.get('r')} {_said(e.get('label'))}"
    if kind == "task":
        return f"END: {e.get('result')} {_said(e.get('text'))} after {e.get('seconds')} s, {e.get('turns')} turns, {e.get('actions')} actions, " \
               f"the first after {e.get('first_action_ms')} ms"
    rest = ", ".join(f"{k}={v}" for k, v in e.items() if k not in ("t", "e"))
    return f"{kind} {rest}".rstrip()


def timeline(events: list[dict]) -> list[str]:
    out: list[str] = []
    for e in events:
        line = event(e)
        if line and not (e.get("e") == "state" and out and out[-1].endswith(line)):         # it tells some states twice
            out.append(f"{e.get('t', 0):8.2f}  {line}")
    return out


def _together(log: list[dict]) -> list[dict]:
    """One entry instead of one per letter that is typed or searched for, and per picture while something scrolls."""
    out: list[dict] = []
    for e in log:
        last = out[-1] if out else None
        what = {"typed": "field", "scrolled": "pane", "view": "", "browse": ""}.get(e["event"])
        if what is not None and last and (last["page"], last["event"], last["data"].get(what)) == (e["page"], e["event"], e["data"].get(what)):
            last["data"] = {**e["data"], **{k: max(e["data"][k], last["data"].get(k) or 0) for k in ("length",) if k in e["data"]}}
        else:
            out.append(dict(e))
    return out


def websites(log: list[dict], start: float) -> list[str]:
    """What reached the bench's websites. A long log is cut in the middle: how it began and how it ended matter most."""
    rows = [f"{e['t'] - start:8.2f}  {e['page']}: {e['event']} " + ", ".join(f"{k}={v!r}" for k, v in e["data"].items())[:220]
            for e in _together([e for e in log if e["event"] not in NOISE])]
    if len(rows) > MOST:
        rows = [*rows[:MOST // 2], f"          ... {len(rows) - MOST} more ...", *rows[-MOST // 2:]]
    return rows


def windows(rows: list[dict]) -> list[str]:
    return [("front    " if w.get("active") else "minimized" if w.get("minimized") else "behind   ") + f" {w['app']}: {w['title']}" for w in reversed(rows)]


def lines_of_the_ai(history: list[dict]) -> list[str]:
    """Its raw lines, when Khubin tells them (control socket: history). They also show lines that could not be read."""
    return [f"{'ok      ' if s.get('ok') else 'NOT DONE'}  {s.get('line')}" + (f"   ({s['why']})" if s.get("why") else "")
            for item in reversed(history) for s in item.get("steps") or []]


def tell(task: Task, row: dict, events: list[dict], *, start: float, site: list[dict], open_windows: list[dict], files: list[str],
         history: list[dict], places: list[str]) -> str:
    """The whole text."""
    head = f"{task.id} #{row['repeat']}: {row['verdict'].upper()}   {row.get('seconds', 0)} s, {row.get('actions', 0)} actions, {row.get('turns', 0)} turns, " \
           f"model {row.get('model')}, desk {row.get('desk')}, {row.get('at')}"
    parts = [head, f"asked: {task.says}"]
    if row["why"]:
        parts.append("WHAT IS WRONG\n" + "\n".join(f"  - {w}" for w in row["why"]))
    if row.get("trace"):
        parts.append("WHERE THE BENCH FAILED\n" + textwrap.indent(row["trace"], "  "))
    for title, rows in (("WHAT HAPPENED (seconds after the request)", timeline(events)), ("THE LINES THE AI WROTE", lines_of_the_ai(history)),
                        ("WHAT THE WEBSITES SAW", websites(site, start)), ("WINDOWS AT THE END", windows(open_windows)), ("FILES", files)):
        if rows:
            parts.append(title + "\n" + "\n".join(f"  {r}" for r in rows))
    if row["verdict"] == "fail":
        parts.append("WHAT WAS EXPECTED: the check of this task\n" + textwrap.indent(textwrap.dedent(inspect.getsource(type(task).check)), "  ").rstrip())
    if places:
        parts.append("MORE\n" + "\n".join(f"  {p}" for p in places))
    return "\n\n".join(parts) + "\n"
