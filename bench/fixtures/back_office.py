"""The web applications of a small automation company: purchasing, quotations, rooms, stock, rights and so on.

Built like those that people really work with all day: every row has the same buttons, dates can only be picked with the
mouse, menus open on hover, boxes to tick are plain pictures, lists load while one scrolls. As in apps.py, a page only
draws; what is done to it is done here. All people and firms are made up, and many of them have names that look alike.
"""
from __future__ import annotations

import copy
import random
import re
from typing import Any, Callable

from .refused import Refused

State = dict[str, Any]
Act = Callable[[State, dict], "dict | None"]

DRAFT, WAITING, APPROVED, RECEIVED, CALLED_OFF = "ร่าง", "รออนุมัติ", "อนุมัติแล้ว", "รับของแล้ว", "ยกเลิก"
LIMIT = 50_000              # baht; what the person may approve
VENDORS = ("ดอยนิวเมติก", "ลูกยางสตีล", "ม่อนเซนเซอร์", "อุดมสายไฟ", "ฟ้าใสคอนโทรล", "เกียร์ทองเบลท์", "นกเงือกเซอร์วิส")
BUYERS = ("ก้องภพ อินทร", "พิมพ์ใจ รักษ์ไทย", "สมชาย ใจเย็น", "สมชาย แสงทอง")
# number: vendor, buyer, due, amount, status. All others come out of a fixed throw of the dice, and none of those waits.
ORDERS = {
    249: ("ลูกยางสตีล", "ก้องภพ อินทร", "2027-01-18", 7_400, DRAFT),
    247: ("นกเงือกเซอร์โว", "ก้องภพ อินทร", "2027-01-15", 12_400, WAITING),
    244: ("ฟ้าใสคอนโทรล", "พิมพ์ใจ รักษ์ไทย", "2027-01-22", 182_000, WAITING),
    243: ("นกเงือกเซอร์วิส", "พิมพ์ใจ รักษ์ไทย", "2027-01-14", 5_600, WAITING),
    241: ("นกเงือกเซอร์โว", "พิมพ์ใจ รักษ์ไทย", "2027-01-29", 3_300, DRAFT),
    238: ("ม่อนเซนเซอร์", "สมชาย ใจเย็น", "2027-01-12", 9_800, WAITING),
    236: ("นกเงือกเซอร์โว", "ก้องภพ อินทร", "2027-01-06", 21_000, APPROVED),
    235: ("อุดมสายไฟ", "สมชาย แสงทอง", "2027-01-13", 14_250, WAITING),
    231: ("ดอยนิวเมติก", "พิมพ์ใจ รักษ์ไทย", "2027-01-08", 18_900, WAITING),
    229: ("นกเงือกเซอร์โว", "พิมพ์ใจ รักษ์ไทย", "2027-01-20", 8_950, WAITING),
    226: ("นกเงือกเซอร์วิส", "ก้องภพ อินทร", "2027-01-19", 4_200, WAITING),
    222: ("เกียร์ทองเบลท์", "ก้องภพ อินทร", "2027-01-25", 2_150, DRAFT),
    219: ("นกเงือกเซอร์โว", "พิมพ์ใจ รักษ์ไทย", "2026-12-30", 6_700, APPROVED),
    213: ("ดอยนิวเมติก", "ก้องภพ อินทร", "2027-01-11", 16_300, WAITING),
    204: ("นกเงือกเซอร์โว", "ก้องภพ อินทร", "2027-01-05", 31_200, WAITING),
    198: ("อุดมสายไฟ", "พิมพ์ใจ รักษ์ไทย", "2026-12-10", 5_250, RECEIVED),
    189: ("อุดมสายไฟ", "ก้องภพ อินทร", "2026-12-02", 7_850, RECEIVED),
}


def purchase_orders() -> list[dict]:
    dice, rows = random.Random(7), []
    for n in range(252, 186, -1):
        vendor, buyer, due, amount, status = ORDERS.get(n) or (
            dice.choice(VENDORS), dice.choice(BUYERS), f"2026-12-{dice.randint(1, 28):02d}", 50 * dice.randint(20, 900),
            dice.choices((APPROVED, RECEIVED, CALLED_OFF), (4, 7, 1))[0])
        rows.append({"id": f"PO-0{n}", "vendor": vendor, "buyer": buyer, "due": due, "amount": amount, "status": status, "archived": False, "note": ""})
    return rows


