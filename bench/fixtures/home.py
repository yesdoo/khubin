"""The files in the made-up person's home, and the settings of the programs that start there.

`prepare` puts a virtual home back to exactly this state before every task. It deletes what is in it, so it refuses to
touch any folder that does not carry the marker which bench/desk.py leaves in the homes it makes.
"""
from __future__ import annotations

import csv
import datetime as dt
import functools
import io
import json
import random
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from urllib.parse import quote

from PIL import Image, ImageDraw, ImageFont

from . import content, office

MARKER = ".khubin-bench-home"
# In use by the running desktop, so it stays; everything else in the home is made anew.
KEEP = {MARKER, ".config/dconf", ".config/ibus", ".config/pulse", ".config/user-dirs.dirs", ".config/user-dirs.locale",
        ".config/mimeapps.list", ".local/share/applications", ".local/share/gnome-shell", ".local/share/gvfs-metadata",
        ".cache/ibus", ".cache/fontconfig", ".cache/mesa_shader_cache", ".cache/mesa_shader_cache_db", ".cache/gstreamer-1.0"}
FOLDERS = ("Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos", "Templates", "Public")
TRASH = (".local/share/Trash", ".local/share/Trash/files", ".local/share/Trash/info")

MONTHS = ["มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน", "กรกฎาคม", "สิงหาคม", "กันยายน", "ตุลาคม", "พฤศจิกายน", "ธันวาคม"]
SALES = [128400, 119250, 143900, 98700, 131050, 127800, 139400, 152300, 148650, 161200, 174900, 188350]
MENU = [("Espresso", 60), ("Americano", 65), ("Latte", 75), ("Cappuccino", 75), ("Mocha", 85), ("Thai Tea", 55), ("Matcha Latte", 90),
        ("Croissant", 70), ("Banana Bread", 65)]
MINUTES = """บันทึกประชุมทีม 24 ธันวาคม 2569

1. เปิดตัวสินค้าใหม่วันศุกร์ที่ร้านสาขาพระราม 9
2. ฝนทำป้ายหน้าร้านให้เสร็จก่อนวันศุกร์
3. อ้อมนัดช่างแอร์มาล้างเครื่อง
4. ประชุมครั้งหน้าวันศุกร์ เวลา 10:00 น.

ผู้เข้าประชุม: ณภัทร วิชัย อ้อม ฝน สมชาย
"""
QUOTATION = """ใบเสนอราคา เลขที่ QT-0912
ลูกค้า: โรงแรมริมปิง

เมล็ดกาแฟคั่วกลาง 20 กก. x 780 = 15,600
เครื่องบดกาแฟ 1 เครื่อง x 9,500 = 9,500
กระดาษกรอง 10 แพ็ก x 180 = 1,800

รวมทั้งสิ้น 26,900 บาท
ยืนราคา 30 วัน
"""
LETTER = ["ที่ บร. 118/2569", "25 ธันวาคม 2569", "", "เรื่อง ขอเชิญร่วมงานเลี้ยงปีใหม่", "เรียน คุณ[ชื่อลูกค้า]", "",
          "บริษัท บ้านเรา จำกัด ขอเรียนเชิญท่านร่วมงานเลี้ยงขอบคุณลูกค้า ในวันที่ 9 มกราคม 2570 เวลา 18:00 น. ณ ร้านสาขาพระราม 9", "",
          "ขอแสดงความนับถือ", "ณภัทร วงศ์สว่าง"]
PLAN = """แผนงานไตรมาส 1
- ปรับเมนูหน้าร้าน (ฝน)
- ทำระบบสมาชิก (สมชาย)
- ออกบูธงานกาแฟเชียงใหม่ 14-16 กุมภาพันธ์ (ณภัทร อ้อม)
"""


def is_bench_home(home: Path) -> bool:
    return (home / MARKER).is_file() and home.resolve() != Path.home().resolve()


def wipe(home: Path) -> None:
    """Empty the home, except for what the running desktop holds open."""
    if not is_bench_home(home):
        raise ValueError(f"{home} is not a home made by the test bench; nothing was deleted")

    def clear(folder: Path, name: str) -> None:
        for p in folder.iterdir():
            rel = f"{name}{p.name}"
            if rel in KEEP:
                continue
            if p.is_dir() and not p.is_symlink() and (any(k.startswith(rel + "/") for k in KEEP) or rel in FOLDERS + TRASH):
                clear(p, rel + "/")             # the folder itself stays: the desktop watches it
            elif p.is_dir() and not p.is_symlink():
                shutil.rmtree(p, ignore_errors=True)
            else:
                p.unlink(missing_ok=True)
    clear(home, "")


