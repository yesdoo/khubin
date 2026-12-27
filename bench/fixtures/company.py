"""The papers of a small automation company, for the tasks in tasks/held_desk.py: price lists, debtors, an invoice as a scan,
photos of a building site. Everything in them is made up."""
from __future__ import annotations

import io
import os
import time
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw

from . import home, office
from .office import Cell

NAME = "นอร์ทไลน์ ออโตเมชั่น"

# name, cost, price
PRICES = [("PLC FX5U-32M", 9800, 11900), ("HMI GT2107", 8450, 10600), ("Inverter FR-D720", 4120, 5350), ("Servo MR-JE-40A", 11200, 13900),
          ("Proximity Sensor E2E", 410, 650), ("Photo Sensor E3Z", 1240, 1850), ("Relay MY2N", 92, 145), ("Power Supply S8FS", 1180, 1590),
          ("Safety Relay G9SE", 3350, 4290)]
PRICE_LIST = [["รหัส", "รายการ", "ทุน", "ราคาขาย", "กำไร"], *([f"P-{101 + i}", name, cost, price] for i, (name, cost, price) in enumerate(PRICES))]

# customer, province, bought this year
CUSTOMERS = [("สยามเทค ซัพพลาย", "ชลบุรี", 184500), ("ไทยแพ็คกิ้ง", "สมุทรปราการ", 96200), ("เอเชียเพาเวอร์", "ระยอง", 412300), ("ริมปิงฟู้ด", "เชียงใหม่", 58750),
             ("ศิริโลหะกิจ", "ชลบุรี", 233900), ("กรีนวอเตอร์", "นนทบุรี", 31400), ("ทีเอสพลาสติก", "ปทุมธานี", 305100), ("บางปูเคมี", "สมุทรปราการ", 142800),
             ("นครหลวงกระดาษ", "อยุธยา", 77650), ("อีสานน้ำตาล", "ขอนแก่น", 268000)]


def customers(rows: list[tuple] = CUSTOMERS) -> list[list]:
    """With the sum below them."""
    return [["ลูกค้า", "จังหวัด", "ยอดซื้อ"], *map(list, rows), ["รวม", None, Cell(sum(r[2] for r in rows), f"SUM(C2:C{len(rows) + 1})")]]


SPARES = [("สายพาน HTD 5M", 1284.5), ("มอเตอร์ 3 เฟส 5.5 kW", 18750), ("ชุดเกียร์ทด 1:30", 24600.75), ("กระบอกลม 50x200", 3180), ("โซลินอยด์วาล์ว 5/2", 1420.25),
          ("ตู้คอนโทรล 800x600", 9650), ("สาย Encoder 10 ม.", 2075.5), ("แบริ่ง 6205", 118), ("พัดลมระบายอากาศ", 645), ("เบรกเกอร์ 3P 100A", 4390),
          ("หม้อแปลง 1 kVA", 5225), ("ทั้งหมดของสายพานลำเลียง L2", 1386400)]

ORDER = [("Proximity Sensor E2E", 10, 650), ("Photo Sensor E3Z", 4, 1850), ("Relay MY2N", 20, 145), ("Inverter FR-D720", 2, 5350)]


def order(rows: list[tuple] = ORDER) -> list[list]:
    """A purchase order whose sums are formulas."""
    lines = [[n, qty, price, Cell(qty * price, f"B{r}*C{r}")] for r, (n, qty, price) in enumerate(rows, 2)]
    return [["รายการ", "จำนวน", "ราคาต่อหน่วย", "รวม"], *lines, ["รวมทั้งสิ้น", None, None, Cell(sum(q * p for _, q, p in rows), f"SUM(D2:D{len(rows) + 1})")]]


# number, customer, amount, due, whether it is paid
DEBTORS = [("IV-6910-021", "ไทยแพ็คกิ้ง", 96000, "15/11/2569", True), ("IV-6910-034", "สยามเทค ซัพพลาย", 48500, "20/11/2569", False),
           ("IV-6911-002", "ริมปิงฟู้ด", 12750, "01/12/2569", True), ("IV-6911-009", "เอเชียเพาเวอร์", 76000, "04/12/2569", False),
           ("IV-6911-015", "ศิริโลหะกิจ", 23900, "09/12/2569", False), ("IV-6911-020", "กรีนวอเตอร์", 31400, "12/12/2569", True),
           ("IV-6911-027", "ทีเอสพลาสติก", 54200, "18/12/2569", True), ("IV-6911-031", "สยามเทค ซัพพลาย", 39000, "22/12/2569", False),
           ("IV-6912-003", "บางปูเคมี", 18600, "05/01/2570", True)]
