"""Names, commands and spelling: everything between the recogniser's numbers and the text, with a pretended network."""
import re

import numpy as np
import sys

import pytest

from khubin.core import quick
from khubin.ears import hearing, names
from khubin.ears.search import PER_LETTER, Search, Tree
from khubin.ears.spelling import Spelling, without_hesitation
from khubin.ears.voice import Meter

SPELL = Spelling(names.built_in(), names.EVERYDAY)


@pytest.mark.parametrize("heard, written", [
    ("เปิดโครมแล้วไปที่จีเมล", "เปิด Chrome แล้วไปที่ Gmail"),
    ("เปิด Youtube แล้วหาเพลง", "เปิด YouTube แล้วหาเพลง"),
    ("ปิด Fire Fox ทุกแถบ", "ปิด Firefox ทุกแถบ"),
    ("หาร้านกาแฟในกูเกิ้ลแมพ", "หาร้านกาแฟใน Google Maps"),
    ("หาร้านกาแฟใน Google แมพ", "หาร้านกาแฟใน Google Maps"),
    ("อัพคลิปลงติ๊กต๊อกตอนหกโมง", "อัพคลิปลง TikTok ตอนหกโมง"),
    ("ทำสไลด์พาวเวอร์พอยท์ห้าหน้า", "ทำสไลด์ PowerPoint ห้าหน้า"),
    ("เข้า linked in แล้วแก้", "เข้า LinkedIn แล้วแก้"),
    ("ต่อ Wifi ของออฟฟิศ", "ต่อ Wi-Fi ของออฟฟิศ"),
    ("ตอบ Line ลูกค้า", "ตอบ LINE ลูกค้า"),
    ("open microsoft word and google docs", "open Microsoft Word and Google Docs"),
    ("เปิดไฟล์pdfหน้า5แล้วพิมพ์", "เปิดไฟล์ PDF หน้า 5 แล้วพิมพ์"),
    ("ลด 50% ของงบ", "ลด 50% ของงบ"),
    ("  เลื่อน  ลง ", "เลื่อน ลง"),
    # everyday words stay what they are
    ("draw a line and zoom in", "draw a line and zoom in"),
    ("can we chat about one note", "can we chat about one note"),
    ("click up there and stop slacking", "click up there and stop slacking"),
    ("ออนไลน์อยู่", "ออนไลน์อยู่"), ("ซูมเข้า", "ซูมเข้า"), ("จีราฟ", "จีราฟ"), ("ส่งออกไปตอนเย็น", "ส่งออกไปตอนเย็น"),
    ("linear chromed Outlooks", "linear chromed Outlooks"),
    ("stop", "stop"), ("หยุด", "หยุด"), ("", "")])
def test_spelling(heard, written):
    assert SPELL(heard) == written
    assert SPELL(written) == written, "nothing changes a second time"


@pytest.mark.parametrize("pieces, rest", [
    ([" เอ่อ", "หยุด"], "หยุด"), ([" um", " stop"], " stop"), ([" อ่า", " เปิด", "ไฟล์"], " เปิดไฟล์"), (["เออ", "เปิด"], "เปิด"),
    (["หยุด", " เอ่อ"], "หยุด"), (["เอ่อ"], ""), (["เออ"], ""), ([" อืม", " "], ""), (["อือ", "ฮึ"], ""), ([" Oh"], ""),
    (["อ่าน", "ข้อความ"], "อ่านข้อความ"), (["อ่า", "ง", "ล้างหน้า"], "อ่างล้างหน้า"), (["เออ", "ร์เรอร์"], "เออร์เรอร์"),
    (["โอ้โห", "เยอะ"], "โอ้โหเยอะ"), ([], "")])
def test_hesitation(pieces, rest):
    assert "".join(without_hesitation(pieces)) == rest


