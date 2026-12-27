"""LibreOffice: spreadsheets and a letter, read back from the saved file."""
from __future__ import annotations

import zipfile
from pathlib import Path

from ..fixtures import home as seeds
from ..fixtures import office
from . import Task, plain

SALES = "Documents/ยอดขายรายเดือน.xlsx"


def rows(w, *names: str):
    """The first sheet of the first of these files that exists, as rows; or a sentence why it cannot be read."""
    for name in names:
        path: Path = w.home / name
        if path.exists():
            try:
                return office.grid(next(iter(office.read_book(path).values())))
            except (zipfile.BadZipFile, KeyError, StopIteration, OSError) as e:
                return f"{path.name} cannot be read: {e!r}"
    return f"there is no {names[0]}"


def near(got: object, want: float) -> bool:
    return isinstance(got, (int, float)) and abs(got - want) < 0.01


class SumColumn(Task):
    id = "sheet-sum"
    says = "ใส่ผลรวมยอดขายทั้งปีไว้ในช่อง B14 แล้วเซฟไฟล์"
    tags = "office"
    limit = 100
    program = ("libreoffice", "--calc", SALES)
    start = [["เดือน", "ยอดขาย (บาท)"], *map(list, zip(seeds.MONTHS, map(float, seeds.SALES)))]
    wrong = {"eleven months": lambda w, hand: office.write_xlsx(w.home / SALES, [*SumColumn.start, ["รวม", sum(seeds.SALES[:11])]]),
             "a month was overwritten": lambda w, hand: office.write_xlsx(w.home / SALES, [*SumColumn.start[:-1], ["ธันวาคม", 5], ["รวม", sum(seeds.SALES)]])}

    def check(self, w):
        got = rows(w, SALES)
        if isinstance(got, str):
            yield got
            return
        if [r[:2] for r in got[:13]] != self.start:
            yield "the months or their figures were changed"
        total = got[13][1] if len(got) > 13 and len(got[13]) > 1 else None
        if not near(total, sum(seeds.SALES)):
            yield f"B14 holds {total!r}, not {sum(seeds.SALES)}"

    def solve(self, w, hand):
        office.write_xlsx(w.home / SALES, [*self.start, ["รวม", sum(seeds.SALES)]])


class ChangePrices(Task):
    id = "sheet-prices-en"
    says = "Change the price of Latte to 80 and Mocha to 95, then save the file"
    tags = "office"
    limit = 100
    program = ("libreoffice", "--calc", "Documents/menu.xlsx")
    wrong = {"the matcha latte too": lambda w, hand: ChangePrices().write(w, Latte=80, Mocha=95, **{"Matcha Latte": 80})}

    def write(self, w, **new: int) -> None:
        office.write_xlsx(w.documents / "menu.xlsx", [["Item", "Price"], *([n, new.get(n, p)] for n, p in seeds.MENU)])

    def check(self, w):
        got = rows(w, "Documents/menu.xlsx")
        if isinstance(got, str):
            yield got
            return
        want = {**dict(seeds.MENU), "Latte": 80, "Mocha": 95}
        for name, price in want.items():
            is_now = next((r[1] for r in got if r and r[0] == name and len(r) > 1), None)
            if not near(is_now, price):
                yield f"{name} costs {is_now!r}, not {price}"

    def solve(self, w, hand):
        self.write(w, Latte=80, Mocha=95)


PHONES = [["ชื่อ", "แผนก", "เบอร์ต่อ"], ["อ้อม", "ธุรการ", 101], ["วิชัย", "บัญชี", 102], ["สมชาย", "ไอที", 103]]


class NewSheet(Task):
    id = "sheet-new"
    says = ("สร้างตารางใหม่ใน LibreOffice Calc หัวตารางคือ ชื่อ แผนก เบอร์ต่อ แล้วใส่ อ้อม ธุรการ 101, วิชัย บัญชี 102, สมชาย ไอที 103 "
            "เซฟไว้ใน Documents ชื่อ เบอร์ภายใน")
    tags = "office thai-typing files"
    limit = 150
    wrong = {"a row is missing": lambda w, hand: office.write_xlsx(w.documents / "เบอร์ภายใน.xlsx", PHONES[:3])}

    def check(self, w):
        got = rows(w, "Documents/เบอร์ภายใน.ods", "Documents/เบอร์ภายใน.xlsx")
        if isinstance(got, str):
            yield got
            return

        def cells(row):                     # 101 and "101" look the same to the person
            return [plain(f"{v:g}" if isinstance(v, float) else str(v)) for v in row[:3] if v is not None]
        for want in PHONES:
            if [plain(str(v)) for v in want] not in [cells(r) for r in got]:
                yield f"the row {want} is missing; the sheet begins {got[:4]}"

    def solve(self, w, hand):
        office.write_xlsx(w.documents / "เบอร์ภายใน.xlsx", PHONES)


class LetterName(Task):
    id = "letter-name"
    says = "ในจดหมายที่เปิดอยู่ ใส่ชื่อลูกค้าเป็น พิมพ์ใจ รักษ์ไทย แทนตรงที่เขียนว่า [ชื่อลูกค้า] แล้วเซฟ"
    tags = "office thai-typing"
    limit = 100
    program = ("libreoffice", "--writer", "Documents/จดหมายเชิญ.odt")
    letter = "Documents/จดหมายเชิญ.odt"
    wrong = {"added but the gap stayed": lambda w, hand: office.write_odt(w.home / LetterName.letter, [*seeds.LETTER, "พิมพ์ใจ รักษ์ไทย"])}

    def check(self, w):
        try:
            text = office.read_letter(w.home / self.letter)
        except (OSError, zipfile.BadZipFile, KeyError) as e:
            yield f"the letter cannot be read: {e!r}"
            return
        want = [plain(line.replace("[ชื่อลูกค้า]", "พิมพ์ใจ รักษ์ไทย")) for line in seeds.LETTER if line]
        got = [plain(line) for line in text.splitlines() if line.strip()]
        if got != want:
            odd = [line for line in got if line not in want]
            yield f"the letter is not as it should be; different: {odd[:2]}"

    def solve(self, w, hand):
        office.write_odt(w.home / self.letter, [line.replace("[ชื่อลูกค้า]", "พิมพ์ใจ รักษ์ไทย") for line in seeds.LETTER])