DEBTOR_LIST = [["เลขที่", "ลูกค้า", "ยอดเงิน", "ครบกำหนด", "สถานะ"], *([n, c, a, due, "จ่ายแล้ว" if paid else "ค้างชำระ"] for n, c, a, due, paid in DEBTORS)]

OFFERS = [["ผู้ขาย", "ราคาต่อตัว", "ค่าส่ง", "สั่งขั้นต่ำ (ตัว)", "ส่งภายใน"], ["เอสพี เซนเซอร์", 118, 600, 1, "3 วัน"], ["ไทยออโต้", 125, 0, 10, "7 วัน"],
          ["โกลบอลพาร์ท", 109, 0, 100, "14 วัน"]]

_PEOPLE = ("นก", "โอ๊ต", "บอย", "แป้ง")
ISSUED = [["วันที่", "รายการ", "ผู้เบิก", "มูลค่า"], *([f"{1 + i * 26 // 64:02}/12/2569", SPARES[i * 5 % 11][0], _PEOPLE[i * 7 % 4], 85 + i * i * 37 % 1900 + i % 3 * 0.5]
                                                    for i in range(64))]

TRANSFER = [["รายการ", "จำนวน", "ราคา", "รวม"], ["PLC FX5U-32M", 1, 11900, Cell(11900, "B2*C2")], ["HMI GT2107", 1, 10600, Cell(10600, "B3*C3")],
            ["ค่าติดตั้งและเขียนโปรแกรม", 1, 21350, Cell(21350, "B4*C4")], ["รวมเป็นเงิน", None, None, Cell(43850, "SUM(D2:D4)")],
            ["ภาษีมูลค่าเพิ่ม 7%", None, None, Cell(3069.5, "ROUND(D5*0.07,2)")], ["หัก ณ ที่จ่าย 3%", None, None, Cell(1315.5, "ROUND(D5*0.03,2)")],
            ["ยอดโอนจริง", None, None, Cell(45604, "D5+D6-D7")]]

PAID = [["เลขที่", "ผู้ขาย", "ยอดโอน"], ["INV-6911-077", "ไทยออโต้", 6250], ["INV-6911-102", "โกลบอลพาร์ท", 10900], ["INV-6912-004", "เอสพี เซนเซอร์", 12400]]
INVOICE = ("INV-6912-118", "เมกะคอนโทรล", 45604.0)

TODO = ["งานสัปดาห์นี้", "", "- โทรตามใบเสนอราคา สยามเทค (เสร็จแล้ว)", "- ส่งแบบตู้ให้ช่างบอย", "- ตรวจรับของ PO-6912-031 (เสร็จแล้ว)", "- นัดติดตั้งไลน์ 3 บางนา (รอลูกค้ายืนยัน)",
        "- ทำใบเบิกสายไฟ VCT (เสร็จแล้ว)", "- สั่งเซนเซอร์สำรอง (ยังไม่เสร็จ)", "- คืนเครื่องวัดที่ยืมมา (เสร็จแล้ว)", "- สรุปค่าน้ำมันเดือนธันวาคม"]

LOG = "\n".join([*(f"2026-12-24 08:{i // 60:02}:{i % 60:02} INFO  station {1 + i % 6}: {('ping ok', 'firmware 2.14 ok', 'config loaded', 'io map ok')[i % 4]}" for i in range(287)),
                 "2026-12-24 08:04:47 ERROR station 4: cannot open COM3, RS485 line is down (E-4071)", "2026-12-24 08:04:47 INFO  station 4: skipped",
                 *(f"2026-12-24 08:{(i + 289) // 60:02}:{(i + 289) % 60:02} INFO  station {1 + i % 6}: {('ping ok', 'config loaded')[i % 2]}" for i in range(110)),
                 "2026-12-24 08:06:40 WARN  finished with 1 problem"]) + "\n"

CONFIG = "[serial]\nport=/dev/ttyUSB0\nbaudrate=9600\nparity=N\n\n[network]\nhost=192.168.10.21\nport=502\n"

SETUP = """#!/bin/bash
echo "== ตั้งค่าเครื่องหน้าไลน์ =="
read -p "ชื่อเครื่อง: " name
read -p "พอร์ต [8080]: " port
port=${port:-8080}
read -p "บันทึกการตั้งค่าไหม (y/n): " answer
if [ "$answer" = y ]; then
    printf 'name=%s\\nport=%s\\n' "$name" "$port" > ~/Documents/machine.conf
    echo "บันทึกแล้ว"
else
    echo "ไม่ได้บันทึก"
fi
"""