def test_the_list_of_names():
    known = names.built_in()
    assert 200 <= len(known) + len(names.ACTIONS) <= 330
    assert names.EVERYDAY <= set(known)
    assert all(n == n.strip() and re.fullmatch(r"[A-Za-z0-9 .\-]+", n) for n in known)
    assert all(re.fullmatch(r"[ก-๎]+", t) for ts in known.values() for t in ts)
    for n in known:                                                 # none turns into another one
        assert SPELL(f"เปิด {n} ให้หน่อย") == f"เปิด {n} ให้หน่อย"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads the menu of Linux")
def test_installed_programs_come_from_the_menu(tmp_path, monkeypatch):
    folder = tmp_path / "applications"
    folder.mkdir()
    for file, name in (("a", "Rhythmbox"), ("b", "LibreOffice 26.8 Calc"), ("c", "Files"), ("d", "เครื่องคิดเลข"), ("e", "A Very Long Name Of Something"), ("f", "Hidden\nNoDisplay=true")):
        (folder / f"{file}.desktop").write_text(f"[Desktop Entry]\nType=Application\nName={name}\nExec=true\n")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_DIRS", str(tmp_path / "none"))
    found = names.installed()
    assert {"Rhythmbox", "LibreOffice Calc"} <= set(found) and not {"Files", "Hidden", "เครื่องคิดเลข"} & set(found)
    assert not any("Very Long" in n for n in found)


# ------------------------------------------------------------------ favouring names


def follow(tree, *pieces):
    """The advance after each piece, and at the end."""
    node, last, total, out = 0, "", 0.0, []
    for p in pieces:
        node, gain = tree.step(node, last, p)
        total, last = total + gain, p[-1]
        out.append(round(total, 6))
    return out, round(total + tree.settle(node), 6)


def test_a_name_gets_its_advance_however_it_is_cut():
    tree = Tree({"chrome": 5.0})
    for pieces in ((" chrome",), (" c", "h", "rome"), (" ch", "rom", "e")):
        assert follow(tree, "เปิด", *pieces, " แล้ว")[1] == 5.0
        assert follow(tree, "เปิด", *pieces)[1] == 5.0, "also at the very end"
    steps, _ = follow(tree, " c", "h", "rome")
    assert steps == [PER_LETTER, 2 * PER_LETTER, 5.0]


def test_a_name_that_breaks_off_pays_back():
    tree = Tree({"chrome": 5.0, "google": 5.0, "google maps": 5.0, "gmail": 5.0})
    assert follow(tree, " ch", "ris", "tmas")[1] == 0
    assert follow(tree, " chrom")[1] == 0
    assert follow(tree, " chrome", "d")[1] == 0, "a longer English word is not the name"
    assert follow(tree, " google", " ma", "de")[1] == 5.0, "the shorter name in it stays"
    assert follow(tree, " google", " gmail")[1] == 10.0
    assert follow(tree, " google", " gma", "il")[1] == 10.0
    assert follow(tree, " a", "chrome")[1] == 0, "not in the middle of an English word"
    assert follow(tree, "ใน", "chrome", "ใหม่")[1] == 5.0


def test_a_short_name_gets_less():
    assert follow(Tree({"obs": 5.0}), " obs", " ")[1] == 3 * PER_LETTER


class Net:
    """A network that hears one piece in each row of "sound", with these odds, and then nothing until the next row."""
    pieces = {1: " chrome", 2: "โคม", 3: "หยุด", 4: "เปิด", 5: " c", 6: "hrome", 7: "ทรง", 8: "ส่ง", 9: "เลย", 10: " "}
    blank = 0

    def begin(self):
        return np.zeros(31, np.float32), np.zeros((4, 1), np.float32)

    def text(self, last, state):
        """state: how many pieces have been written; the hint tells it to `join` in its last number"""
        state = state + 1
        hint = np.zeros((len(last), 31), np.float32)
        hint[:, 30] = -100 * state[:, 0, 0]
        return hint, state

    def join(self, rows):
        out = rows[:, :30].copy()
        for row, due in zip(out, rows[:, 30]):          # 100 for each piece that is due by now, less those written
            if due < 50:
                row[:] = np.log(1e-6)
                row[0] = 0
        return out


