"""a11y_choose.py against the original on thousands of random windows: python3 -B same_as_linux.py <folder that holds the package tandem>.
Needs the D-Bus and GTK packages of Ubuntu, because the original cannot be read without them; that is why it is split."""
import ast
import random
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent.parent), sys.argv[1]]
import a11y_choose as new                                   # noqa: E402
from tandem.driver import a11y_items as old, a11y_roles     # noqa: E402

R, S = a11y_roles.R, a11y_roles.S
NAMES = ["", "Send", "ส่ง", "Password:", "Show password", "PIN", "Search passwords", "Inbox (3) - me - 212 MB", "Star", "รหัสผ่าน", "x" * 90, "OK OK"]
ROLES = [R.ENTRY, R.BUTTON, R.TAB, R.LINK, R.ROW, R.CELL, R.COMBO_BOX, R.TOGGLE, R.CHECK_BOX, R.PASSWORD, R.TERMINAL, R.MENU_ITEM, R.DOCUMENT, R.COLUMN_HEADER]


def window(m, r):
    items = []
    for n in range(r.randrange(1, 90)):
        role, name = r.choice(ROLES), r.choice(NAMES)
        i = m.Item(("app", str(r.randrange(60))), role, r.getrandbits(44), m.called(role, name), (r.randrange(1900), r.randrange(1000), r.randrange(1, 400), r.randrange(1, 60)),
                   page=object() if n % 3 else None, popup=r.random() < .1)
        i.text = r.choice([None, "", "text"])
        items.append(i)
    return items


def result(m, seed):
    r = random.Random(seed)
    items = m.merge(window(m, r))
    boxes = [(r.randrange(1500), r.randrange(800), 300, 200) for _ in range(2)]
    m.find_secrets(items, r.random() < .5)
    return [m.as_element(i) for i in m.choose(m.uncovered(items, boxes[:1], boxes[1:]), 60)], [m.sounds_secret(i.role, i.name) for i in items]


for seed in range(4000):
    assert result(old, seed) == result(new, seed), seed


def bodies(path):
    return {n.name: ast.dump(n) for n in ast.parse(Path(path).read_text()).body if isinstance(n, (ast.FunctionDef, ast.ClassDef))}


a, b = bodies(old.__file__), bodies(new.__file__)
same = [n for n in b if n in a]
assert all(a[n] == b[n] for n in same)
print(f"4000 random windows give the same list; {len(same)} functions and classes are the same word for word: {', '.join(same)}")
