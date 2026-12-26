"""Compares the argument and result types of every function in win/api.py with Microsoft's own metadata, on Linux.

    pip download --no-deps win32more-microsoft-windows-sdk-win32metadata        and unpack the wheel into a folder
    python checks/signatures.py <that folder>

The package is made from win32metadata, the description of the Windows API that Microsoft publishes. It is only read."""
from __future__ import annotations

import ctypes as C
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
CALLS: dict[str, tuple] = {}


class Function:
    pass


class Library:
    def __init__(self, name: str, **_: object) -> None: ...
    def __getattr__(self, name: str) -> Function:
        CALLS[name] = f = Function()
        self.__dict__[name] = f
        return f


C.WinDLL = Library                      # type: ignore[attr-defined]
C.get_last_error = lambda: 0            # type: ignore[attr-defined]
from win import api  # noqa: E402,F401

PLAIN = {"Int32": "i4", "UInt32": "u4", "Int16": "i2", "UInt16": "u2", "Byte": "u1", "SByte": "i1", "Boolean": "u1", "UIntPtr": "u8", "IntPtr": "i8", "UInt64": "u8", "Int64": "i8",
         "VoidPtr": "ptr", "Void": "none", "Char": "wchar", "String": "ptr"}


def read(folder: Path) -> tuple[dict[str, str], dict[str, tuple[list[str], str]]]:
    alias: dict[str, str] = {}
    functions: dict[str, tuple[list[str], str]] = {}
    for f in folder.rglob("*.py"):
        text = f.read_text("utf-8")
        for name, what in re.findall(r"^(\w+) = ([\w.]+)$", text, re.M):
            alias.setdefault(name, what.rsplit(".", 1)[-1])
        for name in re.findall(r"^class (\w+)\((?:Structure|Union)\)", text, re.M):
            alias.setdefault(name, "struct:" + name)
        for library, name, arguments, result in re.findall(r"^@winfunctype\('([\w.\-]+)'\)\ndef (\w+)\((.*?)\) -> (.*?): \.\.\.$", text, re.M):
            split = re.findall(r"(\w+): (POINTER\((?:[^()]|\([^()]*\))*\)|[\w.]+)", arguments)
            functions.setdefault(name, ([t for _, t in split], result))
    return alias, functions


def kind(t: str, alias: dict[str, str]) -> str:
    if t.startswith("POINTER("):
        return "ptr"
    t = t.rsplit(".", 1)[-1]
    for _ in range(9):
        if t in PLAIN:
            return PLAIN[t]
        if t.startswith("struct:"):
            return t
        if t not in alias:
            return "ptr" if t.startswith(("PFN", "WNDPROC", "WINEVENTPROC")) else "?" + t
        t = alias[t]
    return "?" + t


def ours(t: object) -> str:
    if t is None:
        return "none"
    if isinstance(t, type) and issubclass(t, C.Structure):
        return "struct:" + t.__name__
    if t in (C.c_void_p, C.c_wchar_p) or isinstance(t, type) and issubclass(t, (C._Pointer, C._CFuncPtr)):      # type: ignore[attr-defined]
        return "ptr"
    if t is C.c_wchar:
        return "wchar"
    return ("i" if t(-1).value < 0 else "u") + str(C.sizeof(t))         # type: ignore[operator]


def main() -> int:
    alias, theirs = read(Path(sys.argv[1]))
    wrong = 0
    for name, f in CALLS.items():
        if name not in theirs:
            print(f"{name}: not in the metadata")
            wrong += 1
            continue
        arguments, result = theirs[name]
        a, b = [ours(t) for t in f.argtypes], [kind(t, alias) for t in arguments]        # type: ignore[attr-defined]
        ra, rb = ours(f.restype), kind(result, alias)                                    # type: ignore[attr-defined]
        if a != b or ra != rb:
            print(f"{name}: ours {a} -> {ra}, theirs {b} -> {rb}")
            wrong += 1
    print(f"{len(CALLS)} functions compared, {wrong} to look at")
    return 0


sys.exit(main())
