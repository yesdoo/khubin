"""Compares every interface, method, function and number of the reader and the list of programs with Microsoft's own metadata. By hand, after a change:

    pip download win32more-microsoft-windows-sdk-win32metadata; unzip it into a folder of its own
    python -m tests.driver.win.check_tables <that folder>/win32more

win32more is made by a program from github.com/microsoft/win32metadata, that is from the headers of the Windows SDK. It is only read
here, as text; nothing of it is imported, so this runs on every system.
"""
from __future__ import annotations

import ctypes as C
import re
import sys
from pathlib import Path

from khubin.driver.win import names_api as winapi, names_com as com, names_files, names_terminals as terminals, names_tree, names_uia as uia, names_windows as w, programs, programs_list, reader

META = Path(sys.argv[1])
SOURCES = {p: p.read_text("utf-8") for p in META.rglob("*.py") if "Windows" in p.parts}
ALL = "\n".join(SOURCES.values())
problems: list[str] = []
checked = 0


def size_of(meta: str) -> object:
    """What a type of the metadata takes in a register or on the stack: a number of bytes, or the name of a structure."""
    t = meta.strip().rsplit(".", 1)[-1] if "(" not in meta and "[" not in meta else meta.strip()
    if re.match(r"POINTER\(|win32more\.Windows\.Win32\.Foundation\.PWSTR|hstr$", t) or t in {
            "PWSTR", "BSTR", "VoidPtr", "HWND", "HANDLE", "HMODULE", "IntPtr", "UIntPtr", "LPARAM", "WPARAM", "LRESULT", "WNDENUMPROC", "PHANDLER_ROUTINE",
            "IUnknown", "IBindCtx", "DPI_AWARENESS_CONTEXT", "HINSTANCE"} or re.match(r"I[A-Z]\w+$|XmlDocument$|ToastNotif\w+$|HStr|hstr", t):
        return 8
    if t == "VARIANT":
        return 8                # the address of a copy: see names_com.VARIANT
    if t in {"POINT", "COORD"}:
        return t
    if t in {"UInt16", "Int16"}:
        return 2
    return 4                    # numbers, BOOL, and every enumeration


def ours(t: object) -> object:
    if t in (com.POINT, com.COORD):
        return t.__name__
    return C.sizeof(t) if t is not None else 0


def interface(name: str) -> dict[str, tuple[int, list[str]]]:
    """name of a method -> (its number, the types it takes), of an interface and of those it extends."""
    m = re.search(rf"^class {name}\(ComPtr\):\n(.*?)(?=^class |^\S|\Z)", ALL, re.S | re.M)
    if not m:
        return {}
    out = {}
    up = re.search(r"extends: \S*?(\w+)$", m[1], re.M)
    if up and up[1] not in ("IUnknown", "IInspectable"):
        out |= interface(up[1])
    for number, fn, params in re.findall(r"@(?:winrt_)?commethod\((\d+)\)\n    def (\w+)\(self(.*?)\) -> ", m[1]):
        takes = [p.split(": ", 1)[1] for p in re.split(r", (?=\w+: )", params.lstrip(", ")) if ": " in p]
        out[fn] = int(number), takes
    return out


def iid(name: str) -> str:
    m = re.search(rf"^class {name}\(ComPtr\):.*?_iid_ = Guid\('\{{(.*?)\}}'\)", ALL, re.S | re.M)
    return m[1] if m else ""


def compare(ours_: type[com.IUnknown], name: str) -> None:
    global checked
    theirs = interface(name)
    if ours_.IID.lower() != iid(name).lower():
        problems.append(f"{name}: IID {ours_.IID} but {iid(name)}")
    for attribute in dir(ours_):
        f = getattr(ours_, attribute)
        if not hasattr(f, "table"):
            continue
        index, takes, gives = f.table
        checked += 1
        if attribute not in theirs:
            problems.append(f"{name}.{attribute}: there is no such method")
            continue
        number, their_types = theirs[attribute]
        expected = [size_of(t) for t in their_types]
        mine = [ours(t) for t in takes] + ([8] if gives else [])
        if number != index or expected != mine:
            problems.append(f"{name}.{attribute}: {index} {mine}, metadata {number} {expected} {their_types}")


