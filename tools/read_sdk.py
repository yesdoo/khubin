"""Read the tables of functions out of Microsoft's WebView2.h, for tests/vtbl.json and for a look at an interface.

    python tools/read_sdk.py WebView2.h tests/vtbl.json [Interface ...]        (prints the named ones)

{interface: {"iid": ..., "base": ..., "methods": [[owner, name, returns, [arguments]], ...]}}, in the order of the table, which begins with
QueryInterface, AddRef and Release. The file gets only what tandem_win/webview2.py uses. After adding something there, run this again.
WebView2.h is in Microsoft's package Microsoft.Web.WebView2 on nuget.org, in build/native/include."""
import json
import re
import sys
import uuid
from pathlib import Path


def read(path: str) -> dict:
    lines = Path(path).read_text(encoding="utf-8-sig", errors="replace").splitlines()
    out: dict = {}
    # the ids stand in the C++ part: MIDL_INTERFACE("...") and on the next line "    Name : public Base"
    for i, line in enumerate(lines):
        m = re.match(r'\s*MIDL_INTERFACE\("([0-9A-Fa-f-]+)"\)', line)
        if m:
            n = re.match(r"\s*(\w+) : public (\w+)", lines[i + 1])
            out[n.group(1)] = {"iid": m.group(1), "base": n.group(2), "methods": []}
    i = 0
    while i < len(lines):
        m = re.match(r"\s*typedef struct (\w+)Vtbl\s*$", lines[i])
        if not m:
            i += 1
            continue
        name, body = m.group(1), []
        while "END_INTERFACE" not in lines[i]:
            body.append(lines[i])
            i += 1
        text = "\n".join(body)
        methods = []
        for part in text.split("DECLSPEC_XFGVIRT(")[1:]:
            owner = part[: part.index(",")].strip()
            head = part.index("*", part.index("STDMETHODCALLTYPE")) + 1
            method = part[head: part.index(")", head)].strip()
            returns = part[part.index(")") + 1: part.index("( STDMETHODCALLTYPE")].replace("/* [propget] */", "").replace("/* [propput] */", "").strip()
            args = part[part.index("(", part.index(")", head)) + 1: part.rindex(");")]
            args = re.sub(r"/\*.*?\*/", lambda c: "@" + ("out " if "out" in c.group(0) else "in ") if "in" in c.group(0) or "out" in c.group(0) else "", args)
            args = [" ".join(a.split()) for a in args.split(",")][1:]        # without This
            methods.append((owner, method, returns, args))
        out.setdefault(name, {"iid": None, "base": None})["methods"] = methods
    return out


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from tandem_win import com, webview2
    ours = {str(uuid.UUID(bytes_le=i.iid)) for i in com.INTERFACES.values()} | {iid for iid, _shape, _args in webview2.HANDLERS.values()}
    all_ = read(sys.argv[1])
    kept = {name: t for name, t in all_.items() if (t["iid"] or "").lower() in ours}
    Path(sys.argv[2]).write_text(json.dumps(kept, indent=1))
    print(f"{len(all_)} interfaces, {len(kept)} of them are ours")
    for name in sys.argv[3:]:
        t = all_[name]
        print(f"\n{name}  {{{t['iid']}}}  : {t['base']}  ({len(t['methods'])} entries)")
        for n, (owner, method, returns, args) in enumerate(t["methods"]):
            print(f"  {n:3} {method}({', '.join(args)}){'' if returns == 'HRESULT' else ' -> ' + returns}{'' if owner == name else '    <' + owner + '>'}")