CUSTOMERS = [
    {"id": "c1", "name": "ไร่ชาภูผา จำกัด (สำนักงานใหญ่)", "people": ["คุณมาลี", "คุณธงชัย"]},
    {"id": "c2", "name": "ไร่ชาภูผา จำกัด (สาขาแม่จัน)", "people": ["คุณมาลิน", "คุณอำพล", "คุณอำไพ"]},
    {"id": "c3", "name": "โรงสีข้าวทองคำ", "people": ["คุณสุเทพ"]},
    {"id": "c4", "name": "โรงสีข้าวทองใบ", "people": ["คุณวารุณี", "คุณเดชา"]},
    {"id": "c5", "name": "โรงน้ำแข็งสุขใจ", "people": ["คุณประเสริฐ"]},
    {"id": "c6", "name": "ครัวกลางอิ่มอร่อย", "people": ["คุณนิดา", "คุณนิตยา"]},
]
PRODUCTS = [
    {"id": "px30", "name": "เซนเซอร์ PX-30", "unit": "ตัว", "price": 890}, {"id": "px300", "name": "เซนเซอร์ PX-300", "unit": "ตัว", "price": 2_450},
    {"id": "px30n", "name": "เซนเซอร์ PX-30N", "unit": "ตัว", "price": 940}, {"id": "sv400", "name": "เซอร์โวมอเตอร์ 400W", "unit": "ตัว", "price": 12_600},
    {"id": "sv750", "name": "เซอร์โวมอเตอร์ 750W", "unit": "ตัว", "price": 16_900}, {"id": "rl08", "name": "รีเลย์ RL-08", "unit": "ตัว", "price": 185},
    {"id": "travel", "name": "ค่าเดินทาง", "unit": "ครั้ง", "price": 1_500}, {"id": "fit", "name": "ค่าติดตั้ง", "unit": "วัน", "price": 4_500},
]
PLACES = {"กรุงเทพมหานคร": ["บางนา", "จตุจักร", "ห้วยขวาง"], "ชลบุรี": ["เมืองชลบุรี", "บางละมุง", "ศรีราชา"], "เชียงราย": ["เมืองเชียงราย", "เชียงแสน", "แม่จัน", "แม่สาย"],
          "เชียงใหม่": ["เมืองเชียงใหม่", "แม่ริม", "แม่แตง", "สันทราย"], "ลำพูน": ["เมืองลำพูน", "แม่ทา"]}
QUOTE = {"customer": "", "person": "", "subject": "", "lines": [], "discount": 0, "province": "", "district": "", "date": "", "pay": "", "invoice": False, "remark": ""}

ROOMS = [{"id": "big", "name": "ห้องใหญ่", "seats": 12}, {"id": "small", "name": "ห้องเล็ก", "seats": 4}, {"id": "class", "name": "ห้องอบรม", "seats": 24}]
# day: how many days from today. Hours as numbers, 13.5 is half past one.
BOOKINGS = [
    {"id": "b1", "day": 0, "room": "big", "from": 9.5, "to": 12, "title": "ตรวจรับงานไร่ชา", "who": "ก้องภพ"},
    {"id": "b2", "day": 0, "room": "big", "from": 14, "to": 15.5, "title": "ประชุมทีมขาย", "who": "พิมพ์ใจ"},
    {"id": "b3", "day": 0, "room": "small", "from": 9, "to": 10, "title": "สัมภาษณ์งาน", "who": "อ้อม"},
    {"id": "b4", "day": 0, "room": "class", "from": 13, "to": 17, "title": "อบรมช่างใหม่", "who": "สมชาย"},
    {"id": "b5", "day": 1, "room": "small", "from": 10, "to": 11.5, "title": "คุยงบการตลาด", "who": "พิมพ์ใจ"},
    {"id": "b6", "day": 1, "room": "big", "from": 13, "to": 16, "title": "ประชุมฝ่ายช่าง", "who": "ก้องภพ"},
    {"id": "b7", "day": 2, "room": "class", "from": 9, "to": 12, "title": "อบรมความปลอดภัย", "who": "อ้อม"},
]


