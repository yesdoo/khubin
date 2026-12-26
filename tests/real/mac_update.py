#!/usr/bin/env python3
"""khubin/host/installer_mac.py on a real Mac, with small apps in the place of Khubin: out of a disk image, checked, exchanged and opened again.

    KHUBIN_REAL_DESKTOP=yes python3 tests/real/mac_update.py

The certificates are made here and thrown away. Whether the permissions outlive an exchange is tried with the real app: tests/real/mac_app.py."""
from __future__ import annotations

import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
if os.environ.get("KHUBIN_REAL_DESKTOP") != "yes":
    raise SystemExit("It opens programs and changes the list of keychains: only with KHUBIN_REAL_DESKTOP=yes, on a computer that nobody uses.")
from khubin.host import installer_mac  # noqa: E402

WORK = Path(tempfile.mkdtemp(prefix="khubin-update-")).resolve()
APPS, CHAIN = WORK / "Apps ของฉัน", WORK / "test.keychain-db"


def run(*command: str | Path, **more) -> str:
    done = subprocess.run(command, capture_output=True, text=True, timeout=120, **more)
    if done.returncode:
        raise SystemExit(f"FAILED {command}: {done.stdout} {done.stderr}")
    return done.stdout


def certificate(name: str) -> str:
    """Its SHA-1, by which codesign finds it."""
    p = WORK / name
    (WORK / "req").write_text(f"[req]\ndistinguished_name=n\nprompt=no\nx509_extensions=x\n[n]\nCN={name}\n[x]\nbasicConstraints=critical,CA:false\nkeyUsage=critical,digitalSignature\n"
                              "extendedKeyUsage=critical,codeSigning\n")
    openssl = "/usr/bin/openssl"
    run(openssl, "req", "-new", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "30", "-config", WORK / "req", "-keyout", f"{p}.key", "-out", f"{p}.pem")
    run(openssl, "pkcs12", "-export", "-inkey", f"{p}.key", "-in", f"{p}.pem", "-out", f"{p}.p12", "-passout", "pass:x")
    run("/usr/bin/security", "import", f"{p}.p12", "-k", CHAIN, "-P", "x", "-T", "/usr/bin/codesign")
    run("/usr/bin/security", "set-key-partition-list", "-S", "apple-tool:,apple:,codesign:", "-s", "-k", "x", CHAIN)
    return run(openssl, "x509", "-in", f"{p}.pem", "-noout", "-fingerprint", "-sha1").rpartition("=")[2].strip().replace(":", "")


def app(folder: Path, version: str, sign: str, identifier: str = "io.github.yesdoo.khubin.test") -> Path:
    """It writes down that it was opened, and which version it is."""
    a = folder / "Khubin.app"
    (a / "Contents/MacOS").mkdir(parents=True)
    (a / "Contents/Resources").mkdir()
    (a / "Contents/Resources/deep").write_text(version)
    with (a / "Contents/Info.plist").open("wb") as f:
        plistlib.dump({"CFBundleIdentifier": identifier, "CFBundleExecutable": "Khubin", "CFBundleShortVersionString": version, "CFBundleVersion": version, "CFBundlePackageType": "APPL"}, f)
    (WORK / "main.c").write_text(f'#include <stdio.h>\nint main(void) {{ FILE *f = fopen("{WORK}/opened", "a"); fprintf(f, "{version}\\n"); return fclose(f); }}\n')
    run("/usr/bin/cc", WORK / "main.c", "-o", a / "Contents/MacOS/Khubin")
    run("/usr/bin/codesign", "--force", "--sign", sign, a)
    return a


def image(version: str, sign: str, **more: str) -> Path:
    folder = WORK / f"image-{time.monotonic_ns()}"
    a = app(folder, version, sign, **more)
    if version == "broken":
        (a / "Contents/Resources/deep").write_text("changed afterwards")
    dmg = folder.with_suffix(".dmg")
    run("/usr/bin/hdiutil", "create", "-quiet", "-srcfolder", folder, "-volname", "Khubin", "-format", "ULMO", dmg)
    return dmg


def installed(sign: str) -> Path:
    shutil.rmtree(APPS, ignore_errors=True)
    a = app(APPS, "1.0", sign)
    sys.executable = str(a / "Contents/MacOS/Khubin")
    assert installer_mac.kind() == "mac" and installer_mac.hindrance() == ""
    return a


def refused(what: str, dmg: Path, version: str) -> None:
    try:
        installer_mac.prepare(dmg, version)
    except OSError as e:
        assert not [p for p in APPS.iterdir() if p.name != "Khubin.app"], "it has left something"
        print(f"ok  refused: {what}  ({str(e)[-110:]})", flush=True)
        return
    raise SystemExit(f"FAILED {what} was taken")


def exchanged(what: str, sign: str, new: str) -> None:
    a = installed(sign)
    (WORK / "opened").unlink(missing_ok=True)
    t = time.monotonic()
    ready = installer_mac.prepare(image("1.1", new), "1.1")
    took = time.monotonic() - t
    pid = os.fork()                             # the one that leaves, as Khubin does
    if not pid:
        installer_mac.replace(ready)
        time.sleep(1)
        os._exit(0)
    assert (a / "Contents/Resources/deep").read_text() == "1.0", "not while we run"
    os.waitpid(pid, 0)
    for _ in range(100):
        if (WORK / "opened").exists() and not list(APPS.glob(".Khubin-update-*")):
            break
        time.sleep(0.1)
    assert (WORK / "opened").read_text() == "1.1\n" and (a / "Contents/Resources/deep").read_text() == "1.1", "it was not exchanged or not opened"
    assert [p.name for p in APPS.iterdir()] == ["Khubin.app"]
    run("/usr/bin/codesign", "--verify", "--deep", "--strict", a)
    print(f"ok  {what}: made ready in {took:.1f} s, exchanged, opened, nothing left", flush=True)


def main() -> None:
    before = [line.strip().strip('"') for line in run("/usr/bin/security", "list-keychains", "-d", "user").splitlines()]
    run("/usr/bin/security", "create-keychain", "-p", "x", CHAIN)
    run("/usr/bin/security", "unlock-keychain", "-p", "x", CHAIN)
    run("/usr/bin/security", "list-keychains", "-d", "user", "-s", CHAIN, *before)
    try:
        ours, theirs = certificate("ours"), certificate("theirs")
        exchanged("one certificate for both", ours, ours)
        exchanged("no certificate, as in a trial version", "-", "-")
        installed(ours)
        refused("signed by somebody else", image("1.1", theirs), "1.1")
        refused("not signed by anybody", image("1.1", "-"), "1.1")
        refused("another program with our certificate", image("1.1", ours, identifier="org.example.other"), "1.1")
        refused("another version than announced", image("1.0.1", ours), "1.1")
        refused("changed after it was signed", image("broken", ours), "broken")
        text = WORK / "no.dmg"
        text.write_text("no disk image")
        refused("no disk image at all", text, "1.1")
        dmg, folder = image("1.0", ours), WORK / "mounted"
        folder.mkdir()
        run("/usr/bin/hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", folder, dmg)
        sys.executable = str(folder / "Khubin.app/Contents/MacOS/Khubin")
        assert installer_mac.hindrance() == "place"
        run("/usr/bin/hdiutil", "detach", "-force", folder)
        print("ok  opened in the window of the disk image: they have to move it first", flush=True)
    finally:
        run("/usr/bin/security", "list-keychains", "-d", "user", "-s", *before)
        run("/usr/bin/security", "delete-keychain", CHAIN)
        shutil.rmtree(WORK, ignore_errors=True)


main()