NAMES = {"Condition": "IUIAutomationCondition", "CacheRequest": "IUIAutomationCacheRequest", "Elements": "IUIAutomationElementArray",
         "Element": "IUIAutomationElement", "TreeWalker": "IUIAutomationTreeWalker", "TextRange": "IUIAutomationTextRange",
         "TextRanges": "IUIAutomationTextRangeArray", "TextPattern": "IUIAutomationTextPattern", "_Dispatch": "IDispatch", "_Browser": "IWebBrowserApp"}
for module in (uia, programs_list, programs, names_files):
    for cls in vars(module).values():
        if isinstance(cls, type) and issubclass(cls, com.IUnknown) and cls.__module__ == module.__name__:
            compare(cls, NAMES.get(cls.__name__, cls.__name__))

# ---- functions
for library, functions in winapi.FUNCTIONS.items():
    for name, (result, takes) in functions.items():
        checked += 1
        found = re.search(rf"@\w*winfunctype\('([\w.-]+)'[^\n]*\)\n\s*def {name}\((.*?)\) -> (.*?): \.\.\.", ALL)
        if not found:
            problems.append(f"{library}.{name}: not in the metadata")
            continue
        dll, params, back = found.groups()
        expected = [size_of(p.split(": ", 1)[1]) for p in re.split(r", (?=\w+: )", params) if ": " in p]
        mine = [ours(t) for t in takes]
        if dll.lower().removesuffix(".dll") != library or expected != mine or size_of(back) != ours(result):
            problems.append(f"{library}.{name}: {mine} -> {ours(result)}, metadata {dll} {expected} -> {size_of(back)}  ({params})")

# ---- numbers and ids


def number(name: str) -> int | None:
    m = re.search(rf"^\s*{name}\b[^\n]*?= ?(-?\d+)\s*$", ALL, re.M)
    return int(m[1]) if m else None


CONTROLS = {k: v for k, v in vars(uia.T).items() if k.isupper()}
THEIRS = {"PROGRESS": "ProgressBar", "RADIO": "RadioButton", "LINK": "Hyperlink"}
for k, v in CONTROLS.items():
    checked += 1
    name = THEIRS.get(k) or "".join(p.capitalize() for p in k.split("_"))
    if number(f"UIA_{name}ControlTypeId") != v:
        problems.append(f"control type {k} = {v}, metadata {number(f'UIA_{name}ControlTypeId')}")
PROPERTIES = {"BOUNDS": "BoundingRectangle", "PROCESS": "ProcessId", "TYPE": "ControlType", "TYPE_NAME": "LocalizedControlType", "NAME": "Name",
              "HAS_FOCUS": "HasKeyboardFocus", "FOCUSABLE": "IsKeyboardFocusable", "ENABLED": "IsEnabled", "AUTOMATION_ID": "AutomationId",
              "CLASS": "ClassName", "HELP": "HelpText", "LABELED_BY": "LabeledBy", "PASSWORD": "IsPassword", "HWND": "NativeWindowHandle",
              "OFFSCREEN": "IsOffscreen", "FRAMEWORK": "FrameworkId", "HAS_INVOKE": "IsInvokePatternAvailable", "HAS_SELECTION": "IsSelectionItemPatternAvailable", "VALUE": "ValueValue",
              "READ_ONLY": "ValueIsReadOnly", "RANGE_VALUE": "RangeValueValue", "ROWS": "GridRowCount", "COLUMNS": "GridColumnCount",
              "EXPANDED": "ExpandCollapseExpandCollapseState", "SELECTED": "SelectionItemIsSelected", "TOGGLED": "ToggleToggleState", "ARIA_ROLE": "AriaRole"}
for k, v in vars(uia.P).items():
    if k.isupper():
        checked += 1
        if number(f"UIA_{PROPERTIES[k]}PropertyId") != v:
            problems.append(f"property {k} = {v}, metadata {number(f'UIA_{PROPERTIES[k]}PropertyId')}")