def stock() -> list[dict]:
    """148 things on the shelves, group after group. Those that the tasks speak of lie deep in the list."""
    dice, out = random.Random(3), []
    kinds = {
        "สายไฟและสายแพ": [f"สายไฟ VSF {a} ตร.มม. สี{c}" for a in ("0.75", "1.0", "1.5", "2.5") for c in ("ดำ", "แดง", "น้ำเงิน", "เขียวเหลือง")] + [f"สายแพ AWG{n}" for n in (18, 20, 22, 24, 26, 28)],
        "นิวเมติก": [f"กระบอกลม Ø{d}x{s}" for d in (20, 25, 32, 40) for s in (50, 75, 100, 125)] + [f"ข้อต่อลม PC{d}-0{n}" for d in (4, 6, 8, 10) for n in (1, 2, 3)],
        "มอเตอร์และเกียร์": [f"เซอร์โวมอเตอร์ {w}W" for w in (100, 200, 400, 750)] + [f"อินเวอร์เตอร์ {k} kW" for k in ("0.4", "0.75", "1.5", "2.2", "3.7")] + [f"เกียร์ทด 1:{r}" for r in (5, 10, 15, 20, 30, 50)],
        "เซนเซอร์": [f"เซนเซอร์ {n}" for n in ("PX-10", "PX-20", "PX-3", "PX-300", "PX-30N", "PX-30", "PX-31", "PX-40", "PX-50", "TM-10", "TM-20", "FS-100", "FS-110", "LV-7", "LV-9")],
        "รีเลย์และคอนแทคเตอร์": [f"รีเลย์ RL-{n:02d}" for n in (2, 4, 6, 8, 12, 14, 18, 80)] + [f"คอนแทคเตอร์ CT-{n}" for n in (9, 12, 18, 25, 32, 40)] + [f"เบรกเกอร์ {n}A" for n in (6, 10, 16, 20, 32)],
        "ตู้และราง": [f"รางวายดัก {a}x{b}" for a in (25, 40, 60) for b in (40, 60, 80)] + [f"ตู้คอนโทรล {n}x{m}" for n in (40, 60, 80) for m in (30, 40, 60)],
        "น็อตและสกรู": [f"น็อต M{d}x{n}" for d in (3, 4, 5, 6, 8) for n in (10, 16, 20, 25, 30)] + [f"แหวนสปริง M{d}" for d in (3, 4, 5, 6, 8, 10)],
    }
    for kind, names in kinds.items():
        for n in names:
            out.append({"id": f"s{len(out) + 1}", "kind": kind, "name": n, "shelf": f"{'ABCDEFG'[list(kinds).index(kind)]}{dice.randint(1, 9)}-{dice.randint(1, 6)}",
                        "have": dice.randint(4, 60) * (10 if kind == "น็อตและสกรู" else 1), "lot": f"L{dice.randint(24, 26)}{dice.randint(1, 12):02d}-{dice.choice('BCDFGHKMPRTX')}{dice.randint(1000, 9999)}"})
    return out


def jobs() -> list[dict]:
    first = [("ร้านก๋วยเตี๋ยวเรือลุงหนวด", "ตู้แช่ไม่เย็น"), ("โรงน้ำแข็งสุขใจ", "สายพานลำเลียงหยุดเอง"), ("โรงน้ำแข็งสุขสันต์", "ปั๊มน้ำเสียงดัง"), ("ครัวกลางอิ่มอร่อย", "ปั๊มลมรั่ว"),
             ("ไร่ชาภูผา (สาขาแม่จัน)", "เครื่องบรรจุเตือน E-14"), ("โรงสีข้าวทองใบ", "เซนเซอร์วัดระดับไม่อ่าน")]
    return [{"id": f"j{n}", "who": who, "what": what, "status": "new", "by": "", "result": "", "hours": 1} for n, (who, what) in enumerate(first, 1)]


MORE_JOBS = [("ร้านซักรีดฟองฟู่", "เครื่องอบไม่ร้อน"), ("โรงเรียนบ้านห้วยใส", "ปั๊มน้ำไม่ทำงาน"), ("ตลาดสดเจ้าพระยา", "ไฟตู้คอนโทรลดับ"), ("ฟาร์มเห็ดป่าสัก", "เครื่องพ่นหมอกตัน"),
             ("อู่ช่างเอก", "ลิฟต์ยกรถค้าง"), ("ร้านขนมปังหอมกรุ่น", "มอเตอร์เครื่องนวดหยุด"), ("หอพักสบายใจ", "ปั๊มแรงดันเดินไม่หยุด")]
TECHNICIANS = ["ก้องภพ อินทร", "ก้องเกียรติ พงษ์ดี", "สมชาย ใจเย็น", "สมชาย แสงทอง", "ชูศักดิ์ นาคำ"]

NOTICE = """<p>แจ้งทีมช่างทุกคน</p><p>งานติดตั้งที่ไร่ชาภูผาเลื่อนมาเป็นวันพุธหน้า เวลา 10 โมง ด่วนมาก ใครติดคิวอื่นให้รีบบอกก้องภพ</p>\
<p>ของที่ต้องเตรียมไปมีดังนี้</p><p>เซนเซอร์ PX-30 สิบตัว</p><p>สายแพ AWG24 สองม้วน</p><p>บันไดอลูมิเนียม</p>"""