def prepare(home: Path, site_url: str = "") -> None:
    wipe(home)
    files(home)
    _chrome(home, site_url)
    _libreoffice(home)


# ------------------------------------------------------------------ the person's own files


def files(home: Path) -> None:
    for f in FOLDERS:
        (home / f).mkdir(parents=True, exist_ok=True)
    docs, down, pics = home / "Documents", home / "Downloads", home / "Pictures"
    (docs / "บันทึกประชุม.txt").write_text(MINUTES)
    (docs / "notes.txt").write_text("รหัส wifi ร้าน: ถามอ้อม\nBuy printer paper\nโทรหาคุณเคนจิเรื่องตัวอย่างสินค้า\n")
    (docs / "ใบเสนอราคา.txt").write_text(QUOTATION)
    (docs / "customers.csv").write_text(_csv([["name", "province", "phone"], *(
        [c, content.PROVINCES[i * 3 % len(content.PROVINCES)], f"08{i % 10}-{300 + i * 7}-{4000 + i * 131}"]
        for i, c in enumerate(content.CUSTOMERS))]))
    (docs / "sales.csv").write_text(_csv(sales_rows()))
    office.write_xlsx(docs / "ยอดขายรายเดือน.xlsx", [["เดือน", "ยอดขาย (บาท)"], *map(list, zip(MONTHS, SALES)), ["รวม"]], "ยอดขาย")
    office.write_xlsx(docs / "menu.xlsx", [["Item", "Price"], *map(list, MENU)], "Menu")
    office.write_odt(docs / "จดหมายเชิญ.odt", LETTER)
    (docs / "โครงการ").mkdir(exist_ok=True)
    (docs / "โครงการ/แผนไตรมาส 1.txt").write_text(PLAN)
    bills = docs / "ใบเสร็จ"
    bills.mkdir(exist_ok=True)
    for name, title, amount in (("ค่าไฟ-ธันวาคม.png", "ค่าไฟฟ้า", "2,846.50"), ("ค่าน้ำ-ธันวาคม.png", "ค่าน้ำประปา", "412.00"),
                                ("อินเทอร์เน็ต-ธันวาคม.png", "ค่าอินเทอร์เน็ต", "799.00")):
        (bills / name).write_bytes(_encoded(receipt, "PNG", title, amount))

    for i, seed in enumerate((3, 8, 21)):
        (down / f"IMG_{2031 + i}.jpg").write_bytes(_encoded(landscape, "JPEG", seed))
    (down / "screenshot-2026-12-20.png").write_bytes(_encoded(landscape, "PNG", 40, (900, 560)))
    (down / "invoice-4471.pdf").write_bytes(pdf("Invoice 4471", "Total due: 12,400.00 THB"))
    (down / "setup-notes.txt").write_text("1. unzip\n2. run the installer\n3. restart\n")
    (down / "draft-old.txt").write_text("old draft, not needed any more\n")
    (down / "price-list.csv").write_text(_csv([["item", "price"], *MENU]))
    (down / "old").mkdir(exist_ok=True)
    for n in ("a.log", "b.log", "c.log"):
        (down / "old" / n).write_text("nothing to see here\n")
    (pics / "วิวดอยหลวง.jpg").write_bytes(_encoded(landscape, "JPEG", 77))
    (pics / "ปกเว็บ.png").write_bytes(_encoded(landscape, "PNG", 5, (1600, 900)))
    (home / "Desktop/สิ่งที่ต้องทำ.txt").write_text("- จ่ายค่าไฟ\n- ส่งใบเสร็จให้บัญชี\n- จองรถตู้ไปงานเชียงใหม่\n")
    trash(home, "ร่างสัญญาเก่า.txt", "ฉบับร่าง ยกเลิกแล้ว\n")
    trash(home, "IMG_1999.jpg", "not really a picture")


