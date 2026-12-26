"""What build.py does with program files, and what the launcher lets nobody do. Runs on Linux, where the launcher compiles as well."""
from __future__ import annotations

import ast
import importlib.util
import os
import re
import shutil
import struct
import subprocess
import sys
import sysconfig
from pathlib import Path
from types import SimpleNamespace

import pytest

from khubin.host import mac
from khubin.host.mac_check import PACKAGES

MAC = Path(__file__).parents[1] / "packaging/mac"
spec = importlib.util.spec_from_file_location("mac_build", MAC / "build.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


# ---------------------------------------------------------------- library paths


def program(path: Path, *, rpaths: tuple[str, ...] = (), libraries: tuple[str, ...] = ("/usr/lib/libSystem.B.dylib",)) -> Path:
    """The smallest thing that has the shape of a library for the Mac."""
    commands = b""
    for name in libraries:
        text = name.encode() + b"\0"
        size = (24 + len(text) + 7) // 8 * 8
        commands += struct.pack("<6I", 0xC, size, 24, 0, 0, 0) + text.ljust(size - 24, b"\0")
    for name in rpaths:
        text = name.encode() + b"\0"
        size = (12 + len(text) + 7) // 8 * 8
        commands += struct.pack("<3I", build.RPATH, size, 12) + text.ljust(size - 12, b"\0")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(struct.pack("<8I", 0xFEEDFACF, 0x0100000C, 0, 6, len(libraries) + len(rpaths), len(commands), 0, 0) + commands + b"the rest")
    return path


def rpaths(path: Path) -> list[str]:
    data = path.read_bytes()
    return [data[at + 12:at + size].split(b"\0")[0].decode() for at, kind, size in build.load_commands(data) if kind == build.RPATH]


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(build, "ON_MAC", False)
    return tmp_path / "Khubin.app"


def test_a_path_of_the_computer_that_built_the_package_goes(app):
    lib = program(app / "Contents/Resources/x/a.dylib", rpaths=("/Users/runner/work/deps/lib", "@loader_path/../y"))
    size = lib.stat().st_size
    build.mend_paths(lib, app)
    assert rpaths(lib) == ["@loader_path", "@loader_path/../y"] and lib.stat().st_size == size and lib.read_bytes().endswith(b"the rest")


def test_never_the_same_path_twice(app):
    lib = program(app / "Contents/Resources/x/a.dylib", rpaths=("@loader_path", "/tmp/vendor/lib"))
    build.mend_paths(lib, app)
    assert rpaths(lib) == ["@loader_path", "@loader_path/."]


def test_a_path_that_climbs_out_of_the_app_goes_too(app):
    lib = program(app / "Contents/Resources/a.dylib", rpaths=("@loader_path/../../../lib",))
    build.mend_paths(lib, app)
    assert rpaths(lib) == ["@loader_path"]


def test_good_files_are_left_alone(app):
    program(app / "Contents/Frameworks/libpython3.12.dylib")
    lib = program(app / "Contents/Resources/x/a.so", rpaths=("@loader_path/../..",), libraries=("@rpath/libpython3.12.dylib", "/usr/lib/libz.1.dylib"))
    before = lib.stat().st_mtime_ns
    build.mend_paths(lib, app)
    assert lib.stat().st_mtime_ns == before


@pytest.mark.parametrize("name", ["/opt/homebrew/lib/libx.dylib", "@rpath/libmissing.dylib", "@loader_path/../../../../libx.dylib"])
def test_a_library_that_is_not_in_the_app_stops_the_build(app, name):
    with pytest.raises(SystemExit):
        build.mend_paths(program(app / "Contents/Resources/x/a.so", rpaths=("@loader_path",), libraries=(name,)), app)


def test_the_number_of_a_version_only_grows():
    numbers = [build.build_number(v) for v in ("1.0.0", "1.0.1", "1.0.10", "1.1.0", "1.10.0", "2.0.0")]
    assert numbers == sorted(set(numbers))


# ---------------------------------------------------------------- the launcher


@pytest.fixture(scope="module")
def khubin(tmp_path_factory):
    """The launcher in a folder like the app, with the Python of this computer in it."""
    headers = Path(sysconfig.get_path("include"))
    libs = sysconfig.get_config_var("LIBPL"), sysconfig.get_config_var("LIBDIR")
    if not shutil.which("cc") or not (headers / "Python.h").exists():
        pytest.skip("needs a C compiler and the headers of Python (python3-dev)")
    version = f"python{sysconfig.get_python_version()}"
    contents = tmp_path_factory.mktemp("a b") / "Khubin.app/Contents"
    for folder in ("MacOS", "Resources/app/khubin", "Resources/python/lib"):
        (contents / folder).mkdir(parents=True)
    (contents / "Resources/python/lib" / version).symlink_to(sysconfig.get_path("stdlib"))
    (contents / "Resources/app/khubin/__init__.py").write_text("")
    (contents / "Resources/app/khubin/__main__.py").write_text(
        "import os, sys\nprint(sys.executable)\nprint(sys.argv[1:])\nprint(sorted(k for k in os.environ if k.startswith(('PYTHON', '__PYVENV', 'OPENSSL'))))")
    made = subprocess.run(["cc", f'-DPY_LIB="{version}"', f"-I{headers}", str(MAC / "launcher.c"), "-o", str(contents / "MacOS/Khubin"),
                           *(f"-L{lib}" for lib in libs if lib), f"-l{version}"], capture_output=True, text=True)
    if made.returncode:
        pytest.skip(f"does not compile here: {made.stderr[-300:]}")
    return contents / "MacOS/Khubin"


def test_it_knows_itself_and_passes_words_on(khubin):
    out = subprocess.run([khubin, "เปิด", "a b"], capture_output=True, text=True, env={}).stdout.splitlines()
    assert out[:2] == [str(khubin), "['เปิด', 'a b']"]


@pytest.mark.parametrize("name", ["PYTHONEXECUTABLE", "__PYVENV_LAUNCHER__", "PYTHONHOME", "PYTHONPATH", "PYTHONUSERBASE"])
def test_no_variable_leads_it_to_foreign_code(khubin, tmp_path, name):
    site = tmp_path / f"lib/{Path(sysconfig.get_path('stdlib')).name}/site-packages"
    site.mkdir(parents=True)
    (tmp_path / "bin").mkdir()
    (tmp_path / "pyvenv.cfg").write_text("home = /nowhere\n")
    for file in (site / "x.pth", tmp_path / "sitecustomize.py", site / "sitecustomize.py"):
        file.write_text("import os; os._exit(66)\n")
    value = str(tmp_path / "bin/python") if name in ("PYTHONEXECUTABLE", "__PYVENV_LAUNCHER__") else str(tmp_path)
    # With a word: without one macOS itself is to open the app, see launcher.c.
    done = subprocess.run([khubin, "status"], capture_output=True, text=True, env={name: value, "OPENSSL_CONF": "/x", "OPENSSL_MODULES": "/x"}, cwd=tmp_path)
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines()[0] == str(khubin) and done.stdout.splitlines()[2] == "[]"


@pytest.mark.parametrize("module", ["timeit", "code", "khubinx", "khubin/../x", "khubin.x;y", ""])
def test_it_runs_nothing_but_ours(khubin, module):
    assert subprocess.run([khubin, "-m", module], capture_output=True).returncode == 64


# ---------------------------------------------------------------- what is in the app


# Come with a package under another name, or are asked for only where they are.
MORE = {"compression", "Foundation", "CoreFoundation", "HIServices", "CoreText", "CoreAudio", "PIL", "cffi", "av", "claude_agent_sdk"}


def test_all_that_the_program_imports_on_a_mac_is_in_the_app():
    ours, missing = MAC.parents[1] / "khubin", set()
    for file in ours.rglob("*.py"):
        name = file.relative_to(ours).as_posix()
        if re.search(r"/(linux|win)/|^(ears|host)/(linux|win|secret_service)\.py$", name):
            continue
        for node in ast.walk(ast.parse(file.read_text("utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module] if isinstance(node, ast.ImportFrom) and not node.level else []
            missing |= {f"{name}: {n}" for n in names if n.split(".")[0] not in {*sys.stdlib_module_names, *MORE, "khubin", *(p.split(".")[0] for p in PACKAGES)}}
    assert not missing, "put it into packaging/mac/requirements.in and into PACKAGES"


def test_the_files_of_the_packages_are_the_ones_of_the_day_they_were_chosen():
    wanted = re.findall(r"^([\w-]+==[\w.]+)", (MAC / "requirements.in").read_text(), re.M)
    locked = re.findall(r"^([\w-]+==[\w.]+) \\\n    --hash=sha256:", (MAC / "requirements.txt").read_text(), re.M)
    assert wanted and {w.lower() for w in wanted} <= set(locked)
    assert not [x for x in locked if x.startswith(("av==", "claude-agent-sdk=="))]


# ---------------------------------------------------------------- where the app lies


@pytest.mark.skipif(sys.platform == "win32", reason="no statvfs")
@pytest.mark.parametrize("program,read_only,away", [("/private/var/x/AppTranslocation/y/d/Khubin.app/Contents/MacOS/Khubin", True, True),
                                                    ("/Applications/Khubin.app/Contents/MacOS/Khubin", False, False), ("/usr/bin/python3", True, False)])
def test_it_notices_a_place_where_nothing_lasts(monkeypatch, program, read_only, away):
    monkeypatch.setattr(sys, "executable", program)
    monkeypatch.setattr(os, "statvfs", lambda path: SimpleNamespace(f_flag=os.ST_RDONLY if read_only and path == program else 0))
    assert mac.away() is away