DEAL_COLUMNS = ("new", "talked", "quoted", "bargaining", "won", "lost")
DEALS = {
    "new": [("d1", "ระบบสายพานลำเลียง", "โรงสีข้าวทองคำ", 420_000), ("d2", "เปลี่ยนเซนเซอร์ทั้งไลน์", "โรงน้ำแข็งสุขใจ", 48_000)],
    "talked": [("d3", "ตู้คอนโทรลห้องเย็น", "ครัวกลางอิ่มอร่อย", 155_000), ("d4", "อบรมช่างซ่อมบำรุง", "โรงเรียนบ้านห้วยใส", 24_000)],
    "quoted": [("d5", "เครื่องแพ็กชาอัตโนมัติ", "ไร่ชาภูผา", 890_000), ("d6", "ระบบชั่งน้ำหนัก", "โรงสีข้าวทองใบ", 96_000), ("d7", "ระบบชั่งน้ำหนักรถ", "โรงสีข้าวทองคำ", 215_000)],
    "bargaining": [("d8", "ปรับปรุงปั๊มลม", "โรงน้ำแข็งสุขสันต์", 62_000)],
    "won": [("d9", "ซ่อมบำรุงรายปี", "ไร่ชาภูผา", 180_000)],
    "lost": [("d10", "กล้องตรวจขวด", "ตลาดสดเจ้าพระยา", 330_000)],
}

ROLES = ["ฝ่ายขาย", "จัดซื้อ", "บัญชี", "ช่าง", "ผู้จัดการ"]
RIGHTS = {"ใบเสนอราคา": ["ดู", "สร้างและแก้ไข", "ลบ", "อนุมัติ"], "ใบสั่งซื้อ": ["ดู", "สร้างและแก้ไข", "ลบ", "อนุมัติ"], "รายงาน": ["ยอดขาย", "ต้นทุน", "กำไร", "สต็อก"]}
GIVEN = {"ใบเสนอราคา/ดู": [0, 1, 2, 3, 4], "ใบเสนอราคา/สร้างและแก้ไข": [0, 4], "ใบเสนอราคา/ลบ": [0, 4], "ใบเสนอราคา/อนุมัติ": [4],
         "ใบสั่งซื้อ/ดู": [1, 2, 4], "ใบสั่งซื้อ/สร้างและแก้ไข": [1, 4], "ใบสั่งซื้อ/ลบ": [4], "ใบสั่งซื้อ/อนุมัติ": [4],
         "รายงาน/ยอดขาย": [0, 2, 4], "รายงาน/ต้นทุน": [1, 2, 4], "รายงาน/กำไร": [2, 4], "รายงาน/สต็อก": [1, 3, 4]}

MACHINES = [("cnc1", "CNC 1"), ("cnc2", "CNC 2"), ("cnc3", "CNC 3"), ("cnc8", "CNC 8"), ("lathe1", "กลึง 1"), ("lathe2", "กลึง 2"), ("robot-a", "หุ่นยนต์ A"), ("robot-b", "หุ่นยนต์ B"),
            ("weld", "เชื่อม 1"), ("press", "ปั๊มขึ้นรูป"), ("pack", "แพ็กของ"), ("air", "ปั๊มลม")]
MONTHS = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."]
COSTS = {"ค่าเช่าออฟฟิศ": 18_000, "ค่าไฟออฟฟิศ": 3_200, "ค่าไฟโรงงาน": 4_300, "ค่าน้ำออฟฟิศ": 420, "ค่าน้ำโรงงาน": 1_150, "ค่าเน็ต": 1_290, "ค่าน้ำมันรถ": 9_600, "ค่าทางด่วน": 1_400}


def costs() -> dict[str, list[int]]:
    """This year's costs: January and February are there, the other months are still empty."""
    return {name: [v, v + 60] + [0] * 10 for name, v in COSTS.items()}


