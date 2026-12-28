"""`khubin report`: what can be told in public about a problem, and nothing else.

The log and the screen of a program that sees everything may show anything: names, mails, the folder with the person's name in
it. So this does not try to find what is private and take it out. It is the other way round: only what this file knows goes in.
Times, counts, the names of our own parts, error codes, the kind of a mistake and the line of our own code where it happened. Of
every other line only the number is told.

Nothing is sent. The person sees the text, may change it, and sends it themselves.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import quote

from . import __version__

PROJECT = "yesdoo/khubin"                # on GitHub
MAIL = ""                               # for people without an account there; "" as long as nobody reads such mails
LONGEST = 6000                          # characters of an address. GitHub took 6,600 and answered 500 to 7,000 and 414 to 8,300 (26 December 2026)
LAST = 40                               # events of the log that are told

# Words that may stand in a report, because they are ours. A pattern would not do: "somchai" looks like a code too.
OURS = frozenset("""
    start end win mac linux driver ui ears eyes a11y
    turn action task done fail stopped idle listening thinking acting paused confirm ask error
    click double triple right middle move drag scroll type key hold open url focus wait look zoom say guide circle box arrow text draw clear style speed mute
    stale cancelled person off_screen own_window bad no_app no_window locked declined no_answer broken_off late password secret address blocked
    permission asking asleep failed closed secure blind gone timeout busy taken
    no_key bad_key own_brain signed_out limit overloaded network refused no_program too_long unknown driver_dead no_mic mic_denied mic_lost engine same_thing
    not_allowed out_of_reach uac lock no_screen wayland too_old secure blind
    code full order time
    chatgpt claude openai gemini other local good model consent signed_out damaged no_room no_folder no_build no_memory crashed slow declined cancelled timed_out no_plan
    hello look aim act remember settle point focused apps hotkey give_back stream alive
    openrouter key credit budget own_budget rate server privacy policy region verify certificate not_running lan name address request size line deaf loading
