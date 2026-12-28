#!/usr/bin/env python3
"""Puts Khubin.app together, unsigned. sign.sh signs it afterwards, in another job that no code of others runs in.

    python3 packaging/mac/build.py [--out dist]

Needs `uv` on the PATH, Python 3.12 or newer and, on a Mac, Xcode 26 or its command line tools. On Linux it does everything as well,
except that the icon for macOS 26 is left out and that the launcher needs `python -m ziglang` (pip install ziglang): enough to see
what is in the app and how large it is, not to run it.

    Khubin.app/Contents/
        Info.plist
        MacOS/Khubin                      launcher.c: the only program file in it
        Frameworks/libpython3.12.dylib
        Resources/app/khubin/             our own code and pages, as they are in the repository
        Resources/python/lib/python3.12/  the standard library, and in site-packages the packages of others
        Resources/licences/               their licences
        Resources/{en,th}.lproj/          what macOS says when it asks for the microphone

Everything stays below Contents/Resources, although much of it is program code: a folder with a dot in its name, like
python3.12, may not lie where macOS expects code, because it is then taken for a bundle and cannot be signed.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import plistlib
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ON_MAC = sys.platform == "darwin"

NAME = "Khubin"
BUNDLE_ID = "io.github.yesdoo.khubin"       # for ever: macOS keeps the permissions for this name and the certificate together
OLDEST_MACOS = "15.0"                       # onnxruntime needs 14; 15 is the oldest that GitHub still lets us test on
PY = "3.12"

# https://github.com/astral-sh/python-build-standalone/releases, and SHA256SUMS there. The newest 3.12 of 15 December 2026.
PYTHON_URL = ("https://github.com/astral-sh/python-build-standalone/releases/download/20261215/"
              "cpython-3.12.16%2B20261215-aarch64-apple-darwin-install_only_stripped.tar.gz")
PYTHON_SHA256 = "608715a9847420a9928bdf8d2fb8138b85fdd688880a5f957c25513160597255"

# What nobody needs in an app that builds nothing, tests nothing and has no Tk window.
NOT_FROM_PYTHON = ("test", "idlelib", "tkinter", "turtledemo", "turtle.py", "ensurepip", "lib2to3", "pydoc_data",
                   "config-3.12-darwin", "site-packages", "lib-dynload/_tkinter*", "lib-dynload/_test*", "lib-dynload/_xx*",
                   "lib-dynload/xx*")
NOT_FROM_PACKAGES = (
    # The Python module has the whole of onnxruntime linked into itself; the library beside it is for programs in C.
    "onnxruntime/capi/libonnxruntime.*.dylib",
    "onnxruntime/transformers", "onnxruntime/quantization", "onnxruntime/tools", "onnxruntime/datasets",
    "numpy/f2py", "numpy/_core/include", "numpy/_core/lib", "numpy/random/lib", "numpy/random/_examples", "numpy/_pyinstaller",
    "**/tests", "**/*.pyi", "**/*.pxd", "**/*.pyx", "**/*.a", "bin",
)
NOT_FROM_US = ("__pycache__", ".pytest_cache", "*.pyc")

TEXTS = {       # shown by macOS itself, in the person's language, below its own question
    "en": {"NSMicrophoneUsageDescription": "Khubin listens while the microphone button is on. Your voice is turned into text on this Mac, unless you choose a service for that.",
           "NSLocalNetworkUsageDescription": "Only needed when your AI or your speech recognition runs on another computer in your network."},
    "th": {"NSMicrophoneUsageDescription": "คู่บินฟังเฉพาะตอนที่เปิดปุ่มไมโครโฟน เสียงของคุณถูกแปลงเป็นข้อความใน Mac เครื่องนี้ เว้นแต่คุณเลือกใช้บริการอื่นเอง",
           "NSLocalNetworkUsageDescription": "ใช้เฉพาะเมื่อ AI หรือระบบฟังเสียงของคุณอยู่ในคอมพิวเตอร์เครื่องอื่นในเครือข่ายเดียวกัน"},
}


def say(text: str) -> None:
    print(f"==> {text}", flush=True)


def run(*cmd: str | Path, **more) -> None:
    subprocess.run([str(c) for c in cmd], check=True, **more)


def fetch(url: str, sha256: str, cache: Path) -> Path:
    cache.mkdir(parents=True, exist_ok=True)
    file = cache / sha256
    if not file.exists():
        part = file.with_suffix(".part")
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "khubin-build"}), timeout=60) as answer, part.open("wb") as out:
            shutil.copyfileobj(answer, out)
        part.rename(file)
    with file.open("rb") as f:
        found = hashlib.file_digest(f, "sha256").hexdigest()
    if found != sha256:
        file.unlink()
        raise SystemExit(f"{url}: another file than expected ({found})")
    return file


def build_number(version: str) -> int:
    """1.12.3 -> 1012003. macOS and our updater want a whole number that only grows. Not the number of the run on GitHub: that one
    begins at 1 again when the workflow gets another file name, and nobody would be offered an update any more."""
    major, minor, patch = (int(n) for n in version.split("."))
    if minor > 999 or patch > 999:
        raise SystemExit(f"{version}: no part after the first may be above 999")
    return major * 1_000_000 + minor * 1_000 + patch


def drop(folder: Path, patterns: tuple[str, ...]) -> None:
    for pattern in patterns:
        for path in list(folder.glob(pattern)):
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)


# ---------------------------------------------------------------- program files


def is_macho(path: Path) -> bool:
    if path.is_symlink() or not path.is_file():
        return False
    with path.open("rb") as f:
        head = f.read(8)
    if head[:4] == b"\xcf\xfa\xed\xfe":
        return True                                                         # one processor
    return head[:4] == b"\xca\xfe\xba\xbe" and len(head) == 8 and struct.unpack(">I", head[4:])[0] < 20     # several; more: Java


def keep_arm64(path: Path) -> int:
    """PyObjC comes for Intel and Apple silicon in one file. Keep our half; its own signature stays valid. Returns bytes saved."""
    data = path.read_bytes()
    if data[:4] != b"\xca\xfe\xba\xbe":
        return 0
    for i in range(struct.unpack(">I", data[4:8])[0]):
        cpu, _sub, offset, size, _align = struct.unpack(">5I", data[8 + 20 * i:28 + 20 * i])
        if cpu == 0x0100000C:
            mode = path.stat().st_mode
            path.write_bytes(data[offset:offset + size])
            path.chmod(mode)
            return len(data) - size
    raise SystemExit(f"{path}: not for Apple silicon")


def load_commands(data: bytes):
    """(place, kind, size) of each load command of a program file for one processor."""
    place = 32
    for _ in range(struct.unpack("<I", data[16:20])[0]):
        kind, size = struct.unpack("<2I", data[place:place + 8])
        yield place, kind, size
        place += size


LOADS = (0xC, 0x80000018, 0x8000001F, 0x20, 0x80000023)                     # LC_LOAD_DYLIB and its relatives
RPATH = 0x8000001C


def mend_paths(path: Path, app: Path) -> None:
    """Some packages still name folders of the computer that built them as places to look for libraries (Pillow does).

    When library validation is off, as it has to be with a certificate of our own, Gatekeeper goes through every library path in a
    downloaded app and refuses the app when one leads outside, because anybody could put a library there:
    https://developer.apple.com/forums/thread/706414 . Such a path is written over with "beside this file"."""
    def leads_to(name: str) -> Path:
        for word, folder in (("@loader_path", path.parent), ("@executable_path", app / "Contents/MacOS")):
            if name == word or name.startswith(word + "/"):
                name = str(folder) + name.removeprefix(word)
        return Path(os.path.normpath(name))

    def is_fine(name: str) -> bool:
        return name.startswith(("/usr/lib/", "/System/Library/")) or app in leads_to(name).parents

    data = bytearray(path.read_bytes())
    libraries, places = [], []                                              # places: (where the text is, the room for it, the text)
    for at, kind, size in load_commands(data):
        if kind == RPATH or kind in LOADS:
            text = at + struct.unpack("<I", data[at + 8:at + 12])[0]
            name = data[text:at + size].split(b"\0")[0].decode()
            places.append((text, at + size - text, name)) if kind == RPATH else libraries.append(name)
    names = [name for _, _, name in places]
    for text, room, name in places:
        if not is_fine(name):
            new = next(n for n in ("@loader_path", "@loader_path/.", "@loader_path/./.") if n not in names)     # dyld refuses doubles
            if len(new) >= room:
                raise SystemExit(f"{path}: no room to mend the path {name}")
            data[text:text + room] = new.encode().ljust(room, b"\0")
            names[names.index(name)] = new
            print(f"    {path.name}: {name} -> {new}")
    for name in libraries:
        tail = name.removeprefix("@rpath/")
        if not (is_fine(name) if tail == name else any((leads_to(n) / tail).exists() for n in [*names, "@executable_path/../Frameworks"])):
            raise SystemExit(f"{path}: needs the library {name}, and it is not in the app")
    if names != [name for _, _, name in places]:
        mode = path.stat().st_mode
        path.write_bytes(data)
        path.chmod(mode)
        if ON_MAC:                                                          # its signature is broken now, and check() is about to load it
            run("codesign", "--force", "--sign", "-", path)