# title, lines, background
SLIDES = [(NAME, ["สรุปผลงานปี 2569"], "#1f4e79"), ("ทีมงาน", ["ฝ่ายขาย 4 คน", "ช่างติดตั้ง 6 คน"], "#2e7d32"), ("ขอบคุณครับ", ["ถาม-ตอบ"], "#8e2424")]

LETTER = ["ที่ นล. 041/2569", "24 ธันวาคม 2569", "", "เรื่อง แจ้งกำหนดการติดตั้งไลน์ 3", "เรียน คุณศิริพร ศิริโลหะกิจ", "",
          f"ตามที่บริษัทของท่านได้สั่งซื้อระบบควบคุมจาก {NAME} นั้น ทีมช่างจะเข้าติดตั้งในวันที่ 11 ถึง 13 มกราคม 2570 เวลา 09:00 น.", "",
          "ขอแสดงความนับถือ", "ก้องภพ ฝ่ายจัดซื้อ"]


# ------------------------------------------------------------------ files that are made


def sheet(path: Path, rows: list[list], name: str = "Sheet1") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    office.write_xlsx(path, rows, name)


def sized(path: Path, megabytes: float) -> None:
    """A file that says it is so large, without taking the room."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.truncate(round(megabytes * 1e6))


def aged(path: Path, days: float) -> None:
    t = time.time() - days * 86400
    os.utime(path, (t, t))


def photo(path: Path, seed: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(home._encoded(home.landscape, "JPEG", seed, (900, 600)))


def drawings(path: Path) -> None:
    """An archive with two files in a folder of its own."""
    out = io.BytesIO()
    home.landscape(12, (700, 460)).save(out, "PNG")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("แบบตู้คอนโทรล/ผังสายไฟ.png", out.getvalue())
        z.writestr("แบบตู้คอนโทรล/รายการอุปกรณ์.csv", "item,qty\nPLC,1\nRelay,12\n")


def bill(title: str, amount: str) -> Image.Image:
    return home.receipt(title, amount)


def invoice(path: Path) -> None:
    """Two scanned pages. What has to be paid, and until when, stands on the second one."""
    pages = [Image.new("RGB", (1240, 1754), "#fbfaf6") for _ in range(2)]
    d = ImageDraw.Draw(pages[0])
    home.write(d, 90, 90, "ใบแจ้งหนี้", 60)
    home.write(d, 90, 190, f"บริษัท {INVOICE[1]} จำกัด", 34)
    home.write(d, 90, 270, f"เลขที่ {INVOICE[0]}        วันที่ 8 ธันวาคม 2569", 28, "#333")
    home.write(d, 90, 320, f"ลูกค้า: {NAME}", 28, "#333")
    for r, (what, qty, price) in enumerate([("รายการ", "จำนวน", "ราคา"), ("PLC FX5U-32M", "1", "11,900.00"), ("HMI GT2107", "1", "10,600.00"),
                                            ("ค่าติดตั้งและเขียนโปรแกรม", "1", "21,350.00"), ("รวมเป็นเงิน", "", "43,850.00")]):
        y = 440 + 62 * r
        d.line((90, y - 12, 1150, y - 12), fill="#bbb", width=2)
        home.write(d, 100, y, what, 26)
        home.write(d, 760, y, qty, 26)
        home.write(d, 960, y, price, 26)
    home.write(d, 90, 840, "ภาษี หัก ณ ที่จ่าย และเงื่อนไขการชำระเงิน อยู่หน้าถัดไป", 24, "#666")
    home.write(d, 1080, 1660, "1 / 2", 22, "#666")
    d = ImageDraw.Draw(pages[1])
    home.write(d, 90, 90, f"ใบแจ้งหนี้ {INVOICE[0]} (ต่อ)", 34)
    for r, (what, amount) in enumerate([("รวมเป็นเงิน", "43,850.00"), ("ภาษีมูลค่าเพิ่ม 7%", "3,069.50"), ("รวมทั้งสิ้น", "46,919.50"),
                                        ("หัก ณ ที่จ่าย 3%", "-1,315.50"), ("ยอดโอนจริง", "45,604.00")]):
        home.write(d, 100, 220 + 58 * r, what, 28)
        home.write(d, 860, 220 + 58 * r, amount, 28)
    home.write(d, 90, 600, "กำหนดชำระ: 30 วันนับจากวันที่ในใบแจ้งหนี้", 26)
    home.write(d, 1080, 1660, "2 / 2", 22, "#666")
    pages[0].save(path, "PDF", resolution=150, save_all=True, append_images=pages[1:])
