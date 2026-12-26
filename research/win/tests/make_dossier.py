"""Puts the list of sources and the complete files into the dossier, so that both are what has been tested: python3 -I make_dossier.py <dossier.md>"""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from check_sources import SOURCES           # noqa: E402

FILES = ("com.py", "winapi.py", "windows_win.py", "uia.py", "uia_tree.py", "uia_worker.py", "programs_win.py", "apps_win.py", "terminals_win.py", "commands_win.py", "toast_win.py",
         "login_win.py", "first_run.py", "tests/make_shared.py", "tests/check_tables.py")
dossier = Path(sys.argv[1])
text = dossier.read_text("utf-8")
used = set(re.findall(r"\[([a-z0-9]+(?:-[a-z0-9]+)*)\]", text.split("## 6. Sources")[0]))
names = {n for n, _, _ in SOURCES}
assert used <= names, f"no source for {used - names}"
print("in the list but not named in the text:", sorted(names - used))
table = "\n".join(["| Name | Address |", "|---|---|", *(f"| {n} | {u} |" for n, u, _ in SOURCES)])
text = re.sub(r"<!-- sources -->.*?<!-- /sources -->", lambda m: f"<!-- sources -->\n{table}\n<!-- /sources -->", text, flags=re.S)
listing = [f"### {f}\n\n```python\n{(HERE.parent / f).read_text('utf-8').rstrip()}\n```" for f in FILES]
rest = """Not printed here, because they are made from the project's own files by `tests/make_shared.py`: `a11y_choose.py`, `a11y_roles.py`, `apps_names.py`,
`apps_address.py`. The tests themselves are only in the folder."""
text = text.split("<!-- listings -->")[0] + "<!-- listings -->\n" + "\n\n".join([rest, *listing]) + "\n"
dossier.write_text(text, "utf-8")
print(len(text.splitlines()), "lines")