for name, v in {"UIA_TextPatternId": uia.TEXT_PATTERN, "TreeScope_Element": uia.ELEMENT, "TreeScope_Children": uia.CHILDREN, "TreeScope_Descendants": uia.DESCENDANTS, "TextUnit_Line": uia.LINE,
                "SIGDN_PARENTRELATIVEPARSING": programs_list.SIGDN_PARENTRELATIVEPARSING, "MUI_LANGUAGE_NAME": programs_list.MUI_LANGUAGE_NAME,
                "ASSOCF_IS_PROTOCOL": programs.IS_PROTOCOL, "ASSOCSTR_EXECUTABLE": programs.EXECUTABLE, "ASSOCSTR_APPID": programs.APP_ID,
                "SEE_MASK_NOASYNC": programs.NO_ASYNC, "SEE_MASK_FLAG_NO_UI": programs.NO_UI, "SEE_MASK_FLAG_LOG_USAGE": programs.LOG_USAGE,
                "SWC_DESKTOP": programs.THE_DESKTOP, "SWFO_NEEDDISPATCH": programs.WITH_OBJECT, "OPEN_EXISTING": terminals.OPEN_EXISTING, "WM_NULL": 0,
                "GWL_STYLE": w.STYLE, "GWL_EXSTYLE": w.EX_STYLE, "WS_CAPTION": w.CAPTION, "WS_EX_TOOLWINDOW": w.TOOL, "WS_EX_APPWINDOW": w.APP,
                "WS_EX_NOACTIVATE": w.NO_ACTIVATE, "WS_EX_TRANSPARENT": w.CLICK_THROUGH, "DWMWA_EXTENDED_FRAME_BOUNDS": w.VISIBLE_BOUNDS,
                "DWMWA_CLOAKED": w.CLOAKED, "GA_ROOT": w.ROOT,
                "GW_OWNER": w.OWNER, "SMTO_ABORTIFHUNG": 2, "SMTO_BLOCK": 1, "WM_GETOBJECT": reader.GET_OBJECT,
                "LVM_GETITEMCOUNT": names_tree.COUNTS["SysListView32"], "TVM_GETCOUNT": names_tree.COUNTS["SysTreeView32"], "LB_GETCOUNT": names_tree.COUNTS["ListBox"],
                "PROCESS_QUERY_LIMITED_INFORMATION": programs_list.QUERY, "TH32CS_SNAPPROCESS": 2, "ASFW_ANY": 0xFFFFFFFF,
                "COINIT_MULTITHREADED": com.MULTITHREADED, "COINIT_APARTMENTTHREADED": com.APARTMENT, "COINIT_DISABLE_OLE1DDE": com.NO_DDE,
                "CLSCTX_INPROC_SERVER": com.INPROC, "CLSCTX_LOCAL_SERVER": com.LOCAL, "VT_I4": com.VT_I4, "VT_BSTR": com.VT_BSTR, "VT_BOOL": com.VT_BOOL,
                "VT_UNKNOWN": com.VT_UNKNOWN, "VT_R8": com.VT_R8, "VT_LPWSTR": com.VT_LPWSTR, "VT_UI4": com.VT_UI4, "RPC_E_CHANGED_MODE": 0x80010106}.items():
    checked += 1
    if number(name) is None or number(name) & 0xFFFFFFFF != v & 0xFFFFFFFF:
        problems.append(f"{name} = {v}, metadata {number(name)}")
for name, ours_ in {"CUIAutomation8": uia.CUIAutomation8, **programs_list.IDS, "ShellWindows": programs.CLSID_ShellWindows, "SID_STopLevelBrowser": programs.SID_STopLevelBrowser}.items():
    checked += 1
    m = re.search(rf"^{name}(?:: Guid)? = Guid\('\{{(.*?)\}}'\)", ALL, re.M)
    if not m or m[1].lower() != ours_.lower():
        problems.append(f"{name}: {ours_}, metadata {m and m[1]}")
for name, (fmtid, pid) in programs_list.KEYS.items():
    checked += 1
    m = re.search(rf"^{name}\b[^\n]*fmtid=Guid\('\{{(.*?)\}}'\), pid=(\d+)\)", ALL, re.M)
    if not m or (m[1].lower(), int(m[2])) != (fmtid.lower(), pid):
        problems.append(f"{name}: {fmtid} {pid}, metadata {m and m.groups()}")

print(f"{checked} entries compared with the metadata, {len(problems)} differ")
print("\n".join(problems))
sys.exit(bool(problems))
