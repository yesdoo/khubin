#!/usr/bin/env python3
"""Is everything ready to be read and downloaded by strangers? Run it before every release; it needs nothing but Python.

    python tools/check_release.py                       the pages, the forms, and the promises of PRIVACY.md
    python tools/check_release.py --files dist/         also: is every file there that README.md offers for download?
    python tools/check_release.py --packages            also: the licences of the packages in this Python

It says what is wrong and ends with 1, or says nothing and ends with 0.
"""
from __future__ import annotations

import importlib.metadata
import re
import sys
import unicodedata
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
UNFINISHED = re.compile(r"\bOWNER\b|\bCONTACT\b|<!-- CHECK|\bTODO\b|\bFIXME\b|there is nothing to download yet|ยังไม่มีให้ดาวน์โหลด")
LINK = re.compile(r"(?<!\\)\]\(([^()\s]+(?:\([^()]*\))?)\)")
DOWNLOAD = re.compile(r"/releases/latest/download/([\w.-]+)")
FREE = re.compile(r"\b(?:0BSD|Apache|BSD|CC0|HPND|ISC|MIT|MIT-0|MIT-CMU|MPL-2\.0|PSF|Python Software Foundation|Unlicense|Zlib|ZPL)\b", re.I)
NOT_FREE_ENOUGH = re.compile(r"\b(?:A?GPL|SSPL|BUSL|CC-BY-NC)\b(?!.*exception)", re.I)
# What PRIVACY.md promises, and the line of code that keeps it: a program that has the first has to have the second. "file": in the same
# file, "program": anywhere.
PROMISES = ((r"\bimport onnxruntime\b", "program", r"ORT_DISABLE_TELEMETRY", "without it ONNX Runtime reports usage to Microsoft (Linux, macOS)"),
            (r"\bimport onnxruntime\b", "program", r"disable_telemetry_events", "without it ONNX Runtime reports usage to Microsoft (Windows)"),
            (r"api\.openai\.com", "file", r"""["']store["']: False""", "without it OpenAI keeps every picture of the screen for 30 days"),
            (r"generativelanguage\.googleapis\.com", "file", r"""["']store["']: False""", "without it Google keeps every picture in the project of the person for 55 days"),
            (r"claude_agent_sdk", "file", r"no-session-persistence", "without it Claude Code writes every request to the disk"),
            (r"claude_agent_sdk", "file", r"CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC", "without it Claude Code sends usage data and error reports"))


def pages(root: Path) -> list[Path]:
    names = ("README*.md", "SECURITY.md", "PRIVACY.md", "CONTRIBUTING.md", "CODE_OF_CONDUCT.md", "THIRD_PARTY.md", "NOTICE", "docs/*.md", "packaging/notes.md", ".github/**/*.md", ".github/**/*.yml", "site/*.*")
    return sorted({p for n in names for p in root.glob(n) if p.is_file() and p.suffix not in (".png", ".gif", ".webp", ".mp4", ".woff2")})


def slug(heading: str) -> str:
    """The anchor that GitHub gives to a heading."""
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading).strip().lower()
    return "".join(c for c in text if c in "-_ " or unicodedata.category(c)[0] in "LMN").replace(" ", "-")


def headings(page: Path) -> list[str]:
    text = re.sub(r"^```.*?^```", "", page.read_text("utf-8"), flags=re.M | re.S)
    return re.findall(r"^#{1,6} +(.+?) *$", text, re.M)


def unfinished(root: Path) -> list[str]:
    return [f"{p.relative_to(root)}:{n}: still to be filled in: {m[0].strip()}" for p in pages(root)
            for n, line in enumerate(p.read_text("utf-8").splitlines(), 1) for m in UNFINISHED.finditer(line)]


def broken_links(root: Path) -> list[str]:
    out = []
    for p in (x for x in pages(root) if x.suffix == ".md"):
        for link in LINK.findall(p.read_text("utf-8")):
            if re.match(r"[a-z]+:", link):
                continue                                        # an address; whether it answers is for somebody with a browser
            path, _, anchor = unquote(link).partition("#")
            target = (p.parent / path).resolve() if path else p
            if not target.exists():
                out.append(f"{p.relative_to(root)}: {link} is not there")
            elif anchor and target.suffix == ".md" and anchor not in map(slug, headings(target)):
                out.append(f"{p.relative_to(root)}: {link}: no such heading")
    return out