# ---------------------------------------------------------------- the parts


def add_python(contents: Path, cache: Path) -> Path:
    """Returns the folder of the whole Python, whose headers the launcher needs and, on a Mac, whose program compiles the .pyc."""
    whole = cache / f"python-{PYTHON_SHA256[:12]}"
    if not whole.exists():
        archive = fetch(PYTHON_URL, PYTHON_SHA256, cache)
        with tarfile.open(archive) as tar:
            tar.extractall(cache / "unpack", filter="data")
        (cache / "unpack/python").rename(whole)
    lib = contents / "Resources/python/lib" / f"python{PY}"
    shutil.copytree(whole / "lib" / f"python{PY}", lib, symlinks=True)
    drop(lib, NOT_FROM_PYTHON)
    (contents / "Frameworks").mkdir()
    shutil.copy2(whole / "lib" / f"libpython{PY}.dylib", contents / "Frameworks")
    return whole


def our_python(python: Path) -> Path:
    """A Python 3.12 that runs here: on a Mac the very one that goes into the app, because `python3` on GitHub's Macs is 3.15."""
    return python / f"bin/python{PY}" if ON_MAC else Path(shutil.which(f"python{PY}") or sys.executable)


def add_packages(contents: Path, python: Path) -> None:
    site = contents / "Resources/python/lib" / f"python{PY}" / "site-packages"
    # --python-platform: the same choice of files on every computer that builds this. Hashes: exactly those of the day of the lock.
    # Copies, not links into uv's cache: keep_arm64 and tidy change these files.
    run("uv", "pip", "install", "--quiet", "--link-mode", "copy", "--target", site, "--python", our_python(python),
        "--python-platform", "aarch64-apple-darwin", "--python-version", PY,
        "--only-binary", ":all:", "--require-hashes", "--no-deps", "-r", HERE / "requirements.txt",
        env={**os.environ, "MACOSX_DEPLOYMENT_TARGET": OLDEST_MACOS})
    drop(site, NOT_FROM_PACKAGES)