""".split())

PARTS = r"(driver|ui|ears|eyes|a11y)"
KNOWN: tuple[tuple[str, str], ...] = (
    (r"khubin (\d{1,3}\.\d{1,3}\.\d{1,4})\S* starting(?: on (\w+))?$", "start {0} {1}"),
    (r"leaving$", "end"),
    (r"there is no AI: ", "no AI"),
    (r"no notification: ", "a notification could not be shown"),
    (r"nothing here opens ", "a page could not be opened"),
    (r"the keyring is not used: ", "the keyring is not used"),
    (rf"{PARTS} is ready$", "{0} ready"),
    (rf"{PARTS} did not start\b", "{0} did not start"),
    (rf"{PARTS} ended with (-?\d+|None) \((\d+) times", "{0} ended with {1}, {2} in a minute"),
    (rf"{PARTS} ended with the desktop$", "{0} ended with the desktop"),
    (rf"{PARTS} hangs in ([a-z_]+);", "{0} hangs in {1}"),
    (r"eyes: missing or damaged\b", "eyes: files missing"),
    (r"eyes: the reader (did not start|ended|hangs)\b", "eyes {0}"),
    (r"the button reader is not installed\b", "eyes: not installed"),
    (r"(driver|ears): (\w+) ", "{0} says {1}"),
    (r"shortcut \S+: (taken|bad)$", "shortcut {0}"),
    (r"models: the (ears|eyes) are here$", "models: {0} here"),
    (r"models: the (ears|eyes) could not be fetched: (\w+)", "models: {0} failed, {1}"),
    (r"connecting (\w+): (\w+)$", "connecting {0}: {1}"),
    (r"hearing (\w+): (\w+)$", "hearing {0}: {1}"),
    (r"problem (\w+): ", "problem {0}"),
    (r"settings: ", "settings could not be read"),
    (r"settings could not be saved\b", "settings could not be saved"),
    (r"setting refused\b", "a setting was refused"),
    (r"the page for phone and Mac (is on|could not start)", "phone page {0}"),
    (r"a connection was refused: (.*)", "phone refused: {0}"),
)
NUMBERS = {"turn": ("n", "look_ms", "first_text_ms", "first_action_ms", "reply_ms", "settle_ms", "actions", "pictures", "tokens"),
           "action": ("n", "ms", "at_ms"), "task": ("seconds", "turns", "actions", "first_action_ms")}
CODES = ("verb", "err", "result", "ok")
STAMP = re.compile(r"\d{4}-\d\d-\d\d (\d\d:\d\d:\d\d),\d+ (DEBUG|INFO|WARNING|ERROR|CRITICAL) (.*)")
HERE = Path(__file__).resolve().parent
FRAME = re.compile(r'\s*File "([^"]+)", line (\d+), in (<?\w+>?)$', re.ASCII)
MISTAKE = re.compile(r"(?:[A-Za-z_]\w*\.)*([A-Z][A-Za-z]*(?:Error|Exception|Expired|Interrupt|Exit|Timeout|Warning|Refused|Picture|Group))(?::|\Z)", re.ASCII)
INNER = re.compile(r"\[[a-z0-9]+\] ")          # a helper's own words, passed on by the core


def events(lines: Iterable[str]) -> tuple[list[str], int]:
    """What may be told of a log, and how many lines may not."""
    out: list[str] = []
    left = 0
    at, place, in_mistake = "", "", False
    for line in lines:
        line = line.rstrip("\n")
        if m := STAMP.match(line):
            at, _, line = m.groups()
            in_mistake = False
        line = INNER.sub("", line, count=1)
        if line.startswith("Traceback (most recent call last)"):
            place, in_mistake = "", True
            continue
        if in_mistake:
            if m := FRAME.match(line):
                if file := _our_file(m[1]):
                    place = f" in {file}:{m[2]} {m[3]}"
            elif line[:1] not in (" ", "\t", ""):              # the kind of the mistake; its message may quote anything
                m = MISTAKE.match(line)
                out.append(f"{at} {m[1] if m else 'a mistake'}{place}".strip())
                in_mistake = False
            continue
        said = _known(line)
        if said:
            out.append(f"{at} {said}".strip())
        elif line.strip():
            left += 1
    return out, left


def _our_file(path: str) -> str:
    """The place of a file inside our program, "" for a file that is not part of it: other people's paths tell where they live."""
    parts = re.split(r"[/\\]", path)
    for i in range(len(parts) - 1, 0, -1):
        if parts[i - 1] == HERE.name and (HERE / "/".join(parts[i:])).is_file():
            return "/".join([HERE.name, *parts[i:]])
    return ""


def _known(line: str) -> str:
    if m := re.match(r"(turn|action|task) (\{.*\})$", line):
        try:
            p = json.loads(m[2])
        except ValueError:
            return ""
        return m[1] + "".join(f" {k}={v}" for k, v in p.items() if _harmless(m[1], k, v)) if isinstance(p, dict) else ""
    if m := re.match(r"the AI is reached through (?:khubin\.([a-z_.]+)|\S+)$", line):
        ours = m[1] and (HERE / (m[1].replace(".", "/") + ".py")).is_file()
        return f"the AI is reached through {m[1] if ours else 'a file of their own'}"
    for pattern, says in KNOWN:
        if m := re.match(pattern, line):
            return says.format(*map(_ours, m.groups())).rstrip()
    return ""


def _ours(word: Any) -> str:
    """The word when it is a number or one of ours, else "?"."""
    if not word:
        return ""
    return word if isinstance(word, str) and (word in OURS or re.fullmatch(r"-?\d{1,3}(?:\.\d{1,4}){0,2}|None|did not start|ended|hangs|is on|could not start", word)) else "?"


def _harmless(event: str, key: str, value: Any) -> bool:
    if key in NUMBERS[event]:
        return value is None or isinstance(value, (int, float))
    return key in CODES and (isinstance(value, bool) or value in OURS)