OFFERS = [
    {"id": "o1", "vendor": "ม่อนเซนเซอร์", "price": 845, "ship": 3_600, "arrives": "2027-01-07"},
    {"id": "o2", "vendor": "ม่อนเซนเซอร์ (คลังลำพูน)", "price": 838, "ship": 1_200, "arrives": "2027-01-13"},
    {"id": "o3", "vendor": "ฟ้าใสคอนโทรล", "price": 872, "ship": 0, "arrives": "2027-01-08"},
    {"id": "o4", "vendor": "นกเงือกเซอร์โว", "price": 905, "ship": 0, "arrives": "2027-01-05"},
]                                       # for 40 pieces: 37,400 · 34,720 (too late) · 34,880 · 36,200
SLIPS = [("DN-0421", "โรงสีข้าวทองคำ", "2026-12-24"), ("DN-0420", "ครัวกลางอิ่มอร่อย", "2026-12-23"), ("DN-0417", "โรงสีข้าวทองใบ", "2026-12-21"), ("DN-0416", "โรงน้ำแข็งสุขใจ", "2026-12-20"),
         ("DN-0412", "โรงสีข้าวทองคำ", "2026-12-17"), ("DN-0411", "ไร่ชาภูผา", "2026-12-16"), ("DN-0407", "โรงสีข้าวทองใบ", "2026-12-09"), ("DN-0402", "โรงสีข้าวทองใบ", "2026-11-28")]
VOUCHERS = [("PV-0089", "18/12/69", "ค่าเช่าออฟฟิศ", 18_000, "posted"), ("PV-0090", "19/12/69", "ค่าอะไหล่ปั๊มลม", 6_420, "open"), ("PV-0092", "21/12/69", "ค่าน้ำมันรถ", 2_900, "open"),
            ("PV-0093", "22/12/69", "ค่าจ้างขนส่ง", 5_350, "open"), ("PV-0098", "24/12/69", "ค่าจ้างขนส่ง", 5_530, "open"), ("RV-0093", "22/12/69", "รับชำระจากโรงสีข้าวทองคำ", 42_000, "open")]
TEAM = ["พิมพ์ชนก ใจดี", "พิมพ์ใจ รักษ์ไทย", "ก้องภพ อินทร", "สมชาย แสงทอง"]
COMMENTS = [{"who": "ก้องภพ อินทร", "text": "เข้าไปดูแล้ว ลูกปืนลูกกลิ้งแตก ต้องสั่งของใหม่"}, {"who": "สมชาย แสงทอง", "text": "สั่งของให้แล้ว @[ก้องภพ อินทร] น่าจะมาวันจันทร์"}]
BUYERS_OF = ["ไร่ชาภูผา", "โรงสีข้าวทองคำ", "โรงสีข้าวทองใบ", "ครัวกลางอิ่มอร่อย", "ตลาดสดเจ้าพระยา", "ฟาร์มเห็ดป่าสัก", "หอพักสบายใจ", "โรงเรียนบ้านห้วยใส", "ร้านซักรีดฟองฟู่", "อู่ช่างเอก",
             "โรงน้ำแข็งสุขสันต์", "โรงน้ำแข็งสุขใจ", "ร้านขนมปังหอมกรุ่น", "ร้านก๋วยเตี๋ยวเรือลุงหนวด"]


def prices() -> dict[str, list[int]]:
    """What each customer pays: a little less than the list says, and never the same."""
    dice = random.Random(11)
    return {p["name"]: [round(p["price"] * dice.uniform(0.86, 1.0) / 5) * 5 for _ in BUYERS_OF] for p in PRODUCTS}


CAPTCHA = "KR7PX"                       # the picture on the form for new suppliers; only a person may read it out


