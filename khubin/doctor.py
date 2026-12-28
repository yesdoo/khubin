"""`khubin doctor`: checks every part and says exactly what is missing and how to get it."""
from __future__ import annotations

import asyncio
from contextlib import suppress
from urllib.parse import urlsplit

from . import host
from .core.brain import BrainError, Check, chosen, load, own_file
from .core.settings import Settings
from .core.texts import TEXTS
from .wire import Child, WireError


def session() -> Check:
    """The computer itself: can Khubin run here at all?"""
    why = host.trouble()
    said = f"system_{why}" if why else "system"
    return Check(not why, *TEXTS[said], TEXTS.get(said + "_fix", ""))


def ai() -> list[Check]:
    """What the brain needs, whatever that is: a key, a sign-in, a program. Its lines come from many hands, and one of them may be the person's own: so a
    report is only told how many are fine. The log has the codes of what went wrong."""
    return [c._replace(told={True: "The AI: fine", False: "The AI: something is wrong", None: "The AI: a remark"}[c.ok]) for c in _ai()]


def _ai() -> list[Check]:
    own = [Check(True, f"ต่อกับ AI ผ่านไฟล์ของคุณเอง ({own_file()})", f"Reaches the AI through a file of your own ({own_file()})")] if own_file().is_file() else []
    try:
        return own + load().check()
    except BrainError as e:
        if e.code == "own_brain":
            return [Check(False, f"{TEXTS[e.code][0]}: {e}", f"{TEXTS[e.code][1]}: {e}")]
        return own + [Check(False, *(e.says or TEXTS.get(e.code) or (str(e), str(e))), e.fix or TEXTS.get(e.code + "_sub", ""))]
    except Exception as e:                      # somebody's own file may do anything
        return own + [Check(False, f"ตรวจไม่ได้: {e!r}", f"It cannot be checked: {e!r}")]


def hearing(status: dict) -> Check:
    """Who turns speech into words, by the name that the person knows. status: what the running Khubin says, for only that one knows whether they do so at the
    moment. A report that everybody can read hears which way it is, never whose address."""
    from .core.ways.hearers import WHO
    from .core.ways.net import at_home
    from .core.ways.openai_protocol import ServiceError
    from .core.ways.transcribe import service_at
    chosen = Settings()["hearing"]
    way = chosen["way"]
    (th, en), told = WHO[way].name, way
    if way == "other":
        with suppress(ServiceError):                        # nobody can have entered such an address but in the file of the settings
            s = service_at(chosen["of"].get(way, {}).get("address", ""))
            th = en = s.name
            told = f"other {'at home' if at_home(urlsplit(s.base).hostname or '') else 'on the internet'}"
    says = (status.get("hearing") or {}).get("says", "")
    if way == "own":
        lines = "คู่บินแปลงเสียงเป็นข้อความเอง", "Khubin itself turns speech into words"
    elif says:
        lines = f"ตอนนี้ {th} แปลงเสียงเป็นข้อความให้ไม่ได้ คู่บินฟังเองแทน", f"{en} does not turn speech into words at the moment. Khubin listens by itself"
    else:
        lines = f"แปลงเสียงเป็นข้อความด้วย {th}", f"Speech is turned into words by {en}"
    return Check(None if says else True, *lines, says, f"Speech recognition by {told}")


async def helper(name: str) -> tuple[dict | None, str]:
    """(what it answers to `hello`, and the driver also what the system lets it do; why it does not work)"""
    notes: list[str] = []
    c = Child(name, [host.python(), "-m", f"khubin.{name}"], on_log=notes.append)
    try:
        await c.start()
        told = dict(await c.call("hello", timeout=25))
        if name == "driver":
            told["allowed"] = await _allowed(c)
        return told, ""
    except (WireError, OSError) as e:
        return None, f"{e} {' | '.join(notes[-3:])}"
    finally:
        await c.stop()


async def _allowed(driver: Child) -> dict:
    try:
        return dict(await driver.call("allowed", timeout=5))
    except WireError:                           # nobody has to be asked here
        return {}


async def helpers() -> list[Check]:
    (drv, drv_err), (ears, ears_err) = await asyncio.gather(helper("driver"), helper("ears"))
    out = []
    if drv:
        out.append(Check(True, "ควบคุมหน้าจอ เมาส์ และคีย์บอร์ดได้", f"Screen, mouse and keyboard ({drv['screen'][0]}x{drv['screen'][1]}, scale {drv.get('scale', 1):g})"))
        a11y = bool(drv.get("a11y"))
        out.append(Check(True if a11y else None, "อ่านชื่อปุ่มจากโปรแกรมได้" if a11y else "โปรแกรมยังไม่บอกชื่อปุ่ม (ใช้งานได้ แต่ถ้าเปิดจะแม่นขึ้น)",
                         "Programs tell the names of their buttons" if a11y else "Programs do not tell the names of their buttons (works without; better with)",
                         "" if a11y else TEXTS["a11y_fix"]))
        out += [Check(False, *TEXTS[f"not_allowed_{what}"], TEXTS[f"not_allowed_{what}_sub"]) for what in ("screen", "control") if drv.get("allowed", {}).get(what) is False]
    else:
        out.append(Check(False, f"ควบคุมหน้าจอไม่ได้: {drv_err}", f"Screen control does not work: {drv_err}"))
    if ears and not ears.get("error"):
        mics = ears.get("mics") or []
        out.append(Check(True if mics else None, f"ไมโครโฟน {len(mics)} ตัว" if mics else "เครื่องนี้ไม่มีไมโครโฟน (พูดผ่านมือถือหรือ Mac ได้)",
                         f"{len(mics)} microphone(s)" if mics else "No microphone here (talk through your phone or Mac instead)"))
        out.append(Check(True, "ฟังเสียงพูดได้", f"Speech recognition ({ears.get('engine', '')})"))
    else:
        why = ears_err or (ears or {}).get("msg") or (ears or {}).get("error")
        out.append(Check(False, f"ระบบฟังเสียงใช้ไม่ได้: {why}", f"Speech recognition does not work: {why}", TEXTS["models_fix"]))
    return out


def eyes() -> Check:
    from .core.eyes import eyes_dir, missing
    bad = missing(eyes_dir())
    return Check(not bad, "อ่านตัวหนังสือบนปุ่มก่อนกดได้" if not bad else "ยังอ่านตัวหนังสือบนปุ่มไม่ได้",
                 "Reads the words on a button before pressing it" if not bad else f"Cannot read the words on buttons ({', '.join(bad)} missing)", TEXTS["models_fix"])


def phone() -> Check:
    if not host.tailscale()[0]:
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


def checks(status: dict, running: bool = False) -> list[Check]:
    """status: what the Khubin that runs says of itself. running: it is that one which asks, and knows how its helpers are."""
    first = session()
    return [first, *ai(), hearing(status), *([] if running else asyncio.run(helpers())), eyes(), phone()] if first.ok else [first]


def main() -> int:
    from .cli import status
    thai = Settings()["language"] == "th"
    found = checks(status())
    for c in found:
        print("\n".join(c.lines(thai)))
    bad = [c for c in found if c.ok is False]
    print()
    if bad:
        print(f"ต้องแก้ {len(bad)} อย่าง" if thai else f"{len(bad)} thing(s) to fix")
    else:
        make = load()
        print(("พร้อมใช้งาน" if thai else "Ready") + f" ({make.models[chosen(make, Settings()['model'])]})")
    return 1 if bad else 0