def short(events_: list[str]) -> list[str]:
    """Equal events in a row become one with a number: a helper that dies again and again would fill everything."""
    out: list[tuple[str, int]] = []
    for e in events_:
        time, _, what = e.partition(" ")
        if out and out[-1][0].partition(" ")[2] == what:
            out[-1] = (e, out[-1][1] + 1)
        else:
            out.append((e, 1))
    return [e if n == 1 else f"{e}  ({n} times)" for e, n in out][-LAST:]


def text(system: str, checks: Iterable[tuple[bool | None, str]], status: dict[str, Any], log: Iterable[str], version: str = __version__) -> str:
    """The whole report. checks: those of `khubin doctor`, in English. status: the answer of a running Khubin, {} when none runs."""
    out = [f"Khubin {version}", system]
    if status:
        parts = status.get("parts") or {}
        down = [n for n, alive in parts.items() if not alive]
        out.append(f"running: state {_ours(status.get('state'))}, trouble {_ours(status.get('trouble')) or 'none'}, ears {_ours(status.get('ears')) or 'fine'}, "
                   f"{int(status.get('mics') or 0)} microphones, not running: {', '.join(map(_ours, down)) or 'none'}")
    else:
        out.append("not running")
    out += [f"{ {True: 'yes ', False: 'NO  ', None: '-   '}[ok] }{plain(what)}" for ok, what in checks]
    said, left = events(log)
    out += ["", f"last events ({left} other lines of the log are left out):", *(short(said) or ["none"])]
    return "\n".join(out)


def plain(check: str) -> str:
    """The sentence of a check without what stands behind it: there may be a path or the words of another program."""
    return check if check.startswith("The AI: ") else re.split(r"[:(]", check, maxsplit=1)[0].strip()


def cut(report: str, room: Callable[[str], bool]) -> str:
    """Shorter, from the oldest event on, until it fits."""
    head, mark, tail = report.partition("\nlast events")
    title, *rest = tail.split("\n")
    while rest and not room(head + mark + "\n".join([title, *rest])):
        rest = rest[1:]
    return head + mark + "\n".join([title, *rest])


def address(report: str, system: str = "", project: str = PROJECT) -> str:
    """The form on GitHub with the report already in it. It is only opened; sending it is a click of the person there."""
    def link(r: str) -> str:
        return f"https://github.com/{project}/issues/new?template=problem.yml&system={quote(system)}&report={quote(r)}"
    return link(cut(report, lambda r: len(link(r)) <= LONGEST))


def mail(report: str, to: str = MAIL) -> str:
    """The same as a mail that is ready to be sent, or "" when nobody would read it."""
    if not to:
        return ""
    def link(r: str) -> str:
        return f"mailto:{to}?subject={quote('Khubin: a problem')}&body={quote(r)}"
    return link(cut(report, lambda r: len(link(r)) <= 1900))         # some mail programs take no more than 2,000


def last_lines(folder: Path, n: int = 2000) -> list[str]:
    out: list[str] = []
    for name in ("khubin.log.1", "khubin.log"):
        try:
            out += (folder / name).read_text("utf-8", errors="replace").splitlines()
        except OSError:
            pass
    return out[-n:]


def collect(status: dict[str, Any] | None = None) -> tuple[str, str]:
    """The report of this computer, and its system. It takes some seconds. status: that of the running Khubin, when it asks itself."""
    from . import doctor, host
    from .cli import Line, NotRunning
    running = status is not None
    if not running:
        try:
            status = Line().ask("status")
        except (NotRunning, RuntimeError, OSError):
            status = {}
    system = host.machine()
    return text(system, [(c.ok, c.told or c.en) for c in doctor.checks(running)], status, last_lines(host.state_dir())), system


def main() -> int:
    report, system = collect()
    print(report)
    print("\nThis is all that would be told, and nothing has been sent. To send it, open this address and read it once more there: / "
          "นี่คือทั้งหมดที่จะบอก และยังไม่ได้ส่งอะไรออกไป ถ้าจะส่ง เปิดที่อยู่นี้แล้วอ่านอีกครั้งก่อนกดส่ง:")
    print(address(report, system))
    return 0