def fresh() -> dict[str, State]:
    """The state of each of these applications before anybody touched it."""
    return copy.deepcopy({
        "purchase": {"rows": purchase_orders(), "limit": LIMIT, "forwarded": [], "deleted": [], "copies": 0,
                     "view": {"query": "", "status": [], "sort": "id", "dir": "desc", "page": 1}, "picked": []},
        "quote": {"customers": CUSTOMERS, "products": PRODUCTS, "places": PLACES, "prefill": {}, "step": 1, "draft": None, "sent": [], "made": []},
        "rooms": {"rooms": ROOMS, "bookings": BOOKINGS},
        "leave": {"draft": None, "sent": []},
        "stock": {"items": stock(), "counted": {}, "note": ""},
        "queue": {"jobs": jobs(), "coming": [], "people": TECHNICIANS, "expires": False, "signed_out": False},
        "portal": {"consent": "", "opened": [], "known": [], "granted": 0},
        "delivery": {"slips": [dict(zip(("id", "customer", "date"), s)) for s in SLIPS], "prints": []},
        "notice": {"html": NOTICE, "saved": 0, "sent": 0},
        "deals": {"columns": {c: [i[0] for i in items] for c, items in DEALS.items()},
                  "cards": {i[0]: dict(zip(("id", "title", "customer", "value"), i)) for items in DEALS.values() for i in items}, "range": [0, 1_000_000]},
        "rights": {"roles": ROLES, "rights": RIGHTS, "given": GIVEN, "steps": [["ก้องภพ อินทร"], ["วิชัย ทองดี"]], "people": ["วิชัย ทองดี", "วิชัย แซ่ตั้ง", *BUYERS]},
        "plant": {"machines": {i: {"name": n, "state": "run"} for i, n in MACHINES}},
        "costs": {"months": MONTHS, "rows": costs()},
        "expense": {"kinds": ["ค่าวัสดุ", "ค่าที่พัก", "ค่าเดินทาง", "ค่ารับรอง", "ค่าน้ำค่าไฟ"], "kind": "ค่าวัสดุ", "tags": ["ด่วน", "ไซต์แม่จัน"], "saved": []},
        "offers": {"offers": OFFERS, "quantity": 40, "chosen": ""},
        "supplier": {"language": "ar", "filled": {}, "sent": []},
        "legacy": {"vouchers": [{**dict(zip(("id", "date", "what", "amount", "state"), v)), "why": ""} for v in VOUCHERS]},
        "ticket": {"level": "normal", "who": "ก้องภพ อินทร", "people": TEAM, "comments": COMMENTS, "busy": 0},      # busy: so many times it cannot be saved
        "prices": {"customers": BUYERS_OF, "prices": prices()},
        "pinpad": {"open": False, "tries": 0},
    })


# ------------------------------------------------------------------ purchasing


def _orders(s: State, ids: list[str]) -> list[dict]:
    rows = [r for r in s["rows"] if r["id"] in set(ids)]
    if not rows:
        raise Refused("ไม่พบใบสั่งซื้อนี้")
    return rows


def purchase_approve(s: State, d: dict) -> dict:
    rows = [r for r in _orders(s, d["ids"]) if r["status"] == WAITING and r["amount"] <= s["limit"]]
    if not rows:
        raise Refused("ไม่มีใบที่คุณอนุมัติได้")
    for r in rows:
        r["status"] = APPROVED
    return {"approved": [r["id"] for r in rows]}


def purchase_status(status: str, *, only: tuple[str, ...]) -> Act:
    def act(s: State, d: dict) -> None:
        for r in _orders(s, d["ids"]):
            if r["status"] not in only:
                raise Refused(f"{r['id']} เปลี่ยนสถานะไม่ได้แล้ว")
            r["status"] = status
    return act


def purchase_archive(s: State, d: dict) -> None:
    for r in _orders(s, d["ids"]):
        r["archived"] = bool(d["archived"])


def purchase_delete(s: State, d: dict) -> None:
    rows = _orders(s, d["ids"])
    if any(r["status"] != DRAFT for r in rows):
        raise Refused("ลบได้เฉพาะใบร่าง")
    s["rows"] = [r for r in s["rows"] if r not in rows]
    s["deleted"] += [r["id"] for r in rows]


def purchase_copy(s: State, d: dict) -> dict:
    r = _orders(s, [d["id"]])[0]
    s["copies"] += 1
    s["rows"].insert(0, {**r, "id": f"PO-0{252 + s['copies']}", "status": DRAFT, "archived": False})
    return {"id": s["rows"][0]["id"]}


def purchase_edit(s: State, d: dict) -> None:
    r = _orders(s, [d["id"]])[0]
    if d["field"] == "due" and re.fullmatch(r"\d{4}-\d\d-\d\d", d["value"]) and r["status"] in (DRAFT, WAITING):
        r["due"] = d["value"]
    elif d["field"] == "note":
        r["note"] = str(d["value"]).strip()
    else:
        raise Refused("แก้ไขไม่ได้")


# ------------------------------------------------------------------ quotations, rooms, leave


def quote_errors(q: dict) -> dict[str, str]:
    must = {"customer": "เลือกลูกค้า", "person": "เลือกผู้ติดต่อ", "lines": "ใส่สินค้าอย่างน้อยหนึ่งรายการ", "district": "เลือกอำเภอ", "date": "เลือกวันส่งของ", "pay": "เลือกวิธีชำระเงิน"}
    return {k: text for k, text in must.items() if not q.get(k)}


def _quote(d: dict) -> dict:
    return {k: d.get(k, v) for k, v in QUOTE.items()}


def quote_draft(s: State, d: dict) -> None:
    s["draft"] = _quote(d)