def sales_rows() -> list[list]:
    """Heading and 240 sales, the same every time."""
    rnd = random.Random(240)
    day = dt.date(2026, 10, 1)
    return [["date", "branch", "amount"], *([(day + dt.timedelta(days=i // 3)).isoformat(), rnd.choice(["พระราม 9", "เชียงใหม่", "ขอนแก่น"]),
                                             rnd.randrange(20, 900) * 5] for i in range(240))]


def _csv(rows: list) -> str:
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(rows)
    return out.getvalue()


def trash(home: Path, name: str, text: str) -> None:
    """Put a file into the wastebasket the way the desktop does it."""
    base = home / ".local/share/Trash"
    (base / "files").mkdir(parents=True, exist_ok=True)
    (base / "info").mkdir(exist_ok=True)
    (base / "files" / name).write_text(text)
    when = dt.datetime.now().isoformat(timespec="seconds")
    (base / "info" / f"{name}.trashinfo").write_text(
        f"[Trash Info]\nPath={quote(str(home / 'Documents' / name))}\nDeletionDate={when}\n")


def trashed(home: Path) -> list[str]:
    folder = home / ".local/share/Trash/files"
    return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []


# ------------------------------------------------------------------ pictures and paper


@functools.lru_cache
def _encoded(draw: Callable[..., Image.Image], kind: str, *args: object) -> bytes:
    """A finished picture file. Drawn once: the home is made anew before every task."""
    out = io.BytesIO()
    draw(*args).save(out, kind)
    return out.getvalue()


def landscape(seed: int, size: tuple[int, int] = (1200, 800)) -> Image.Image:
    """Hills in the evening: cheap to draw, and every seed looks different."""
    rnd = random.Random(seed)
    w, h = size
    top, low = ((rnd.randrange(60, 130), rnd.randrange(90, 160), 200), (250, rnd.randrange(170, 215), rnd.randrange(120, 170)))
    sky = Image.new("RGB", (1, h))
    for y in range(h):
        sky.putpixel((0, y), tuple(round(a + (b - a) * y / h) for a, b in zip(top, low)))
    pic = sky.resize(size)
    d = ImageDraw.Draw(pic)
    r, x = h // 14, rnd.randrange(w // 5, w * 4 // 5)
    d.ellipse((x - r, h // 3 - r, x + r, h // 3 + r), fill=(255, 240, 205))
    for layer in range(4):
        base, shade = h * (0.5 + 0.12 * layer), 1 - layer * 0.2
        points, y = [(0, h)], base
        for x in range(0, w + 41, 40):
            y += rnd.uniform(-22, 22) + (base - y) * 0.15
            points.append((x, y))
        d.polygon([*points, (w, h)], fill=(round(70 * shade), round(110 * shade), round(95 * shade)))
    return pic


def _font(size: int, thai: bool) -> ImageFont.FreeTypeFont:
    names = ("noto/NotoSansThai-Regular.ttf",) if thai else ("noto/NotoSans-Regular.ttf", "dejavu/DejaVuSans.ttf")
    for n in names:
        path = Path("/usr/share/fonts/truetype") / n
        if path.exists():
            return ImageFont.truetype(str(path), size)
    return ImageFont.load_default(size)


def write(d: ImageDraw.ImageDraw, x: float, y: float, text: str, size: int, fill: str = "#222") -> None:
    """Draw mixed Thai and English text; no single one of the installed fonts has both."""
    for run in re.findall(r"[฀-๿]+|[^฀-๿]+", text):
        font = _font(size, "฀" <= run[0] <= "๿")
        d.text((x, y + size), run, font=font, fill=fill, anchor="ls")
        x += font.getlength(run)


def receipt(title: str, amount: str) -> Image.Image:
    pic = Image.new("RGB", (720, 940), "#fdfdfa")
    d = ImageDraw.Draw(pic)
    write(d, 60, 60, "ใบเสร็จรับเงิน", 44)
    write(d, 60, 130, "เลขที่ 6912-0884    15 ธันวาคม 2569", 22, "#555")
    d.line((60, 190, 660, 190), fill="#bbb", width=2)
    write(d, 60, 230, title, 30)
    write(d, 60, 290, "รอบบิลเดือนธันวาคม 2569", 22, "#555")
    write(d, 60, 360, f"รวมทั้งสิ้น  {amount} บาท", 34)
    d.line((60, 430, 660, 430), fill="#bbb", width=2)
    write(d, 60, 460, "ชำระแล้ว ขอบคุณค่ะ", 24, "#137a3e")
    for i in range(60):
        d.rectangle((60 + i * 10, 760, 63 + i * 10 + i * 7 % 5, 850), fill="#222")
    return pic


def pdf(title: str, line: str) -> bytes:
    """A one-page PDF with two lines of plain English text."""
    stream = f"BT /F1 24 Tf 72 740 Td ({title}) Tj 0 -40 Td /F1 14 Tf ({line}) Tj ET".encode()
    parts = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
             b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
             b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
             b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, starts = b"%PDF-1.4\n", []
    for n, part in enumerate(parts, 1):
        starts.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (n, part)
    table = b"".join(b"%010d 00000 n \n" % s for s in starts)
    return out + b"xref\n0 %d\n0000000000 65535 f \n%strailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(parts) + 1, table, len(parts) + 1, len(out))


# ------------------------------------------------------------------ settings of the programs


SITES = (("mail/", "นกพิราบเมล"), ("shop/", "ดอยดี คอฟฟี่"), ("board/", "กระดานงาน"), ("table/", "รายการสั่งซื้อ"), ("form/", "ใบสมัครอบรม"),
         ("settings/", "ตั้งค่าบัญชี"), ("article/", "นิตยสารกลิ่นกาแฟ"), ("draw/", "กระดาษวาดเล่น"))


def _chrome(home: Path, site_url: str) -> None:
    """A browser that has been in use for a while: no welcome page, large window, bookmarks to the bench's sites."""
    base = home / ".config/google-chrome"
    (base / "Default").mkdir(parents=True, exist_ok=True)
    (base / "First Run").touch()
    (base / "Default/Preferences").write_text(json.dumps({
        "browser": {"has_seen_welcome_page": True, "check_default_browser": False,
                    "window_placement": {"left": 80, "top": 40, "right": 1880, "bottom": 1040, "maximized": True,
                                         "work_area_left": 66, "work_area_top": 32, "work_area_right": 1920, "work_area_bottom": 1080}},
        "bookmark_bar": {"show_on_all_tabs": True, "show_apps_shortcut": False}, "credentials_enable_service": False,
        "profile": {"name": "Napat", "exit_type": "Normal", "password_manager_enabled": False},
        "translate": {"enabled": False}, "signin": {"allowed": False}, "autofill": {"profile_enabled": False, "credit_card_enabled": False}}))
    marks = [{"type": "url", "id": str(10 + i), "name": name, "url": site_url + path} for i, (path, name) in enumerate(SITES)]
    folder = {"type": "folder", "children": []}
    (base / "Default/Bookmarks").write_text(json.dumps({"version": 1, "roots": {
        "bookmark_bar": {**folder, "id": "1", "name": "Bookmarks bar", "children": marks if site_url else []},
        "other": {**folder, "id": "2", "name": "Other bookmarks"}, "synced": {**folder, "id": "3", "name": "Mobile bookmarks"}}}))


def _libreoffice(home: Path) -> None:
    """Without the tip of the day and the "what is new" bar that a first start shows."""
    def item(path: str, name: str, value: object) -> str:
        return (f'<item oor:path="/org.openoffice.{path}"><prop oor:name="{name}" oor:op="fuse"><value>{value}</value></prop></item>')
    now = int(dt.datetime.now().timestamp())
    items = [item("Office.Common/Misc", "ShowTipOfTheDay", "false"), item("Office.Common/Misc", "FirstRun", "false"),
             item("Setup/Product", "ooSetupLastVersion", _lo_version()), item("Setup/Product", "LastTimeGetInvolvedShown", now),
             item("Setup/Product", "LastTimeDonateShown", now), item("Setup/Product", "WhatsNew", "false"),
             item("Setup/Product", "WhatsNewDialog", "false")]
    folder = home / ".config/libreoffice/4/user"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "registrymodifications.xcu").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<oor:items xmlns:oor="http://openoffice.org/2001/registry" '
        'xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">\n' + "\n".join(items) + "\n</oor:items>\n")


def _lo_version() -> str:
    """The installed version, such as 24.2. A profile that remembers another one is greeted with release notes."""
    r = subprocess.run(["dpkg-query", "-W", "-f", "${Version}", "libreoffice-core"], capture_output=True, text=True, timeout=10)
    m = re.search(r"(?:^|:)(\d+\.\d+)", r.stdout)
    return m.group(1) if m else "24.2"
