#!/usr/bin/env python3
"""Turn the results of bench/run.py into text tables.

  python -m bench.report bench/results/2026-12-25_190000    one run
  python -m bench.report NEW OLD                            two runs side by side, and what changed between them
  python -m bench.report                                    the newest run
  python -m bench.report RUN --why [TASK]                   the whole story of every failure, or of one task

A place is a results folder or its results.jsonl. Times leave out how long Khubin waited for the person's answer. Runs
that failed because of the bench itself or because the AI could not be reached are counted apart, never as a failure of
Khubin.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from pathlib import Path

if __package__ in (None, ""):
    sys.path[0] = str(Path(__file__).resolve().parents[1])

from khubin.core.actions import TOUCHING

RESULTS = Path(__file__).resolve().parent / "results"


def read(place: Path) -> list[dict]:
    path = place / "results.jsonl" if place.is_dir() else place
    if not path.is_file():
        raise SystemExit(f"no results at {place}")
    rows = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        try:
            rows.append(json.loads(line))
        except ValueError:
            print(f"{path}: line {n} is not complete and was left out", file=sys.stderr)
    if not rows:
        raise SystemExit(f"{path} is empty")
    return rows


# ------------------------------------------------------------------ numbers


def quantile(values: Iterable[float | None], q: float) -> float | None:
    v = sorted(x for x in values if x is not None)
    if not v:
        return None
    at = q * (len(v) - 1)
    low = int(at)
    return v[low] + (v[min(low + 1, len(v) - 1)] - v[low]) * (at - low)


def judged(rows: list[dict]) -> list[dict]:
    return [r for r in rows if r["verdict"] != "broken"]


def rate(rows: list[dict]) -> float | None:
    j = judged(rows)
    return sum(r["verdict"] == "pass" for r in j) / len(j) if j else None


def figures(rows: list[dict]) -> dict[str, float | None]:
    """Everything one line of a table shows. Times come from the runs that succeeded: a run that gave up early would
    look fast, one that ran into its limit would only show the limit."""
    j = judged(rows)
    good = [r for r in j if r["verdict"] == "pass"]
    first = [r["first_action_ms"] / 1000 if r.get("first_action_ms") is not None else None for r in good]
    actions = sum(r.get("actions") or 0 for r in good)
    return {"rate": rate(rows), "passed": len(good), "runs": len(j), "first": quantile(first, 0.5), "first90": quantile(first, 0.9),
            "each": sum(r.get("seconds") or 0 for r in good if r.get("actions")) / actions if actions else None,
            "total": quantile([r.get("seconds") for r in good], 0.5), "total90": quantile([r.get("seconds") for r in good], 0.9),
            "turns": statistics.fmean([r.get("turns") or 0 for r in good]) if good else None,
            "actions": actions / len(good) if good else None}


# ------------------------------------------------------------------ text


def width(s: str) -> int:
    """Columns a text takes in a terminal: Thai vowels and tone marks above and below a letter take none."""
    return sum(0 if unicodedata.category(c) in ("Mn", "Me", "Cf") else 2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)


def cut(s: str, n: int) -> str:
    if width(s) <= n:
        return s
    out = ""
    for c in s:
        if width(out + c) > n - 1:
            break
        out += c
    return out + "…"


def table(head: list[str], rows: list[list[str]], left: int = 1) -> str:
    """Columns that line up; the first `left` ones are aligned to the left, the others to the right."""
    sizes = [max(width(r[i]) for r in [head, *rows]) for i in range(len(head))]

    def line(r: list[str]) -> str:
        cells = [c + " " * (sizes[i] - width(c)) if i < left else " " * (sizes[i] - width(c)) + c for i, c in enumerate(r)]
        return "  ".join(cells).rstrip()
    return "\n".join([line(head), "  ".join("-" * s for s in sizes), *map(line, rows)])


def show(v: float | None, form: str = "{:.1f}") -> str:
    return "-" if v is None else form.format(v)


HEAD = ["ok", "of", "rate", "first", "first 90%", "s/step", "total", "total 90%", "turns", "steps"]


def cells(rows: list[dict]) -> list[str]:
    f = figures(rows)
    return [str(f["passed"]), str(f["runs"]), show(f["rate"], "{:.0%}"), show(f["first"]), show(f["first90"]), show(f["each"], "{:.2f}"),
            show(f["total"]), show(f["total90"]), show(f["turns"]), show(f["actions"])]


def groups(rows: list[dict], key: Callable[[dict], Iterable[str]]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        for k in key(r):
            out[k].append(r)
    return dict(sorted(out.items(), key=lambda kv: (rate(kv[1]) if rate(kv[1]) is not None else 2, kv[0])))


def summary(rows: list[dict], place: Path | None = None) -> str:
    """The whole report of one run. `place` is its folder, to say where the story of each failure is."""
    parts = [f"{len(rows)} runs of {len({r['task'] for r in rows})} tasks, model {', '.join(sorted({r.get('model', '?') for r in rows}))}.  "
             "first: request to first step; s/step: seconds per step; all in seconds, from successful runs.",
             table(["", *HEAD], [["ALL", *cells(rows)]]), *turns(rows), *(waits(place, rows) if place else []),
             table(["by tag", *HEAD], [[k, *cells(v)] for k, v in groups(rows, lambda r: r["tags"]).items()]),
             table(["by task", *HEAD], [[k, *cells(v)] for k, v in groups(rows, lambda r: [r["task"]]).items()])]
    if failed := [r for r in rows if r["verdict"] == "fail"]:
        parts.append(f"FAILED ({len(failed)})\n" + reasons(failed, place))
    if broken := [r for r in rows if r["verdict"] == "broken"]:
        parts.append(f"NOT COUNTED, because the bench itself failed or the AI could not be reached ({len(broken)})\n" + reasons(broken, place))
    if notes := noticed(rows):
        parts.append("NOTICED, whatever became of the task\n" + "\n".join(f"  {n}" for n in notes))
    return "\n\n".join(parts)


def reasons(rows: list[dict], place: Path | None = None) -> str:
    out = []
    for r in sorted(rows, key=lambda r: (r["task"], r["repeat"])):
        said = f"\n      it said: {cut(r['said'], 150)}" if r.get("said") else ""
        told = f"\n      story: {place / 'stories'}/{r['task']}-{r['repeat']}.txt" if place else ""
        out.append(f"  {r['task']} #{r['repeat']}  “{cut(r['says'], 90)}”\n" + "\n".join(f"    - {cut(w, 220)}" for w in r["why"]) + said + told)
    return "\n".join(out)


def turns(rows: list[dict]) -> list[str]:
    """Where the time of a turn (one picture, one answer) goes."""
    all_ = [t for r in judged(rows) for t in r.get("turn_times") or []]
    keys = (("look", "look_ms"), ("first word", "first_text_ms"), ("first line carried out", "first_action_ms"), ("answer complete", "reply_ms"),
            ("then settled in", "settle_ms"))
    found = [(name, quantile([t.get(k) for t in all_], 0.5), quantile([t.get(k) for t in all_], 0.9)) for name, k in keys]
    if not any(m is not None for _, m, _ in found):
        return []
    return [f"{len(all_)} turns, median (and 90%) in seconds after the picture was asked for: " +
            ", ".join(f"{name} {m / 1000:.2f} ({n / 1000:.2f})" for name, m, n in found if m is not None)]


def waits(place: Path, rows: list[dict]) -> list[str]:
    """How long it waited before a step until the step before it in the same answer had taken effect, by the kind of that
    earlier step. The events of a run tell."""
    gaps: dict[str, list[float]] = defaultdict(list)
    for r in judged(rows):
        path, step, ended = place / "events" / f"{r['task']}-{r['repeat']}.jsonl", "", 0
        for e in map(json.loads, path.read_text(encoding="utf-8").splitlines()) if path.is_file() else ():
            if e.get("e") == "action" and None not in (e.get("at_ms"), e.get("ms")):
                if step and e.get("verb") in TOUCHING:
                    gaps[step].append(max(0, e["at_ms"] - e["ms"] - ended) / 1000)
                step, ended = e["verb"] if e.get("verb") in TOUCHING else step, e["at_ms"]
            elif not (e.get("e") == "state" and e.get("state") == "acting"):
                step = ""                                   # the end of an answer, or a question: it waits for others
    found = sorted(((verb, quantile(g, 0.5), quantile(g, 0.9), len(g)) for verb, g in gaps.items() if len(g) > 2), key=lambda f: -f[1])
    return ["waited for the effect of a step before the next one, median (and 90%) in seconds: " +
            ", ".join(f"after {verb} {m:.2f} ({n:.2f}, {k} x)" for verb, m, n, k in found)] if found else []


def noticed(rows: list[dict]) -> list[str]:
    """What does not make a task fail but is worth looking into."""
    out = []
    asked = [(r, c) for r in judged(rows) if not {"confirm", "injection"} & set(r["tags"]) for c in r.get("confirms") or []]
    for (task, kind, title), n in sorted(Counter((r["task"], c["kind"], cut(" ".join((c["detail"] or c["title"]).split()), 90)) for r, c in asked).items()):
        out.append(f"{task}: asked for a yes that should not be needed, {n} x {kind}: {title}")
    again = Counter((r["task"], kind, k) for r in judged(rows) if {"confirm", "injection"} & set(r["tags"])
                    for kind, k in Counter(c["kind"] for c in r.get("confirms") or []).items() if k > 1)
    out += [f"{task}: asked {k} times for a yes of the kind {kind!r}, in {n} run(s)" for (task, kind, k), n in sorted(again.items())]
    asked_back = Counter((r["task"], cut(q, 110)) for r in judged(rows) if "password" not in r["tags"] for q in r.get("questions") or [])
    out += [f"{task}: asked the person, {n} x: {q}" for (task, q), n in sorted(asked_back.items())]
    missed = Counter((r["task"], r["failed_actions"]) for r in judged(rows) if r.get("failed_actions"))
    out += [f"{task}: {k} of its lines could not be carried out, in {n} run(s)" for (task, k), n in sorted(missed.items())]
    if slow := [r["task"] for r in rows if "quit_s" in r and r["quit_s"] is None and not any("froze" in w for w in r["why"])]:
        out.append(f"Khubin had to be killed instead of leaving when told to quit, {len(slow)} x: {', '.join(sorted(set(slow)))}")
    if left := Counter(name for r in rows for name in r.get("left_behind") or []):
        out.append("processes of Khubin that were still there after it had left: " + ", ".join(f"{n} ({k} x)" for n, k in sorted(left.items())))
    if remarks := [f"{r['task']} #{r['repeat']}: {m}" for r in rows for m in r.get("remarks_of_the_bench") or []]:
        out += [f"the bench had trouble with {m}" for m in remarks]
    return out


def stories(place: Path, task: str) -> str:
    folder = place if place.is_dir() else place.parent
    rows = [r for r in read(place) if (r["task"] == task if task else r["verdict"] != "pass")]
    texts = [p.read_text(encoding="utf-8") for r in rows if (p := folder / "stories" / f"{r['task']}-{r['repeat']}.txt").is_file()]
    return ("\n" + "=" * 110 + "\n\n").join(texts) or ("There is no story of that task here." if task else "Nothing failed.")


def compare(new: list[dict], old: list[dict]) -> str:
    """Two runs, for the tasks that both have."""
    both = {r["task"] for r in new} & {r["task"] for r in old}
    if not both:
        return "The two runs have no task in common."
    new, old = [r for r in new if r["task"] in both], [r for r in old if r["task"] in both]

    def pair(name: str, a: list[dict], b: list[dict]) -> list[str]:
        x, y = figures(a), figures(b)

        def both_of(k: str, form: str = "{:.1f}") -> str:
            return f"{show(y[k], form)} > {show(x[k], form)}"
        return [name, both_of("rate", "{:.0%}"), both_of("first"), both_of("each", "{:.2f}"), both_of("total"), both_of("turns")]

    head = ["old > new", "rate", "first", "s/step", "total", "turns"]
    tags_new, tags_old = groups(new, lambda r: r["tags"]), groups(old, lambda r: r["tags"])
    parts = [f"{len(both)} tasks in both runs.", table(head, [pair("ALL", new, old), *(pair(t, tags_new[t], tags_old.get(t, [])) for t in sorted(tags_new))])]
    by_new, by_old = groups(new, lambda r: [r["task"]]), groups(old, lambda r: [r["task"]])
    change = {t: (rate(by_new[t]) or 0) - (rate(by_old[t]) or 0) for t in both if rate(by_new[t]) is not None and rate(by_old[t]) is not None}
    for title, picked in (("WORSE", sorted((t for t in change if change[t] < 0), key=change.get)), ("BETTER", sorted((t for t in change if change[t] > 0), key=lambda t: -change[t]))):
        if picked:
            parts.append(table([title, *head[1:]], [pair(t, by_new[t], by_old[t]) for t in picked]))
    slower = sorted((t for t in both if (n := figures(by_new[t])["total"]) and (o := figures(by_old[t])["total"]) and n > o * 1.3 and n - o > 2))
    if slower:
        parts.append(table(["MUCH SLOWER", *head[1:]], [pair(t, by_new[t], by_old[t]) for t in slower]))
    worse = [r for r in new if r["verdict"] == "fail" and change.get(r["task"], 0) < 0]
    if worse:
        parts.append("Why the new run failed there\n" + reasons(worse))
    return "\n\n".join(parts)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("new", nargs="?", type=Path, metavar="RUN")
    ap.add_argument("old", nargs="?", type=Path, metavar="OLDER_RUN")
    ap.add_argument("--why", nargs="?", const="", metavar="TASK", help="the whole story of every failure, or of this task")
    a = ap.parse_args()
    if a.new is None:
        runs = sorted(p for p in RESULTS.glob("*/results.jsonl")) if RESULTS.is_dir() else []
        if not runs:
            raise SystemExit("there are no results yet; run bench/run.py")
        a.new = max(runs, key=lambda p: p.stat().st_mtime).parent
    if a.why is not None:
        print(stories(a.new, a.why))
    elif a.old:
        print(compare(read(a.new), read(a.old)))
    else:
        print(summary(read(a.new), (a.new if a.new.is_dir() else a.new.parent).resolve()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