def add_ourselves(contents: Path, source: Path) -> None:
    shutil.copytree(source / "khubin", contents / "Resources/app/khubin", ignore=shutil.ignore_patterns(*NOT_FROM_US))


def add_licences(app: Path, source: Path) -> None:
    """When everything is in the app. It stops the build when something in there is not for us to pass on."""
    folder = app / "Contents/Resources/licences"
    run(sys.executable, source / "packaging/licences.py", app, "--out", folder, "--platform", "mac")
    shutil.copy2(source / "LICENSE", folder / "Khubin.txt")


def add_launcher(contents: Path, python: Path) -> None:
    (contents / "MacOS").mkdir()
    out = contents / "MacOS" / NAME
    common = ["-O2", "-Wall", "-Wextra", f"-DPY_LIB=\"python{PY}\"", "-I", python / f"include/python{PY}", HERE / "launcher.c", "-o", out,
              contents / f"Frameworks/libpython{PY}.dylib", "-Wl,-rpath,@executable_path/../Frameworks"]
    if ON_MAC:
        run("xcrun", "clang", "-arch", "arm64", f"-mmacosx-version-min={OLDEST_MACOS}", *common)
    else:
        run(sys.executable, "-m", "ziglang", "cc", "-target", f"aarch64-macos.{OLDEST_MACOS}", *common)


def add_icon(contents: Path, work: Path) -> dict:
    """Returns what Info.plist has to say about it."""
    shutil.copy2(HERE / "icon/Khubin.icns", contents / "Resources/Khubin.icns")
    entries = {"CFBundleIconFile": "Khubin"}
    if not ON_MAC:
        return entries
    out = work / "icon"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    # The same words as Electron's packager uses. Needs Xcode 26; without it the app has the older icon, which macOS 26 puts on a tile.
    tool = subprocess.run(["xcrun", "actool", str(HERE / "icon/Khubin.icon"), "--compile", str(out), "--output-format", "human-readable-text",
                           "--notices", "--warnings", "--output-partial-info-plist", str(out / "partial.plist"), "--app-icon", "Khubin",
                           "--include-all-app-icons", "--enable-on-demand-resources", "NO", "--development-region", "en",
                           "--target-device", "mac", "--minimum-deployment-target", "26.0", "--platform", "macosx"],
                          capture_output=True, text=True)
    if tool.returncode == 0 and (out / "Assets.car").exists():
        shutil.copy2(out / "Assets.car", contents / "Resources/Assets.car")
        entries["CFBundleIconName"] = "Khubin"
    else:
        print(f"::warning::the icon for macOS 26 could not be made: {(tool.stdout + tool.stderr).strip()[-600:]}")
    return entries