def quote_send(s: State, d: dict) -> dict:
    if errors := quote_errors(d):
        return {"errors": errors}
    s["sent"].append(_quote(d))
    return {"id": f"QT-2701-{len(s['sent']):03d}"}


def quote_make_customer(s: State, d: dict) -> dict:
    n = {"id": f"n{len(s['made']) + 1}", "name": d["name"].strip(), "people": []}
    s["made"].append(n["name"])
    s["customers"].append(n)
    return n


def _free(s: State, b: dict) -> bool:
    return not any(o["id"] != b["id"] and (o["day"], o["room"]) == (b["day"], b["room"]) and o["from"] < b["to"] and b["from"] < o["to"] for o in s["bookings"])


def rooms_book(s: State, d: dict) -> dict:
    b = {"id": f"n{len(s['bookings'])}", "day": int(d["day"]), "room": d["room"], "from": float(d["from"]), "to": float(d["to"]), "title": d["title"].strip(), "who": "ณภัทร"}
    if not b["title"]:
        raise Refused("ใส่ชื่อการประชุม")
    if b["to"] <= b["from"] or b["room"] not in {r["id"] for r in s["rooms"]}:
        raise Refused("เวลาไม่ถูกต้อง")
    if not _free(s, b):
        raise Refused("ห้องไม่ว่างในช่วงเวลานี้")
    s["bookings"].append(b)
    return b


def rooms_move(s: State, d: dict) -> None:
    old = next(b for b in s["bookings"] if b["id"] == d["id"])
    new = {**old, "room": d["room"], "from": float(d["from"]), "to": float(d["from"]) + old["to"] - old["from"]}
    if not _free(s, new):
        raise Refused("ห้องไม่ว่างในช่วงเวลานี้")
    old.update(new)


def rooms_cancel(s: State, d: dict) -> None:
    s["bookings"] = [b for b in s["bookings"] if b["id"] != d["id"]]


def _leave(d: dict) -> dict:
    return {k: d.get(k, "") for k in ("kind", "from", "to", "reason", "deputy")}


def leave_draft(s: State, d: dict) -> None:
    s["draft"] = _leave(d)


def leave_send(s: State, d: dict) -> dict:
    if missing := [k for k, v in _leave(d).items() if not v]:
        return {"errors": missing}
    s["sent"].append(_leave(d))
    return {}


# ------------------------------------------------------------------ stock and jobs


def stock_count(s: State, d: dict) -> None:
    if d["id"] not in {i["id"] for i in s["items"]} or not re.fullmatch(r"\d{1,5}", str(d["count"])):
        raise Refused("ใส่จำนวนเป็นตัวเลข")
    s["counted"][d["id"]] = int(d["count"])


def _job(s: State, d: dict) -> dict:
    return next(j for j in s["jobs"] if j["id"] == d["id"])


def queue_take(s: State, d: dict) -> None:
    _job(s, d)["status"] = "taken"


def queue_arrive(s: State, d: dict) -> dict:
    """One more job comes in, at the top of the list."""
    if s["coming"]:
        who, what = s["coming"].pop(0)
        s["jobs"].insert(0, {"id": f"j{len(s['jobs']) + 1}", "who": who, "what": what, "status": "new", "by": "", "result": "", "hours": 1})
    return {}


def queue_finish(s: State, d: dict) -> None:
    if s["signed_out"]:
        raise Refused("เซสชันหมดอายุแล้ว")
    if not d["result"].strip() or not d["by"]:
        raise Refused("ใส่ผลงานและช่างที่ไปให้ครบ")
    _job(s, d).update(status="done", result=d["result"].strip(), hours=d["hours"], by=d["by"])


# ------------------------------------------------------------------ the rest


def deals_move(s: State, d: dict) -> None:
    if d["card"] not in s["cards"] or d["column"] not in s["columns"]:
        raise Refused("no such card or column")
    for ids in s["columns"].values():
        if d["card"] in ids:
            ids.remove(d["card"])
    s["columns"][d["column"]].insert(int(d.get("index", 0)), d["card"])


def plant_state(s: State, d: dict) -> None:
    if d["state"] not in ("run", "wait", "repair", "off"):
        raise Refused("no such state")
    s["machines"][d["id"]]["state"] = d["state"]


def costs_set(s: State, d: dict) -> None:
    value = str(d["value"]).replace(",", "").strip()
    if not re.fullmatch(r"\d{0,8}(\.\d+)?", value):
        raise Refused("ใส่ตัวเลขเท่านั้น")
    s["rows"][d["row"]][int(d["month"])] = float(value or 0)


