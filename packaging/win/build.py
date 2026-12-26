#!/usr/bin/env python3
"""Builds Khubin for Windows: the folder that the installer carries, and (on Windows) the installer itself.

    python packaging/win/build.py x64 arm64              the folders, on any system
    python packaging/win/build.py x64 arm64 --setup      from these folders Khubin-Setup.exe and Khubin-Setup-arm64.exe, signed when
                                                         KHUBIN_SIGN is there (Windows, with Inno Setup 6.7 or newer)
    python packaging/win/build.py --lock                 new versions into requirements.lock (needs uv)

It wants the Python that it packs (PYTHON below), because that one compiles the .py files, and pefile. On Windows the C++ tools of Visual
Studio make our two small programs; elsewhere Zig does (pip install ziglang), which is good for trying things, not for a release.

What it puts together, in build/win/<arch>/Khubin:

    khubinw.exe                     our own small main program, see khubin.c. Every process of Khubin is this one
    bin/khubin.exe                  the same for a terminal. Only this folder stands in the person's PATH
    python314.dll, *.pyd, ...       the "embeddable" Python of python.org, unchanged and signed by the Python Software Foundation
    python314._pth                  where Python looks for modules: only in this folder
    msvcp140.dll, msvcp140_1.dll    Microsoft's C++ library, which ONNX Runtime needs and neither Windows nor Python brings
    lib/                            packages from PyPI, exactly those of requirements.lock
    app/khubin/                     Khubin itself; in ui/win also Microsoft's WebView2Loader.dll
    licences/                       who made what, and under which terms

Everything from the internet is checked against a SHA-256 that stands in this folder; only for the small program that installs WebView2
Microsoft's signature counts, see bootstrapper(). No code of others runs here: packages come as wheels and are only unpacked.
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import importlib.util
import os
import py_compile
import re
import shutil
import struct
import subprocess
import sys
import time
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BUILD = ROOT / "build/win"
DIST = ROOT / "dist"
LOCK = HERE / "requirements.lock"

PYTHON = "3.14.11"                                      # the newest for which every package has a wheel for both processors
WEBVIEW2 = ("https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/1.0.4402.50/microsoft.web.webview2.1.0.4402.50.nupkg",
            "ce932a5fc2e49a050839434eec3d31f8ff0b7cb8e2ffcc79cb541b256f4b1f2b")
# Brings WebView2 to the few Windows 10 that lack it. Microsoft gives no version and no checksum for it.
BOOTSTRAPPER = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"
STACK = 3_000_000                                       # bytes, as in python.exe


@dataclass(frozen=True)
class Arch:
    embed: str                                          # in the file names of python.org and PyPI
    sha256: str                                         # of python-<version>-embed-<embed>.zip, as shown on its release page
    machine: int                                        # in the header of every program and DLL
    zig: str
    vcvars: str                                         # argument of vcvarsall.bat on an x64 computer
    uv: str
    setup: str


ARCHS = {
    "x64": Arch("amd64", "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964", 0x8664, "x86_64-windows-gnu", "x64",
                "x86_64-pc-windows-msvc", "Khubin-Setup"),
    "arm64": Arch("arm64", "e3468b4af2bec7dd6390a271f347213b1a18658b0bf33a9d2b73554a2fba536e", 0xAA64, "aarch64-windows-gnu", "x64_arm64",
                  "aarch64-pc-windows-msvc", "Khubin-Setup-arm64"),
}

# We start Python ourselves. Without _wmi the module platform asks the system for the version of Windows, not the WMI service, which takes
# its time and on some computers does not answer at all.
NOT_FROM_PYTHON = ("python.exe", "pythonw.exe", "python.cat", "_wmi.pyd", "_remote_debugging.pyd")

# Left out of the packages, as patterns of their paths below lib/. Nothing of it may be needed by check.py.
NOT_FROM_PACKAGES = (
    "bin/*", "Scripts/*", "*/__pycache__/*", "*.pyi", "*.pxd", "*.pyx", "*.h", "*.hpp", "*.lib", "*.a", "*.c", "*.cpp",
    "*/tests/*", "*/test/*", "*/testing/tests/*",
    # Pillow: only JPEG, PNG, resizing and drawing are used
    "PIL/_avif*", "PIL/_webp*", "PIL/_imagingft*", "PIL/_imagingcms*", "PIL/_imagingtk*",
    # NumPy and ONNX Runtime: tools for building and for making models
    "numpy/f2py/*", "numpy/_core/include/*", "numpy/_pyinstaller/*", "numpy/_core/*_tests.*.pyd", "multidict/_testcapi*",
    "onnxruntime/transformers/*", "onnxruntime/tools/*", "onnxruntime/quantization/*", "onnxruntime/datasets/*",
    # Microsoft's runtime package, except for RUNTIME below
    "msvc_runtime*.pyd", "concrt140.dll", "msvcp140*.dll", "vc*140*.dll",
)
# Asked for by packages above, but only for what has been left out. With their notes: licences.py goes by those.
NOT_USED = ("flatbuffers", "protobuf", "pycparser")
FOLDERS_NOT_USED = ("flatbuffers", "google", "pycparser")
# Of Microsoft's runtime package only these are passed on. They have to lie beside khubinw.exe: there Windows looks first, before System32,
# where an older one may be that would crash us.
RUNTIME = ("msvcp140.dll", "msvcp140_1.dll")


def say(text: str) -> None:
    print(f"== {text}", flush=True)


def version() -> str:
    return re.search(r'__version__ = "([^"]+)"', (ROOT / "khubin/__init__.py").read_text("utf-8"))[1]


# ------------------------------------------------------------------ putting it together


def fetch(url: str, sha256: str) -> Path:
    path = BUILD / "downloads" / url.rpartition("/")[2]
    if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != sha256:
        say(f"fetching {url}")
        path.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(url, timeout=60) as r:
            data = r.read()
        if (got := hashlib.sha256(data).hexdigest()) != sha256:
            raise SystemExit(f"{url}\n  has the checksum {got}\n  instead of       {sha256}")
        path.write_bytes(data)
    return path


def python(to: Path, arch: Arch) -> None:
    archive = fetch(f"https://www.python.org/ftp/python/{PYTHON}/python-{PYTHON}-embed-{arch.embed}.zip", arch.sha256)
    with zipfile.ZipFile(archive) as z:
        for name in z.namelist():
            if name not in NOT_FROM_PYTHON and name != "LICENSE.txt" and not name.endswith("._pth"):
                z.extract(name, to)
        magic = zipfile.ZipFile(z.open("python314.zip"))
        if magic.read(next(n for n in magic.namelist() if n.endswith(".pyc")))[:4] != importlib.util.MAGIC_NUMBER:
            raise SystemExit(f"Run this with Python {PYTHON}, not {sys.version.split()[0]}: their compiled files differ")
    if arch.embed == "arm64":
        (to / "vcruntime140_1.dll").unlink()            # python.org puts one for x64 in there; nothing on ARM64 asks for it
    # This file switches off everything else that Python would look at: PYTHONPATH, the registry, the folder one is in, packages that the
    # person has installed for another Python. Paths count from this folder.
    (to / "python314._pth").write_text("python314.zip\n.\napp\nlib\n", "ascii")


def packages(to: Path, arch: Arch) -> None:
    say("packages from PyPI")
    # --no-deps: the lock file has all of them, and pip would judge "only on Windows" by the computer that it runs on
    subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--target", str(to), "--platform", f"win_{arch.embed}",
                    "--python-version", PYTHON, "--implementation", "cp", "--only-binary", ":all:", "--no-deps", "--no-compile", "--require-hashes", "-r", str(LOCK)],
                   check=True)
    before = size(to)
    for name in NOT_USED:
        shutil.rmtree(next(to.glob(f"{name}-*.dist-info")))
    for name in FOLDERS_NOT_USED:
        shutil.rmtree(to / name)
    for name in RUNTIME:
        shutil.move(to / name, to.parent / name)
    for p in sorted(to.rglob("*")):
        if p.is_file():
            name = p.relative_to(to).as_posix()
            if any(fnmatch.fnmatchcase(name, pattern) for pattern in NOT_FROM_PACKAGES):
                p.unlink()
    for p in sorted((p for p in to.rglob("*") if p.is_dir()), key=lambda p: -len(p.parts)):
        if not any(p.iterdir()):
            p.rmdir()
    say(f"left out {(before - size(to)) / 1e6:.0f} MB that Khubin does not use")
    ours, pythons = (file_version(to.parent / name) for name in ("msvcp140.dll", "vcruntime140.dll"))
    if pythons < ours:
        raise SystemExit(f"vcruntime140.dll {pythons} is older than msvcp140.dll {ours}: these belong together")


def khubin(app: Path, name: str) -> None:
    to = app / "app/khubin"
    shutil.copytree(ROOT / "khubin", to, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))
    for system in ("linux", "mac"):
        for part in ("driver", "ui"):
            shutil.rmtree(to / part / system, ignore_errors=True)
    shutil.copy(HERE / "check.py", to / "check.py")
    shutil.copy(HERE / "khubin.ico", app / "khubin.ico")            # for the shortcut and notifications
    with zipfile.ZipFile(fetch(*WEBVIEW2)) as z:
        (to / "ui/win").mkdir(exist_ok=True)
        (to / "ui/win/WebView2Loader.dll").write_bytes(z.read(f"runtimes/win-{name}/native/WebView2Loader.dll"))


def compiled(app: Path) -> None:
    """Compile now what Python would compile at the first start: that saves seconds, and nothing is written into the folder later."""
    for top in (app / "app", app / "lib"):
        for p in top.rglob("*.py"):
            try:
                py_compile.compile(str(p), dfile=p.relative_to(top).as_posix(), doraise=True, invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
            except py_compile.PyCompileError as e:
                if top.name == "app":
                    raise
                print(f"   not compiled: {p.relative_to(top)}: {e.exc_type_name}")      # templates and the like


# ------------------------------------------------------------------ our two small programs


def programs(app: Path, arch: Arch) -> None:
    say("khubinw.exe and khubin.exe")
    work = app.parent / "exe"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    (app / "bin").mkdir()
    for name, to in (("khubinw", app), ("khubin", app / "bin")):
        rc = (HERE / "khubin.rc.in").read_text("utf-8")
        for key, value in {"ICON": (HERE / "khubin.ico").as_posix(), "MANIFEST": (HERE / "khubin.manifest").as_posix(), "COMMAS": ",".join(four(version())),
                           "VERSION": version(), "NAME": f"{name}.exe"}.items():
            rc = rc.replace(f"@{key}@", value)
        (work / f"{name}.rc").write_text(rc, "utf-8")
        (msvc if sys.platform == "win32" else zig)(work, name, name == "khubin", arch)
        shutil.copy(work / f"{name}.exe", to)


def four(v: str) -> list[str]:
    """1.2.3-rc1 as the four numbers that Windows wants."""
    return (re.findall(r"\d+", v.partition("-")[0]) + ["0"] * 4)[:4]


def msvc(work: Path, name: str, terminal: bool, arch: Arch) -> None:
    vswhere = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio/Installer/vswhere.exe"
    where = subprocess.run([vswhere, "-latest", "-products", "*", "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", "-property", "installationPath"],
                           capture_output=True, text=True, check=True).stdout.strip()
    if not where:
        raise SystemExit("Visual Studio with its C++ tools was not found")
    # /MT: the program itself needs no DLL but those of Windows, so it can always say what is wrong with the others.
    # No /guard:cf and no /CETCOMPAT: the exe switches them on for the whole process, and python.org's files are not made for them.
    lines = ["@echo off", f'call "{where}\\VC\\Auxiliary\\Build\\vcvarsall.bat" {arch.vcvars} || exit /b 1',
             f'rc /nologo /fo "{name}.res" "{name}.rc" || exit /b 1',
             f'cl /nologo /O1 /MT /GS /W4 /WX /utf-8 /DUNICODE /D_UNICODE{" /DTERMINAL" * terminal} "{HERE / "khubin.c"}" "{name}.res" /Fe"{name}.exe" /Fo"{name}.obj"'
             f' /link /SUBSYSTEM:{"CONSOLE" if terminal else "WINDOWS"} /STACK:{STACK} /RELEASE shell32.lib user32.lib advapi32.lib || exit /b 1']
    (work / f"{name}.bat").write_text("\r\n".join(lines) + "\r\n", "utf-8", newline="")
    subprocess.run(["cmd", "/d", "/c", f"{name}.bat"], cwd=work, check=True)


def zig(work: Path, name: str, terminal: bool, arch: Arch) -> None:
    z = [sys.executable, "-m", "ziglang"]
    subprocess.run([*z, "rc", "/:auto-includes", "gnu", "/fo", f"{name}.res", "--", f"{name}.rc"], cwd=work, check=True)
    subprocess.run([*z, "cc", "-target", arch.zig, "-municode", "-Os", "-s", "-Wall", "-Wextra", "-Werror", "-DUNICODE", "-D_UNICODE", *(["-DTERMINAL"] * terminal),
                    f"-Wl,--subsystem,{'console' if terminal else 'windows'}", f"-Wl,--stack,{STACK}", str(HERE / "khubin.c"), f"{name}.res",
                    "-lshell32", "-luser32", "-ladvapi32", "-o", f"{name}.exe"], cwd=work, check=True)


# ------------------------------------------------------------------ is it complete?


def size(folder: Path) -> int:
    return sum(p.stat().st_size for p in folder.rglob("*") if p.is_file())


def file_version(path: Path) -> tuple[int, ...]:
    """The number that Windows shows; from the VS_FIXEDFILEINFO in the file."""
    data = path.read_bytes()
    high, low = struct.unpack_from("<II", data, data.index(b"\xbd\x04\xef\xfe") + 8)
    return high >> 16, high & 0xFFFF, low >> 16, low & 0xFFFF


# What every Windows 10 and 11 has. A DLL that is neither here nor in our folder is one that some people do not have, although GitHub's machines do.
WINDOWS = set("""advapi32 bcrypt bcryptprimitives cabinet cfgmgr32 comctl32 comdlg32 crypt32 d3d11 d3d12 dbghelp dnsapi dwmapi dxcore dxgi gdi32 imm32 iphlpapi
    kernel32 kernelbase mpr msvcrt ncrypt netapi32 ntdll ole32 oleaut32 powrprof propsys psapi rpcrt4 secur32 setupapi shcore shell32 shlwapi user32 userenv
    uxtheme version winhttp wininet winmm winspool.drv ws2_32 wsock32 wtsapi32 ucrtbase""".split())


def program_files(app: Path) -> list[Path]:
    return [p for p in sorted(app.rglob("*")) if p.is_file() and p.suffix.lower() in (".exe", ".dll", ".pyd")]


def signed(p: Path) -> bool:
    """Whether the file carries a signature: the fifth entry of the directory in its header has a size. Whether it is a good one only Windows can say."""
    with p.open("rb") as f:
        head = f.read(8192)
    at = struct.unpack_from("<I", head, 0x3C)[0] + 24
    at += 112 if struct.unpack_from("<H", head, at)[0] == 0x20B else 96                 # 64 or 32 bit
    return struct.unpack_from("<I", head, at + 4 * 8 + 4)[0] > 0


def complete(app: Path, arch: Arch) -> None:
    """Every program file is for this processor and finds its DLLs on a fresh Windows."""
    import pefile
    files = program_files(app)
    everywhere = {p.name.lower() for p in [*app.glob("*.dll"), *(app / "lib").glob("*.libs/*.dll")]}     # NumPy tells Windows about its .libs by itself
    wrong = []
    for p in files:
        pe = pefile.PE(str(p), fast_load=True)
        name = p.relative_to(app).as_posix()
        if pe.FILE_HEADER.Machine != arch.machine:
            wrong.append(f"{name} is for another processor ({pe.FILE_HEADER.Machine:#x})")
        if p.suffix == ".exe" and p.name.startswith("khubin") and pe.OPTIONAL_HEADER.SizeOfStackReserve < STACK:
            wrong.append(f"{name} has a smaller stack than python.exe: {pe.OPTIONAL_HEADER.SizeOfStackReserve}")
        pe.parse_data_directories([pefile.DIRECTORY_ENTRY[f"IMAGE_DIRECTORY_ENTRY_{kind}"] for kind in ("IMPORT", "DELAY_IMPORT")])
        there = everywhere | {q.name.lower() for q in p.parent.glob("*.dll")}
        for e in [*getattr(pe, "DIRECTORY_ENTRY_IMPORT", []), *getattr(pe, "DIRECTORY_ENTRY_DELAY_IMPORT", [])]:
            dll = e.dll.decode().lower()
            if not (dll in there or dll.startswith(("api-ms-win-", "ext-ms-")) or dll.removesuffix(".dll") in WINDOWS):
                wrong.append(f"{name} needs {dll}, which is not there")
        pe.close()
    if wrong:
        raise SystemExit("\n".join(wrong))
    say(f"{sum(p.is_file() for p in app.rglob('*'))} files, {size(app) / 1e6:.0f} MB; {len(files)} of them programs, {sum(not signed(p) for p in files)} without a signature")


def folder(name: str) -> None:
    arch, app = ARCHS[name], BUILD / name / "Khubin"
    say(f"Khubin {version()} for Windows {name} in {app}")
    shutil.rmtree(app, ignore_errors=True)
    app.mkdir(parents=True)
    python(app, arch)
    packages(app / "lib", arch)
    khubin(app, name)
    compiled(app)
    programs(app, arch)
    subprocess.run([sys.executable, str(HERE.parent / "licences.py"), str(app), "--out", str(app / "licences"), "--platform", "windows"], check=True)
    complete(app, arch)


# ------------------------------------------------------------------ signing, and the installer


def sign(files: list[Path], command: list[str]) -> None:
    """Files that already carry a signature (Python's, Microsoft's) keep it. Smart App Control looks at every DLL, not only at the installer."""
    # Every file means a question over the internet, for the time at least. So each round takes only those that are left.
    left = files
    for wait in (0, 40, 90):
        time.sleep(wait if left else 0)
        for i in range(0, len(left), 40):               # a command line has an end
            subprocess.run([*command, *map(str, left[i:i + 40])])           # what it has not done is counted below
        left = [p for p in files if not signed(p)]
    if left:
        raise SystemExit(f"{len(left)} files have still no signature: {', '.join(p.name for p in left)}")
    say(f"signed {len(files)} files")


def bootstrapper() -> Path:
    """Microsoft's small program that installs WebView2, without administrator rights for this person only. What the address leads to
    changes with every version, so it is not the checksum that counts here but that Microsoft has signed it."""
    path = BUILD / "downloads/MicrosoftEdgeWebview2Setup.exe"
    path.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(BOOTSTRAPPER, timeout=60) as r:
        path.write_bytes(r.read())
    ask = "$s = Get-AuthenticodeSignature -LiteralPath $env:KHUBIN_ASK; '{0} {1}' -f $s.Status, $s.SignerCertificate.Subject"
    said = subprocess.run(["pwsh", "-NoProfile", "-Command", ask], capture_output=True, text=True, check=True, env={**os.environ, "KHUBIN_ASK": str(path)}).stdout.strip()
    if not re.match(r"Valid .*\bO=Microsoft Corporation\b", said):
        raise SystemExit(f"{BOOTSTRAPPER} did not lead to a program by Microsoft: {said}")
    return path


def setup(name: str) -> None:
    app = BUILD / name / "Khubin"
    signs = os.environ.get("KHUBIN_SIGN", "")           # a command to which the files are given, without quotation marks in it: `ssign`, `signtool sign /sha1 ...`
    if signs:
        sign([p for p in program_files(app) if not signed(p)], signs.split())
    iscc = next((p for p in (shutil.which("iscc"), *(rf"C:\Program Files{x}\Inno Setup {n}\ISCC.exe" for x in ("", " (x86)") for n in (7, 6))) if p and Path(p).exists()), None)
    if not iscc:
        raise SystemExit("Inno Setup was not found")
    subprocess.run([iscc, "/Qp", f"/DVersion={version()}", f"/DNumbers={'.'.join(four(version()))}", f"/DArch={name}", f"/DSource={app}", f"/DWebView2={bootstrapper()}",
                    f"/O{DIST}", f"/F{ARCHS[name].setup}", *(["/DSigned", f"/Skhubin={signs} $f"] if signs else []), str(HERE / "khubin.iss")], check=True)
    made = DIST / f"{ARCHS[name].setup}.exe"
    say(f"{made} {made.stat().st_size / 1e6:.1f} MB, {'signed' if signs else 'NOT signed: there is no KHUBIN_SIGN'}")


def lock() -> None:
    """All versions and checksums anew. The file is the same for both processors: that is checked here."""
    texts = []
    for a in ARCHS.values():
        texts.append(subprocess.run(["uv", "pip", "compile", "--quiet", str(HERE / "requirements.in"), "--python-platform", a.uv, "--python-version", PYTHON,
                                     "--only-binary", ":all:", "--generate-hashes", "--no-header", "--no-annotate"], check=True, capture_output=True, text=True).stdout)
    if texts[0] != texts[1]:
        raise SystemExit("The two processors need different versions")
    LOCK.write_text(texts[0], "utf-8", newline="\n")
    say(f"{LOCK.name}: {texts[0].count('==')} packages")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    ap.add_argument("arch", nargs="*", choices=ARCHS)
    ap.add_argument("--setup", action="store_true", help="the folders are there already: make the installers")
    ap.add_argument("--lock", action="store_true", help="only write requirements.lock anew")
    a = ap.parse_args()
    if a.lock:
        lock()
    for name in a.arch:
        (setup if a.setup else folder)(name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