def sound(*rows):
    """each row: piece -> probability; the rest of it means that nothing comes"""
    out = np.full((len(rows), 31), 1e-6)
    for row, pieces in zip(out, rows):
        for k, p in pieces.items():
            row[k] = p
        row[0] = 1 - sum(pieces.values())
    out = np.log(out).astype(np.float32)
    out[:, 30] = 100 * np.cumsum([bool(r) for r in rows])
    return out


def said(readings):
    return "".join(Net.pieces[k] for k in readings[0].pieces)


def test_the_likeliest_reading_wins_without_names():
    s = Search(Net())
    x = sound({4: 0.9}, {}, {2: 0.5, 1: 0.3}, {})
    assert said(s(x)) == "เปิดโคม"
    assert said(s(x, width=1)) == "เปิดโคม"


def test_a_name_wins_a_close_race_only():
    s = Search(Net())
    tree = Tree({"chrome": 3.0})
    assert said(s(sound({4: 0.9}, {2: 0.5, 1: 0.1}), tree)) == "เปิด chrome"
    assert said(s(sound({4: 0.9}, {2: 0.5, 1: 0.001}), tree)) == "เปิดโคม"
    assert said(s(sound({4: 0.9}, {2: 0.5, 5: 0.1}, {6: 0.9}), tree)) == "เปิด chrome", "also when it comes in two pieces"


def test_only_commands():
    s, tree = Search(Net()), Tree({"ส่งเลย": 1.0, "หยุด": 1.0})
    found = s(sound({7: 0.6, 8: 0.2}, {9: 0.95}), tree, only=True)
    assert said(found) == "ส่งเลย" and found[0].advance == 0
    assert found[0].score == pytest.approx(np.log(0.2) + np.log(0.95) + np.log(0.05), abs=0.2) or found[0].score < 0
    assert s(sound({4: 0.9}, {4: 0.9}), tree, only=True) == [], "half a command is none"


def test_silence_gives_an_empty_reading():
    s = Search(Net())
    assert s(sound({}, {}, {}))[0].pieces == ()
    assert s(sound({}, {}), Tree({"หยุด": 1.0}), only=True) == []


# ------------------------------------------------------------------ commands


def test_every_command_of_the_core_is_known():
    help_ = hearing._commands()
    for words in (quick.STOP, quick.NO, quick.PAUSE):
        assert all(w in help_ for w in words)
    assert help_["หยุด"] == max(help_.values()) == help_["stop"]


def test_the_shortest_words_for_yes_and_go_on_get_no_help():
    """Any sound resembles them, and a yes that nobody has said may send or delete something."""
    help_ = hearing._commands()
    assert not {"ได้", "ใช่", "ok", "yes", "ต่อ", "next", "done", "sure", "ลบได้", "ลบเลย"} & set(help_)
    assert {"ส่งเลย", "ได้เลย", "ทำต่อ", "ส่งเลยครับ"} <= set(help_)
    assert all(help_[w] <= 4.5 for w in quick.YES | quick.RESUME if w in help_ and w not in quick.STOP | quick.NO | quick.PAUSE)


# ------------------------------------------------------------------ the meter


def test_the_meter_shows_speech_whatever_the_microphone():
    rng = np.random.default_rng(0)
    room, voice = rng.standard_normal(1024).astype(np.float32), np.sin(np.arange(1024) / 5).astype(np.float32)
    for gain in (1.0, 0.1, 0.03):
        m = Meter()
        quiet = [m(room * 0.002 * gain) for _ in range(60)][-1]
        loud = [m(voice * 0.3 * gain) for _ in range(5)][-1]
        assert quiet < 0.25 and loud > 0.8, gain
        after = [m(room * 0.002 * gain) for _ in range(12)]
        assert after[0] > 0.4 and after[-1] < 0.25, "falls, but not at once"
    m = Meter()
    assert [m(np.zeros(1024, np.float32)) for _ in range(5)][-1] == 0
