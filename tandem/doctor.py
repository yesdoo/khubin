"""`tandem doctor`: checks every part and says exactly what is missing and how to get it."""
from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass

from .core.brain import PROFILES, BrainError, clean_environment, find_program, sign_in
from .core.settings import Settings
from .wire import Child, WireError

GET_CLAUDE = "curl -fsSL https://claude.ai/install.sh | bash"           # installs it, or brings an old one up to date


@dataclass
class Check:
    ok: bool | None             # None: not needed, only good to know
    th: str
    en: str
    fix: str | tuple[str, str] = ""         # a command, or a sentence in Thai and in English

    def lines(self, thai: bool) -> list[str]:
        out = [f" {({True: '✓', False: '✗', None: '–'})[self.ok]} {self.th if thai else self.en}"]
        if self.fix and not self.ok:
            out.append(f"     → {self.fix if isinstance(self.fix, str) else self.fix[0 if thai else 1]}")
        return out


def _out(*cmd: str, timeout: float = 15) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return (r.stdout + r.stderr).strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def session() -> Check:
    kind = os.environ.get("XDG_SESSION_TYPE", "")
    if not os.environ.get("DISPLAY"):
        return Check(False, "ไม่ได้อยู่ในหน้าจอเดสก์ท็อป", "No graphical session",
                     ("เปิดเทอร์มินัลบนเดสก์ท็อป แล้วรันคำสั่งนี้ที่นั่น", "Run this in a terminal on the desktop."))
    if kind == "wayland":
        return Check(False, "เดสก์ท็อปใช้ Wayland ซึ่งยังไม่รองรับ", "The desktop runs on Wayland, which is not supported yet",
                     ("ออกจากระบบ แล้วกดรูปเฟืองในหน้าล็อกอิน เลือก “Ubuntu on Xorg”", "Log out, click the gear on the login screen and choose “Ubuntu on Xorg”."))
    return Check(True, "เดสก์ท็อป X11", "X11 desktop")


def claude() -> list[Check]:
    try:
        path = find_program()
    except BrainError as e:
        return [Check(False, f"ไม่พบ Claude Code รุ่นที่ใช้ได้ ({e})", f"No usable Claude Code ({e})", GET_CLAUDE)]
    out = [Check(True, "โปรแกรม Claude Code", f"Claude Code {_out(path, '--version').split(' ')[0]}")]
    signed, ends = sign_in(path)
    until = time.strftime("%d/%m/%Y", time.localtime(ends)) if ends else ""
    out.append(Check(signed, ("ล็อกอิน Claude แล้ว" + (f" (ถึง {until})" if until else "")) if signed else "ยังไม่ได้ล็อกอิน Claude",
                     ("Signed in to Claude" + (f" (until {until})" if until else "")) if signed else "Not signed in to Claude",
                     "" if signed else "claude auth login"))
    return out


async def helper(name: str) -> tuple[dict | None, str]:
    notes: list[str] = []
    c = Child(name, [sys.executable, "-m", f"tandem.{name}"], on_log=notes.append)
    try:
        await c.start()
        return dict(await c.call("hello", timeout=25)), ""
    except (WireError, OSError) as e:
        return None, f"{e} {' | '.join(notes[-3:])}"
    finally:
        await c.stop()


async def helpers() -> list[Check]:
    (drv, drv_err), (ears, ears_err) = await asyncio.gather(helper("driver"), helper("ears"))
    out = []
    if drv:
        out.append(Check(True, "ควบคุมหน้าจอ เมาส์ และคีย์บอร์ดได้", f"Screen, mouse and keyboard ({drv['screen'][0]}x{drv['screen'][1]}, scale {drv.get('scale', 1):g})"))
        a11y = bool(drv.get("a11y"))
        out.append(Check(True if a11y else None, "อ่านชื่อปุ่มจากโปรแกรมได้" if a11y else "โปรแกรมยังไม่บอกชื่อปุ่ม (ใช้งานได้ แต่ถ้าเปิดจะแม่นขึ้น)",
                         "Programs tell the names of their buttons" if a11y else "Programs do not tell the names of their buttons (works without; better with)",
                         "" if a11y else "gsettings set org.gnome.desktop.interface toolkit-accessibility true"))
    else:
        out.append(Check(False, f"ควบคุมหน้าจอไม่ได้: {drv_err}", f"Screen control does not work: {drv_err}"))
    if ears and not ears.get("error"):
        mics = ears.get("mics") or []
        out.append(Check(True if mics else None, f"ไมโครโฟน {len(mics)} ตัว" if mics else "เครื่องนี้ไม่มีไมโครโฟน (พูดผ่านมือถือหรือ Mac ได้)",
                         f"{len(mics)} microphone(s)" if mics else "No microphone here (talk through your phone or Mac instead)"))
        out.append(Check(True, "ฟังเสียงพูดได้", f"Speech recognition ({ears.get('engine', '')})"))
    else:
        why = ears_err or (ears or {}).get("msg") or (ears or {}).get("error")
        out.append(Check(False, f"ระบบฟังเสียงใช้ไม่ได้: {why}", f"Speech recognition does not work: {why}", "./install.sh"))
    return out


def eyes() -> Check:
    from .core.eyes import eyes_dir, missing
    bad = missing(eyes_dir())
    return Check(not bad, "อ่านตัวหนังสือบนปุ่มก่อนกดได้" if not bad else "ยังอ่านตัวหนังสือบนปุ่มไม่ได้",
                 "Reads the words on a button before pressing it" if not bad else f"Cannot read the words on buttons ({', '.join(bad)} missing)", "./install.sh")


def phone() -> Check:
    if not shutil.which("tailscale"):
        return Check(None, "ไม่มี Tailscale (จำเป็นเฉพาะการสั่งจากมือถือ)", "No Tailscale (only needed for phone and Mac)")
    from .remote.address import find_address
    from .remote.server import PORT
    from .ui.words import MORE
    where = asyncio.run(find_address(PORT))
    if why := where.get("problem"):
        th, en = MORE[f"remote_{why}"]
        return Check(None, f"มือถือและ Mac ยังเข้าไม่ได้: {th}", f"Phone and Mac cannot get in yet: {en}")
    if where.get("published"):
        return Check(True, "มือถือและ Mac เปิดหน้าเว็บได้", f"Reachable from phone and Mac at {where['origin']}")
    return Check(None, "ยังไม่ได้เปิดทางให้มือถือและ Mac", "Not yet reachable from phone and Mac", where.get("command", ""))


def main() -> int:
    clean_environment()
    thai = Settings()["language"] == "th"
    checks = [session()]
    if checks[0].ok:
        checks += claude() + asyncio.run(helpers()) + [eyes(), phone()]
    for c in checks:
        print("\n".join(c.lines(thai)))
    bad = [c for c in checks if c.ok is False]
    model = PROFILES[Settings()["model"]].model
    print()
    print(("พร้อมใช้งาน" if thai else "Ready") + f" ({model})" if not bad else (f"ต้องแก้ {len(bad)} อย่าง" if thai else f"{len(bad)} thing(s) to fix"))
    return 1 if bad else 0
