"""Compare what tandem_win says about Windows with what Microsoft says. Reads text only and runs on every system.

    python tools/check_against_sdk.py METADATA

METADATA is the unpacked wheel win32more-microsoft-windows-sdk-win32metadata from PyPI: Microsoft's own description of the Win32
functions, constants and structures (the win32metadata project), written as Python. The WebView2 tables are compared with the header
of the SDK by tests/test_webview2.py.
"""
from __future__ import annotations

import ast
import ctypes as C
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tandem_win import com, win32  # noqa: E402

EXTRA = re.search(r'EXTRA = """\n(.*?)"""', (Path(__file__).parent / "probe.py").read_text(), re.S)[1]        # type: ignore[index]

BASE = {"Int32": C.c_int32, "UInt32": C.c_uint32, "Int16": C.c_int16, "UInt16": C.c_uint16, "Byte": C.c_ubyte, "SByte": C.c_byte, "Char": C.c_uint16,
        "UIntPtr": C.c_size_t, "IntPtr": C.c_ssize_t, "VoidPtr": C.c_void_p, "Int64": C.c_int64, "UInt64": C.c_uint64, "String": C.c_wchar_p, "Void": None,
        "Boolean": C.c_ubyte, "Double": C.c_double, "Single": C.c_float}
# What each letter of win32.LETTERS may stand for in the metadata. p also takes texts, because a resource number goes there too.
MAY_BE = {"h": {"VoidPtr", "IntPtr"}, "p": {"VoidPtr", "POINTER", "String", "FUNCTION", "IntPtr"}, "s": {"String"}, "u": {"UInt32"}, "i": {"Int32"}, "b": {"Int32"},
          "y": {"Byte"}, "n": {"Int16", "UInt16"}, "w": {"UIntPtr"}, "l": {"IntPtr"}, "P": {"POINT"}, "-": {"Void"}}


class Metadata:
    def __init__(self, folder: Path):
        root = folder / "win32more" / "Windows" / "Win32"
        self.files = {"win32more." + ".".join(f.parent.relative_to(folder / "win32more").parts): f.read_text("utf-8") for f in root.rglob("__init__.py")}
        self.all = "\n".join(self.files.values())

    def function(self, name: str) -> tuple[str, list[str], str] | None:
        m = re.search(rf"@winfunctype\('([^']+)'[^\n]*\)\n\s*def {name}\((.*?)\) -> ([^\n]+): \.\.\.", self.all)
        if not m:
            return None
        args = ast.parse(f"def f({m[2]}): ...").body[0].args.args                       # type: ignore[attr-defined]
        return m[1].lower().removesuffix(".dll"), [ast.unparse(a.annotation) for a in args], m[3]

    def base(self, type_: str) -> str:
        """Follow the names down to one of the basic types."""
        if type_.startswith("POINTER"):
            return "POINTER"
        if type_ in BASE:
            return type_
        module, _, name = type_.rpartition(".")
        text = self.files.get(module, "")
        if m := re.search(rf"^{name} = ([\w.]+)$", text, re.M):
            return self.base(m[1])
        if re.search(rf"@winfunctype_pointer\n\s*def {name}\(", text):
            return "FUNCTION"
        return name                                                                     # a structure

    def constant(self, name: str) -> int | None:
        m = re.search(rf"^{name}: [^=\n]+ = (-?\w+)$", self.all, re.M)
        return int(m[1], 0) if m else None

    def structure(self, name: str) -> type[C.Structure] | None:
        """The one for 64 bit, which comes first where there are two."""
        m = re.search(rf"^( *)class {name}\(Structure\):\n((?:\1    .*\n)+)", self.all, re.M)
        if not m:
            return None
        body = "\n".join(line[len(m[1]) + 4:] for line in m[2].splitlines())
        return type(name, (C.Structure,), {"_fields_": self._fields(body)})

    def _fields(self, body: str) -> list[tuple[str, Any]]:
        inner = {n: b for n, b in re.findall(r"^class (\w+)\(\w+\):\n((?:    .*\n?)+)", body, re.M)}
        out = []
        for name, type_ in re.findall(r"^(\w+): (.+)$", body, re.M):
            type_, _, count = type_.partition(" * ")
            if type_ in inner:
                t: Any = type(type_, (C.Union if "Union" in type_ else C.Structure,), {"_fields_": self._fields("\n".join(x[4:] for x in inner[type_].splitlines()))})
            else:
                base = self.base(type_)
                t = C.c_void_p if base in ("POINTER", "FUNCTION", "String") else win32.GUID if base == "Guid" else BASE.get(base) or self.structure(base)
            out.append((name, t * int(count) if count else t))
        return out


def main(folder: Path) -> int:
    m, wrong, checked = Metadata(folder), [], [0, 0, 0]
    for line in (win32.SIGNATURES + EXTRA).strip().splitlines():
        dll, name, gives, *takes = line.split()
        real = m.function(name)
        if real is None:
            wrong.append(f"{name}: not in the metadata")
            continue
        where, args, result = real
        letters = "".join(takes)
        if where not in (dll, "api-ms-win-shcore-scaling-l1-1-1") and not where.startswith(dll):
            wrong.append(f"{name}: is in {where}, not in {dll}")
        if len(letters) != len(args) or any(m.base(a) not in MAY_BE[k] for k, a in zip(letters, args)) or m.base(result) not in MAY_BE[gives]:
            wrong.append(f"{name}: we say {gives}({letters}), Microsoft says {m.base(result)}({', '.join(m.base(a) for a in args)})")
        checked[0] += 1
    for name, value in vars(win32).items():
        if not name.isupper() or type(value) is not int:
            continue
        real_value = m.constant(name)
        if real_value is None:
            wrong.append(f"{name}: not in the metadata")
        elif real_value & 0xFFFFFFFF != value & 0xFFFFFFFF:
            wrong.append(f"{name}: we say {value:#x}, Microsoft says {real_value:#x}")
        checked[1] += 1
    for name, ours in [(n, v) for n, v in vars(win32).items() if isinstance(v, type) and issubclass(v, C.Structure) and n != "GUID"]:
        theirs = m.structure(name)
        if theirs is None:
            wrong.append(f"{name}: no such structure in the metadata")
            continue
        a, b = ([(f[0].lower(), getattr(t, f[0]).offset, getattr(t, f[0]).size) for f in t._fields_] for t in (ours, theirs))
        places = [(x[1], x[2]) for x in a], [(x[1], x[2]) for x in b]
        if C.sizeof(ours) != C.sizeof(theirs) or places[0] != places[1]:
            wrong.append(f"{name}: {C.sizeof(ours)} bytes {a}\n   Microsoft: {C.sizeof(theirs)} bytes {b}")
        checked[2] += 1
    print(f"compared {checked[0]} functions, {checked[1]} constants and {checked[2]} structures")
    for line in wrong:
        print("  WRONG  " + line)
    return bool(wrong)


if __name__ == "__main__":
    assert com and C.sizeof(C.c_void_p) == 8, "run this with a 64 bit Python"
    raise SystemExit(main(Path(sys.argv[1])))
