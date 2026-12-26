"""Does every system bring along all that khubin/ui/system.py asks for, with the same names in the same order? Read from the
source, so that the files of a Mac and of Windows are looked at on every computer, although nobody could load them here."""
import ast
import inspect
from pathlib import Path

import pytest

import khubin.ui
from khubin.ui import system as contract

UI = Path(khubin.ui.__file__).parent
PARTS = ("Kit", "View", "BarHost", "GlassHost", "PanelHost", "Keys")
FOLDERS = {"pretend": [Path(__file__).with_name("pretend.py")], **{name: sorted((UI / name).glob("*.py")) for name in contract.FOLDERS.values()}}


def asked(part: str) -> tuple[dict[str, list[str]], set[str]]:
    """{method: its parameters}, and the values that have to be there."""
    protocol = getattr(contract, part)
    methods = {name: list(inspect.signature(f).parameters) for name, f in vars(protocol).items()
               if inspect.isfunction(f) and (name == "__init__" or not name.startswith("_"))}
    return methods, set(inspect.get_annotations(protocol))


def brought(files: list[Path]) -> dict[str, ast.ClassDef]:
    return {node.name: node for f in files for node in ast.walk(ast.parse(f.read_text("utf-8"))) if isinstance(node, ast.ClassDef)}


def whole(name: str, classes: dict[str, ast.ClassDef]) -> tuple[dict[str, ast.arguments], set[str]]:
    """Methods and values of a class, with those that it has from another class of the same folder."""
    methods, values, node = {}, set(), classes[name]
    for base in node.bases:
        if isinstance(base, ast.Name) and base.id in classes:
            more, others = whole(base.id, classes)
            methods, values = {**methods, **more}, values | others
    for part in node.body:
        if isinstance(part, ast.FunctionDef):
            methods[part.name] = part.args
            stored = [n for n in ast.walk(part) if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Store)]
            values |= {n.attr for n in stored if isinstance(n.value, ast.Name) and n.value.id == "self"}
        else:
            values |= {n.id for n in ast.walk(part) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    return methods, values


@pytest.mark.parametrize("part", PARTS)
@pytest.mark.parametrize("name", FOLDERS)
def test_a_system_brings_along_everything_under_the_same_names(name, part):
    if not FOLDERS[name]:
        pytest.skip(f"khubin/ui/{name} is not there yet")
    classes = brought(FOLDERS[name])
    assert part in classes, f"{name} has no {part}"
    methods, values = whole(part, classes)
    wanted, facts = asked(part)
    for method, parameters in wanted.items():
        assert method in methods, f"{name}.{part} has no {method}()"
        a = methods[method]
        has = [p.arg for p in [*a.posonlyargs, *a.args, *a.kwonlyargs]]
        assert has[:len(parameters)] == parameters, f"{name}.{part}.{method}({', '.join(has)}) should be ({', '.join(parameters)})"
        optional = len(a.defaults) + sum(d is not None for d in a.kw_defaults)
        assert len(has) - len(parameters) <= optional, f"{name}.{part}.{method} wants more than it is given"
    assert facts <= values | set(methods), f"{name}.{part} has no {', '.join(sorted(facts - values))}"


def test_the_contract_and_this_test_speak_of_the_same_parts():
    assert set(inspect.get_annotations(contract.System)) == set(PARTS)


def test_the_shared_part_knows_no_system():
    """No toolkit, and no question on which system it runs, except where the folder is chosen."""
    toolkits = {"gi", "ctypes", "objc", "AppKit", "Foundation", "WebKit", "Quartz", "comtypes", "win32api", "winrt", "platform"}
    for f in UI.glob("*.py"):
        text = f.read_text("utf-8")
        nodes = [n for n in ast.walk(ast.parse(text)) if isinstance(n, (ast.Import, ast.ImportFrom)) and not getattr(n, "level", 0)]
        loaded = {(a.name if isinstance(n, ast.Import) else n.module).split(".")[0] for n in nodes for a in n.names}
        assert not loaded & toolkits, f.name
        assert f.name == "system.py" or "sys.platform" not in text, f.name


def test_an_unknown_system_is_refused():
    with pytest.raises(RuntimeError, match="there is no ui for plan9"):
        contract.load("plan9")