def add_info(contents: Path, version: str, icon: dict) -> None:
    info = {
        "CFBundleDevelopmentRegion": "en",
        "CFBundleLocalizations": sorted(TEXTS),
        "CFBundleExecutable": NAME,
        "CFBundleIdentifier": BUNDLE_ID,
        "CFBundleInfoDictionaryVersion": "6.0",
        "CFBundleName": NAME,
        "CFBundleDisplayName": NAME,
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": version,
        "CFBundleVersion": str(build_number(version)),
        "CFBundleSupportedPlatforms": ["MacOSX"],
        "LSMinimumSystemVersion": OLDEST_MACOS,
        "LSApplicationCategoryType": "public.app-category.utilities",
        "LSUIElement": True,                    # no icon in the Dock and no menu bar of its own: it is a bar over other programs
        "NSHighResolutionCapable": True,
        **icon,
        **TEXTS["en"],
    }
    with (contents / "Info.plist").open("wb") as f:
        plistlib.dump(info, f)
    for language, texts in TEXTS.items():
        folder = contents / f"Resources/{language}.lproj"
        folder.mkdir()
        with (folder / "InfoPlist.strings").open("wb") as f:
            plistlib.dump(texts, f)             # a .strings file may be a property list; that spares us the quoting


def compile_all(contents: Path, python: Path) -> None:
    """The app may not be written to once it is signed, so Python finds everything compiled already. "unchecked": the files get new
    times when the app is copied out of the disk image; Python would then compile all of it again at each start."""
    resources = contents / "Resources"
    run(our_python(python), "-I", "-m", "compileall", "-q", "-f", "-j", "0", "--invalidation-mode", "unchecked-hash", "-s", resources, "-p", "Khubin",
        resources / "app", resources / "python/lib")


def tidy(app: Path) -> None:
    programs = [p for p in app.rglob("*") if is_macho(p)]
    saved = sum(keep_arm64(p) for p in programs)
    print(f"    {saved / 1e6:.0f} MB for Intel taken out")
    for path in programs:
        mend_paths(path, app)
    for path in app.rglob("*"):
        if path.is_symlink():
            if not path.exists() or app not in path.resolve().parents:
                raise SystemExit(f"{path}: a link that leads out of the app")
            continue
        # The same rights whatever the umask here: a file that only we could read would break the app for others on the same Mac.
        executable = path.is_dir() or path == app / "Contents/MacOS" / NAME
        path.chmod(0o755 if executable else 0o644)


def check(contents: Path, python: Path) -> None:
    """On a Mac: every package can be loaded from where it lies now, before anybody signs it."""
    lib = contents / "Resources/python/lib" / f"python{PY}"
    code = ("import importlib, sys; sys.path[:0] = sys.argv[1:]; from khubin.host.mac_check import PACKAGES; "
            "[importlib.import_module(p) for p in PACKAGES]; print('   ', len(PACKAGES), 'packages load')")
    run(our_python(python), "-I", "-B", "-c", code, contents / "Resources/app", lib / "site-packages", env={**os.environ, "ORT_DISABLE_TELEMETRY": "1"})


def size(folder: Path) -> str:
    return f"{sum(p.stat().st_size for p in folder.rglob('*') if p.is_file() and not p.is_symlink()) / 1e6:.0f} MB"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--version", help="1.2.3, as people see it; normally the one in khubin/__init__.py")
    ap.add_argument("--source", type=Path, default=HERE.parents[1], help="the repository")
    ap.add_argument("--out", type=Path, default=Path("dist"))
    ap.add_argument("--cache", type=Path, default=Path("dist/cache"))
    a = ap.parse_args()
    source = a.source.resolve()
    version = a.version or re.search(r'^__version__ = "(.+)"', (source / "khubin/__init__.py").read_text("utf-8"), re.M)[1]
    out, cache = a.out.resolve(), a.cache.resolve()
    app = out / f"{NAME}.app"
    contents = app / "Contents"
    shutil.rmtree(app, ignore_errors=True)
    contents.mkdir(parents=True)

    say("Python")
    python = add_python(contents, cache)
    say("Packages")
    add_packages(contents, python)
    say("Khubin")
    add_ourselves(contents, source)
    add_launcher(contents, python)
    add_info(contents, version, add_icon(contents, cache))
    say("Licences")
    add_licences(app, source)
    say("Compiling and tidying")
    compile_all(contents, python)
    tidy(app)
    if ON_MAC:
        say("Loading everything once")
        check(contents, python)
    say(f"{app}: {size(app)}, {sum(1 for p in app.rglob('*') if p.is_file())} files, "
        f"{sum(1 for p in app.rglob('*') if is_macho(p))} program files to sign")


if __name__ == "__main__":
    main()
