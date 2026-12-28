#!/usr/bin/env python3
"""Collects the terms of everything in a finished folder, and refuses what Khubin may not pass on.

    python packaging/licences.py FOLDER --out FOLDER/licences [--platform mac|windows]

Run it on the folder that goes into the installer, after everything else has been put in or taken out. It ends with 1, and says why,
when something is in there that would change the terms of the whole download (GPL), that may not be passed on at all, or that
comes without its licence. packaging/licences/ holds the texts that no package brings along, and parts.json, which says for whom."""
from __future__ import annotations

import argparse
import email
import json
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent / "licences"

# File names that must not be in a download of ours, and why.
REFUSED = (
    (r"(^|/)(lib)?x26[45][-.\d]", "x264 and x265 are under the GPL: with them the whole download would be"),
    (r"(^|/)(lib)?avcodec[-.\d]", "FFmpeg as PyAV brings it cannot do without x264 and x265 (GPL), although it calls itself LGPL"),
    (r"asio[^/]*\.dll$", "built with Steinberg's ASIO SDK: GPL 3, or a contract with Steinberg"),
    (r"^(?!.*\.dist-info/)(.*/)?adodbapi/", "part of pywin32 that nobody needs, under the LGPL"),
    (r"(^|/)_bundled/claude(\.exe)?$", "the program Claude Code is Anthropic's, not open source, and not for us to pass on"),
    (r"(^|/)(avicap32|msvfw32)[-.]", "belongs to Windows; the ARM64 package of PyAV has it by mistake"),
    (r"(^|/)lib(gdbm|readline|db)[-.\d]", "under the GPL, or Berkeley DB under a licence like it"),
    (r"(^|/)(encoder|decoder_joint|silero_vad|find|read|quick)[^/]*\.onnx$|\.nemo$", "the models are fetched from their makers, not passed on"),
)
FINE = {"MIT", "MIT-0", "MIT-CMU", "BSD-2-CLAUSE", "BSD-3-CLAUSE", "APACHE-2.0", "PSF-2.0", "PYTHON-2.0", "ISC", "0BSD", "ZLIB", "CC0-1.0", "UNICODE-3.0", "HPND"}
# Packages that say it in their own words
SAID = {"apache 2.0": "Apache-2.0", "mit license": "MIT", "psf": "PSF-2.0", "bsd 3-clause": "BSD-3-Clause", "apache license 2.0": "Apache-2.0"}
TEXTS = ("LICEN", "COPYING", "NOTICE", "AUTHORS", "THIRDPARTY", "THIRD-PARTY")


def terms(meta: email.message.Message) -> str:
    said = (meta["License-Expression"] or (meta["License"] or "").split("\n")[0]).strip()
    if not said:
        said = next((c.rpartition(" :: ")[2] for c in meta.get_all("Classifier", []) if c.startswith("License ::")), "")
    return SAID.get(said.lower(), said)


def fine(expression: str) -> bool:
    """All that is joined by AND has to be fine; of what is joined by OR, one."""
    any_of = [re.sub(r"[()]", "", part) for part in re.split(r"\sOR\s", expression)]
    return any(all(t.strip().upper() in FINE for t in re.split(r"\sAND\s", part)) for part in any_of)


def texts(info: Path) -> list[Path]:
    """Licence files in the package's own notes, or beside its code (ONNX Runtime)."""
    is_text = lambda p: p.is_file() and p.suffix not in (".py", ".pyc", ".json") and p.name.upper().startswith(TEXTS)
    found = [p for p in sorted(info.rglob("*")) if is_text(p)]
    beside = info.parent / info.name.split("-")[0]
    return found + ([p for p in sorted(beside.glob("*")) if is_text(p)] if beside.is_dir() else [])


def main() -> int:
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    a.add_argument("folder", type=Path)
    a.add_argument("--out", type=Path, required=True)
    a.add_argument("--platform", choices=("mac", "windows"), required=True)
    o = a.parse_args()
    parts = json.loads((HERE / "parts.json").read_text("utf-8"))
    bad, rows = [], []
    shutil.rmtree(o.out, ignore_errors=True)
    o.out.mkdir(parents=True)
    for p in sorted(o.folder.rglob("*")):
        name = p.relative_to(o.folder).as_posix()
        bad += [f"{name}: {why}" for pattern, why in REFUSED if re.search(pattern, name, re.I)]
    for info in sorted(o.folder.rglob("*.dist-info"), key=lambda p: p.name.lower()):
        meta = email.message_from_string((info / "METADATA").read_text("utf-8", "replace"))
        name, said = meta["Name"], terms(meta)
        extra = parts["packages"].get(name.lower(), {})
        if not (fine(said) or extra.get("terms") == said):
            bad.append(f"{name} {meta['Version']}: nobody has looked at its terms yet ({said or 'it states none'})")
        found = texts(info) or [HERE / f for f in extra.get("texts", [])] or ([HERE / "pyobjc.txt"] if name.lower().startswith("pyobjc-") else [])
        if not found:
            bad.append(f"{name} {meta['Version']}: comes without the text of its licence; put it into {HERE}")
            continue
        (o.out / f"{name}-{meta['Version']}.txt").write_text("\n\n".join(f"==== {p.name} ====\n\n{p.read_text('utf-8', 'replace')}" for p in found), "utf-8")
        rows.append((name, meta["Version"], said, extra.get("site") or meta["Home-page"] or next((u.split(",")[1].strip() for u in meta.get_all("Project-URL", [])), f"https://pypi.org/project/{name}")))
    for part in parts[o.platform] + parts["everywhere"]:
        for f in part["texts"]:
            if not (HERE / f).is_file():
                bad.append(f"{part['name']}: {f} is missing in {HERE}")
                continue
            shutil.copy2(HERE / f, o.out / f)
        rows.append((part["name"], part.get("version", ""), part["terms"], part["site"]))
    shutil.copy2(HERE.parent.parent / "NOTICE", o.out / "NOTICE.txt")
    wide = [max(len(r[i]) for r in rows) for i in range(3)]
    (o.out / "OVERVIEW.txt").write_text("Everything by others in this download. The full terms lie beside this file.\n\n" + "\n".join(
        "  ".join((r[0].ljust(wide[0]), r[1].ljust(wide[1]), r[2].ljust(wide[2]), r[3])) for r in rows) + "\n", "utf-8")
    print(f"{len(rows)} parts, texts in {o.out}")
    for b in bad:
        print("REFUSED", b, file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