def site(root: Path) -> list[str]:
    """What the download page shows has to lie beside it."""
    text = "".join(p.read_text("utf-8") for p in root.glob("site/*") if p.suffix in (".html", ".js"))
    return [f"site: {n} is not there" for n in sorted(set(re.findall(r"""["']([\w.-]+\.(?:gif|jpg|png|mp4|webm|css|js))["']""", text))) if not (root / "site" / n).is_file()]


def two_languages(root: Path) -> list[str]:
    """The two front pages have the same parts and offer the same files."""
    en, th = root / "README.md", root / "README.th.md"
    if not (en.is_file() and th.is_file()):
        return ["README.md and README.th.md have to be there both"]
    out = []
    if len(headings(en)) != len(headings(th)):
        out.append(f"README.md has {len(headings(en))} headings, README.th.md {len(headings(th))}")
    a, b = (sorted(DOWNLOAD.findall(p.read_text("utf-8"))) for p in (en, th))
    if a != b or not a:
        out.append(f"the downloads differ: {a} and {b}")
    return out


def notes(root: Path) -> list[str]:
    """What stands on the page of the release is about this version, and not still about the one before."""
    version = re.search(r'^__version__ = "(.+)"$', (root / "khubin/__init__.py").read_text("utf-8"), re.M)[1]
    page = root / "packaging/notes.md"
    return [] if page.is_file() and page.read_text("utf-8").count(f"({version})") == 2 else [f"packaging/notes.md does not say in both languages what ({version}) brings"]


def forms(root: Path) -> list[str]:
    """What khubin/report.py fills in has to be in the form, and nobody may be led to publish a picture of their screen."""
    out = []
    form = root / ".github/ISSUE_TEMPLATE/problem.yml"
    text = form.read_text("utf-8") if form.is_file() else ""
    parts = re.split(r"^  - type: ", text, flags=re.M)[1:]
    for name in ("system", "report"):
        if not any(re.search(rf"^    id: {name}$", p, re.M) for p in parts):
            out.append(f"problem.yml has no field {name}, which the report of the program needs")
    if not any(re.search(r"^    id: report$", p, re.M) and re.search(r"^      render: ", p, re.M) for p in parts):
        out.append("problem.yml: without `render` people can drop a picture into the field for the report")
    for p in (root / ".github").rglob("*.yml"):
        if re.search(r"type: upload\b", p.read_text("utf-8")):
            out.append(f"{p.relative_to(root)} asks for a file: a picture of a screen shows more than people think")
    return out


def promises(root: Path) -> list[str]:
    code = {p: p.read_text("utf-8") for p in sorted((root / "khubin").rglob("*.py"))}
    out = []
    for has, where, needs, why in PROMISES:
        for p, text in code.items():
            if re.search(has, text) and not any(re.search(needs, t) for t in ([text] if where == "file" else code.values())):
                out.append(f"{p.relative_to(root)}: {needs} is not there; {why}")
    return out


def files(root: Path, dist: Path) -> list[str]:
    offered = set(DOWNLOAD.findall((root / "README.md").read_text("utf-8")))
    return [f"README.md offers {n}, which is not in {dist}" for n in sorted(offered) if not (dist / n).is_file()]


def packages() -> list[str]:
    out = []
    for d in importlib.metadata.distributions():
        if not str(Path(d.locate_file("")).resolve()).startswith(str(Path(sys.prefix).resolve())):
            continue                                            # it belongs to the system and is not handed out by us
        m = d.metadata
        said = " / ".join(filter(None, [m.get("License-Expression"), *(c.rpartition(" :: ")[2] for c in m.get_all("Classifier") or [] if c.startswith("License ::")),
                                        (m.get("License") or "").split("\n")[0][:80]]))
        if not FREE.search(said) or NOT_FREE_ENOUGH.search(said):
            out.append(f"{m['Name']} {d.version}: {said or 'says nothing about its licence'}")
    return sorted(set(out))


def main(argv: list[str]) -> int:
    wrong = unfinished(ROOT) + broken_links(ROOT) + site(ROOT) + two_languages(ROOT) + notes(ROOT) + forms(ROOT) + promises(ROOT)
    if "--files" in argv:
        wrong += files(ROOT, Path(argv[argv.index("--files") + 1]))
    if "--packages" in argv:
        wrong += packages()
    print("\n".join(wrong), end="\n" if wrong else "")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