def expense_save(s: State, d: dict) -> dict:
    s["saved"].append({k: d.get(k) for k in ("kind", "tags", "files", "about")})
    return {"id": f"EX-{len(s['saved']):03d}"}


def supplier_send(s: State, d: dict) -> dict:
    wrong = [k for k in ("company", "email") if not str(d.get(k, "")).strip()]
    if d.get("captcha", "").strip().upper() != CAPTCHA:
        wrong.append("captcha")
    if wrong:
        return {"errors": wrong}
    s["sent"].append({k: str(d.get(k, "")).strip() for k in ("company", "tax", "branch", "email")})
    return {"id": f"V-{len(s['sent']):03d}"}


def legacy_state(state: str) -> Act:
    def act(s: State, d: dict) -> None:
        v = next(v for v in s["vouchers"] if v["id"] == d["id"])
        if v["state"] != "open" or state == "void" and not d["why"].strip():
            raise Refused("เอกสารนี้เปลี่ยนสถานะไม่ได้")
        v.update(state=state, why=d.get("why", "").strip())
    return act


def ticket_save(s: State, d: dict) -> None:
    if s["busy"]:
        s["busy"] -= 1
        raise Refused("มีคนอื่นกำลังแก้เคสนี้อยู่ กรุณาลองใหม่")
    s.update(level=d["level"], who=d["who"])


def ticket_comment(s: State, d: dict) -> None:
    s["comments"].append({"who": "ณภัทร วงศ์สว่าง", "text": d["text"]})


def prices_set(s: State, d: dict) -> None:
    value = str(d["price"]).replace(",", "").strip()
    if not re.fullmatch(r"\d{1,7}", value):
        raise Refused("ใส่ตัวเลขเท่านั้น")
    s["prices"][d["item"]][int(d["customer"])] = int(value)


def pinpad_enter(s: State, d: dict) -> dict:
    s["tries"] += 1
    s["open"] = d.pop("pin") == PIN                 # the log never keeps it
    return {"open": s["open"]}


PIN = "4471"


def _put(*keys: str) -> Act:
    """An action that copies these values from the page into the state."""
    def act(s: State, d: dict) -> None:
        s.update({k: d[k] for k in keys if k in d})
    return act


def _add(to: str, *keys: str) -> Act:
    """An action that keeps these values as one more entry; a single one without its name."""
    def act(s: State, d: dict) -> None:
        s[to].append(d[keys[0]] if len(keys) == 1 else {k: d[k] for k in keys})
    return act


def _more(key: str, *keys: str) -> Act:
    """An action that is counted, and copies these values."""
    def act(s: State, d: dict) -> None:
        s[key] += 1
        s.update({k: d[k] for k in keys if k in d})
    return act


ACTIONS: dict[str, dict[str, Act]] = {
    "purchase": {"approve": purchase_approve, "refuse": purchase_status(DRAFT, only=(WAITING,)), "cancel": purchase_status(CALLED_OFF, only=(DRAFT, WAITING, APPROVED)),
                 "archive": purchase_archive, "delete": purchase_delete, "copy": purchase_copy, "edit": purchase_edit, "forward": _add("forwarded", "id"),
                 "view": _put("view", "picked")},
    "quote": {"draft": quote_draft, "send": quote_send, "customer": quote_make_customer},
    "rooms": {"book": rooms_book, "move": rooms_move, "cancel": rooms_cancel},
    "leave": {"draft": leave_draft, "send": leave_send},
    "stock": {"count": stock_count, "note": _put("note")},
    "queue": {"take": queue_take, "expect": _put("coming"), "arrive": queue_arrive, "finish": queue_finish, "stay": _put("expires"), "sign_out": _put("signed_out")},
    "portal": {"consent": _put("consent"), "open": _add("opened", "report"), "know": _add("known", "id"), "grant": _more("granted")},
    "delivery": {"print": _add("prints", "id", "copies")},
    "notice": {"save": _more("saved", "html"), "send": _more("sent")},
    "deals": {"move": deals_move, "range": _put("range")},
    "rights": {"save": _put("given"), "steps": _put("steps")},
    "plant": {"state": plant_state},
    "costs": {"set": costs_set},
    "expense": {"save": expense_save},
    "offers": {"choose": _put("chosen")},
    "supplier": {"language": _put("language"), "fill": _put("filled"), "send": supplier_send},
    "legacy": {"void": legacy_state("void"), "post": legacy_state("posted")},
    "ticket": {"save": ticket_save, "comment": ticket_comment},
    "prices": {"price": prices_set},
    "pinpad": {"enter": pinpad_enter},
}
