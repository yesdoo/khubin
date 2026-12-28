"""The parts of the bar that need no screen: words, history, shortcuts, drawings, colours, QR codes.

The pages' own scripts run here without a window, see ui/script.py.
"""
import json
import random
import re

import pytest

from khubin.core.settings import DEFAULTS, VALID
from khubin.core.texts import TEXTS, lasting
from khubin.ui import panel, story, words
from khubin.ui.bar import rounded
from khubin.ui.glass import shape
from khubin.ui.page import WEB

from .ui.script import js


# ---------------------------------------------------------------- words


def test_every_word_the_pages_ask_for_exists_in_both_languages():
    code = "\n".join(f.read_text("utf-8") for f in WEB.glob("*") if f.suffix in (".js", ".html"))
    asked = set(re.findall(r'\bt\("([a-z_0-9]+)"', code)) | set(re.findall(r'data-(?:t|tip)="([a-z_0-9]+)"', code))
    asked = {k for k in asked if not k.endswith("_")}               # those are put together from two parts:
    asked |= {"pos_" + p for p in ("left", "center", "right")} | {"model_" + m for m in ("standard", "careful", "light")}
    asked |= {"sense_" + s for s in ("low", "low_sub", "normal", "high", "high_sub")} | {"speech_" + s for s in ("network", "no_room")}
    asked |= {"speed_" + s for s in ("slow", "normal", "fast")} | {"theme_" + s for s in re.findall(r"^  (\w+): \{ background", code, re.M)}
    asked |= set(re.findall(r'\["((?:sec|set)_\w+)", "\w+", \w+Section\]', code)) | set(re.findall(r'\["\w+", "(\w+)", "(?:good|bad)?"\]', code))
    asked |= {"hotkey_bad_key", "hotkey_alone", "hotkey_common", "hotkey_busy", "hotkey_in_use"}
    asked |= {what + device for what in ("listening_", "mic_off_") for device in ("phone", "laptop")}
    assert len(asked) > 100
    for language in ("th", "en"):
        have = words.words(language)
        assert not [k for k in sorted(asked) if not have.get(k)]


def test_both_languages_say_the_same_things():
    for key, (th, en) in words.ALL.items():
        assert th.strip() and en.strip() or key == "a11y_fix" and not th + en, key         # not every system has something to repair there
        assert sorted(re.findall(r"\{\d\}", th)) == sorted(re.findall(r"\{\d\}", en)), key
        assert not re.search(r"[\U0001F000-\U0001FAFF☀-➿️]", th + en), f"{key}: an emoji is not a word"


def test_the_sentences_about_keys_name_the_keys_of_this_computer():
    assert words.words("en")["hotkey_alone"] == "Hold Super, Ctrl or Alt together with it" and words.words("th")["hotkey_common"].endswith("ลองเพิ่ม Super")
    mac = words.words("en", {"super": "Cmd", "alt": "Option"}, "alt", ("super", "ctrl"))
    assert mac["hotkey_alone"] == "Hold Cmd or Ctrl together with it" and mac["hotkey_common"].endswith("Try adding Option")
    assert words.words("th")["hotkey_alone"] == "ต้องกดพร้อม Super, Ctrl หรือ Alt" and words.words("en", hold=("ctrl", "shift"))["hotkey_alone"] == "Hold Ctrl together with it"
    assert not [k for k, text in words.words("th").items() if re.search(r"\{\D", text)]                 # nothing is left to be filled in but {0}


def test_times_are_said_as_people_say_them_and_the_same_everywhere():
    """The start says when the microphone goes off, and the settings do: one in Python, the other on the page."""
    said = {5: "5 seconds", 0.6: "0.6 seconds", 1: "1 second", 1.6: "1.6 seconds", 59: "59 seconds", 60: "1 minute", 75: "1 min 15 s", 90: "1½ minutes", 120: "2 minutes", 150: "2½ minutes",
            600: "10 minutes", 3599: "59 min 59 s", 3600: "1 hour"}
    assert {s: lasting("en", s) for s in said} == said and lasting("th", 90) == "1 นาทีครึ่ง" and lasting("th", 45) == "45 วินาที"
    ask = js("common.js", "controls.js")
    for language in ("th", "en"):
        ask(f"(setWords({json.dumps(words.words(language))}, '{language}', {{}}), 1)")
        for seconds in {*said, 1.0, 10.0, *range(5, 3601, 7)}:
            assert ask(f"lasting({seconds})") == lasting(language, seconds), seconds


def test_the_core_has_the_last_word_about_texts():
    assert all(words.words("th")[k] == th for k, (th, _) in TEXTS.items())


def test_a_paired_device_is_a_phone_or_a_computer_for_everybody():
    """The settings draw it, and the bar says into which of them they speak."""
    from khubin.core.session import COMPUTER
    assert re.findall(r"/(.+)/i\.test\(d\.name\)", (WEB / "phone.js").read_text("utf-8")) == [COMPUTER.pattern]


def test_every_reason_for_a_failed_step_has_words():
    from khubin.core.prompt import WHY
    assert all(story.reason(code, lang) for code in WHY for lang in ("th", "en"))
    assert story.reason("click needs x y", "th") == "" and story.reason("", "th") == ""


def test_every_kind_of_risky_step_has_its_own_look():
    kinds = {k.removeprefix("ask_") for k in TEXTS if k.startswith("ask_")} - {"detail", "countdown"}
    ask = js("common.js", "cards.js")
    looks = ask("KINDS")
    assert kinds <= set(looks) and all(icon in ask("ICONS") for icon, _ in looks.values())


# ---------------------------------------------------------------- history


def test_the_history_is_told_in_the_persons_words():
    item = {"asked": "ส่งเมล / (answer to your question) ฝ่ายขาย", "result": "done", "text": "ส่งแล้ว", "seconds": 3.2, "at": 5, "steps": [
        {"line": 'click 5 5 "ส่ง"', "ok": False, "why": "declined"}, {"line": "look", "ok": True, "why": ""},
        {"line": 'type "a\\nb"', "ok": True, "why": ""}, {"line": "circle 5 5 30", "ok": True, "why": ""}, {"line": "click here", "ok": False, "why": "click needs x y"}]}
    got = story.told(item, "th")
    assert got["asked"] == "ส่งเมล / ฝ่ายขาย"
    th = lambda key, *a: words.say("th", key, *a)  # noqa: E731
    assert [s["text"] for s in got["steps"]] == [th("do_click", "ส่ง"), th("do_type", "“a ⏎ b”"), th("did_draw", "").replace("“”", "").strip(), "click here"]
    assert got["steps"][0]["why"] == th("why_declined") and got["steps"][3]["why"] == ""
    assert story.told({}, "en") == {"asked": "", "result": "", "text": "", "seconds": 0, "at": 0, "steps": []}


# ---------------------------------------------------------------- shortcuts


@pytest.mark.parametrize("held,key,problem", [
    ({"super"}, "j", ""), ({"ctrl", "alt"}, "k", ""), ({"ctrl"}, "space", ""), ({"shift"}, "f5", ""), ({"super", "shift"}, "j", ""),
    (set(), "j", "hotkey_alone"), ({"shift"}, "j", "hotkey_alone"), ({"ctrl"}, "c", "hotkey_common"), ({"ctrl", "shift"}, "t", "hotkey_common"),
    ({"alt"}, "tab", "hotkey_common"), ({"super"}, "", "hotkey_bad_key")])
def test_bad_shortcuts_are_explained_and_good_ones_fit_the_settings(held, key, problem):
    assert panel.problem_with(held, key) == problem
    if not problem:
        assert VALID["hotkey"](panel.written(held, key))


def test_shortcuts_are_shown_like_keys():
    ask = js("common.js")
    assert ask('keyNames("super+shift+j")') == ["Super", "Shift", "J"] and ask('keyNames("ctrl+escape")') == ["Ctrl", "Esc"]
    assert ask('keyNames("super+`")') == ["Super", "`"] and ask('keyNames("")') == []
    assert ask('(setWords({}, "en", { super: "Cmd" }), keyNames("super+j"))') == ["Cmd", "J"]


# ---------------------------------------------------------------- drawings


@pytest.mark.parametrize("op,good", [
    ({"op": "circle", "x": 5, "y": 6, "r": 30, "label": "ที่นี่"}, True), ({"op": "circle", "x": 5, "y": 6}, False), ({"op": "circle", "x": "a", "y": 6, "r": 1}, False),
    ({"op": "circle", "x": float("nan"), "y": 6, "r": 1}, False), ({"op": "box", "x": 1, "y": 1, "w": 5, "h": 5}, True), ({"op": "arrow", "x": 1, "y": 1, "x2": 5, "y2": 5}, True),
    ({"op": "text", "x": 1, "y": 1, "label": ""}, False), ({"op": "text", "x": 1, "y": 1, "text": "a"}, True), ({"op": "draw", "path": "M0 0 L5 5", "scale": 1.3}, True),
    ({"op": "draw", "path": "M0 0\"/><script>", "scale": 1}, False), ({"op": "draw", "path": "M0 0", "scale": 0}, True), ({"op": "draw", "path": "M0 0", "scale": -1}, False),
    ({"op": "draw"}, False), ({"op": "erase"}, False), ({}, False)])
def test_only_drawings_that_make_sense_reach_the_page(op, good):
    assert (shape(op) is not None) is good


def test_the_input_shape_follows_the_round_corners():
    q = rounded(100, 50, 600, 88, 44)
    inside = lambda x, y: any(r.x <= x < r.x + r.w and r.y <= y < r.y + r.h for r in q)  # noqa: E731
    assert inside(400, 94) and inside(101, 94) and inside(698, 94) and not inside(103, 53) and not inside(697, 135) and not inside(400, 139)
    area = sum(r.w * r.h for r in q)
    assert abs(area - (600 * 88 - (4 - 3.14159) * 44 * 44)) < 120
    assert all(a.y + a.h <= b.y or b.y + b.h <= a.y for i, a in enumerate(q) for b in q[i + 1:])
    assert rounded(0, 0, 10, 10, 0) == [(0, 0, 10, 10)]


def test_arrows_end_exactly_where_they_point():
    ask = js("common.js", "hand.js")
    random.seed(3)
    for _ in range(50):
        x1, y1, x2, y2 = (random.randint(0, 1900) for _ in range(4))
        shaft, head = ask(f"arrowTo({x1},{y1},{x2},{y2})")
        assert shaft.endswith(f" {x2} {y2}") and f"L{x2} {y2}L" in head and "NaN" not in shaft + head
    assert ask("loopAround(500, 400, 40)") == ask("loopAround(500, 400, 40)")          # the same place looks the same every time
    assert "NaN" not in ask("boxAround(1, 1, 2, 2)[0]")


# ---------------------------------------------------------------- colours


def luminance(c):
    v = [int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    v = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in v]
    return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]


def contrast(a, b):
    a, b = sorted((luminance(a), luminance(b)))
    return (b + 0.05) / (a + 0.05)


def test_every_choice_of_colours_stays_readable():
    ask = js("common.js")
    random.seed(1)
    some = lambda: "#%06X" % random.randrange(1 << 24)  # noqa: E731
    themes = [{}, {"background": "", "text": "", "accent": ""}, {"background": "red"}] + [{"background": some(), "text": some(), "accent": some()} for _ in range(400)]
    for theme in themes:
        c = ask(f"coloursOf({json.dumps(theme)})")
        assert contrast(c["text"], c["solid"]) >= 4.5, theme
        assert contrast(c["quiet"], c["solid"]) >= 4.5, theme
        assert contrast(c["onAccent"], c["accent"]) >= 4.5, theme
    own = ask("coloursOf({})")
    assert (own["solid"], own["text"], own["quiet"], own["accent"]) == ("#12151C", "#F4F5F7", "#9BA3B2", "#FF7A1A")


def test_lines_of_thai_end_between_phrases_unless_one_may_be_too_long():
    ask = js("common.js")
    whole = lambda text: ask(f"(() => {{ let on; lay({{ classList: {{ toggle: (_, v) => (on = v) }} }}, {json.dumps(text)}); return on; }})()")  # noqa: E731
    assert whole(TEXTS["same_thing"][0]) and whole(TEXTS["same_thing"][1])
    assert not whole("ไม่พบไฟล์ใบเสนอราคาของลูกค้าที่ส่งมาเมื่อวานนี้")             # what an AI writes without a space: it breaks between words


def test_the_colour_sets_are_valid_settings_and_readable():
    sets = js("common.js", "look.js")("SETS")
    assert sets["own"] == DEFAULTS["theme"]
    for name, theme in sets.items():
        assert VALID["theme"](theme), name
        if theme["background"]:
            assert contrast(theme["text"], theme["background"]) >= 7 and contrast(theme["accent"], theme["background"]) >= 3, name


# ---------------------------------------------------------------- QR codes: read them back with a small decoder of our own


@pytest.fixture(scope="module")
def qr():
    return js("common.js", "qr.js")


GF_EXP = [1]
for _ in range(254):
    GF_EXP.append((GF_EXP[-1] << 1) ^ (0x11D if GF_EXP[-1] & 128 else 0))
GF_LOG = {v: i for i, v in enumerate(GF_EXP)}
MASKS = [lambda r, c: (r + c) % 2, lambda r, c: r % 2, lambda r, c: c % 3, lambda r, c: (r + c) % 3, lambda r, c: (r // 2 + c // 3) % 2,
         lambda r, c: r * c % 2 + r * c % 3, lambda r, c: (r * c % 2 + r * c % 3) % 2, lambda r, c: ((r + c) % 2 + r * c % 3) % 2]
CENTRES = {1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34], 7: [6, 22, 38], 8: [6, 24, 42], 9: [6, 26, 46], 10: [6, 28, 50]}
BLOCKS = {1: (10, [16]), 2: (16, [28]), 3: (26, [44]), 4: (18, [32] * 2), 5: (24, [43] * 2), 6: (16, [27] * 4), 7: (18, [31] * 4), 8: (22, [38] * 2 + [39] * 2),
          9: (22, [36] * 3 + [37] * 2), 10: (26, [43] * 4 + [44])}


def read_qr(m):
    """What a scanner does with a perfect picture, with every check on the way."""
    n = len(m)
    version = (n - 17) // 4
    finder = ["1111111", "1000001", "1011101", "1011101", "1011101", "1000001", "1111111"]
    for r0, c0 in ((0, 0), (0, n - 7), (n - 7, 0)):
        assert ["".join(str(int(v)) for v in m[r0 + i][c0:c0 + 7]) for i in range(7)] == finder
    assert all(m[6][i] == (i % 2 == 0) == m[i][6] for i in range(8, n - 8)) and m[n - 8][8]
    around = [(8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8), (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8)]
    bits = int("".join(str(int(m[r][c])) for r, c in around), 2)
    again = int("".join(str(int(m[r][c])) for r, c in [(n - 1 - i, 8) for i in range(7)] + [(8, n - 8 + i) for i in range(8)]), 2)
    assert bits == again
    bits ^= 0x5412
    rest = bits
    for i in range(14, 9, -1):
        if rest >> i & 1:
            rest ^= 0x537 << (i - 10)
    assert rest == 0 and bits >> 13 == 0            # a valid format, and error correction level M
    mask = MASKS[bits >> 10 & 7]
    fixed = {(r, c) for r in range(9) for c in range(9)} | {(r, c) for r in range(9) for c in range(n - 8, n)} | {(r, c) for r in range(n - 8, n) for c in range(9)}
    fixed |= {(6, i) for i in range(n)} | {(i, 6) for i in range(n)}
    for r in CENTRES[version]:
        for c in CENTRES[version]:
            if (r, c) not in ((6, 6), (6, n - 7), (n - 7, 6)):
                fixed |= {(r + i, c + k) for i in range(-2, 3) for k in range(-2, 3)}
    if version >= 7:
        fixed |= {(i, n - 11 + k) for i in range(6) for k in range(3)} | {(n - 11 + k, i) for i in range(6) for k in range(3)}
    stream, up, right = [], True, n - 1
    while right > 0:
        right -= right == 6
        for i in range(n):
            r = n - 1 - i if up else i
            stream += [int(m[r][c]) ^ (mask(r, c) == 0) for c in (right, right - 1) if (r, c) not in fixed]
        right, up = right - 2, not up
    words_ = [int("".join(map(str, stream[i:i + 8])), 2) for i in range(0, len(stream) // 8 * 8, 8)]
    extra, sizes = BLOCKS[version]
    blocks = [[] for _ in sizes]
    for i in range(max(sizes)):
        for b, size in zip(blocks, sizes):
            if i < size:
                b.append(words_.pop(0))
    for _ in range(extra):
        for b in blocks:
            b.append(words_.pop(0))
    for b in blocks:                                # every block is a valid Reed-Solomon word
        for power in range(extra):
            value = 0
            for v in b:
                value = v ^ (GF_EXP[(GF_LOG[value] + power) % 255] if value else 0)
            assert value == 0
    data = "".join(f"{v:08b}" for b, size in zip(blocks, sizes) for v in b[:size])
    assert data[:4] == "0100"
    long = 8 if version < 10 else 16
    count = int(data[4:4 + long], 2)
    return bytes(int(data[4 + long + 8 * i:12 + long + 8 * i], 2) for i in range(count)).decode()


@pytest.mark.parametrize("text", ["https://my-computer.tail1a2b3c.ts.net:8443/#pair=K7M2QXPA", "a", "ส่องด้วยกล้อง", "x" * 14, "x" * 15, "x" * 122, "x" * 123, "x" * 180, "x" * 181, "x" * 213])
def test_a_qr_code_can_be_read_back(qr, text):
    assert read_qr(qr(f"qrCode({json.dumps(text)})")) == text


@pytest.mark.parametrize("mask", range(8))
def test_every_mask_can_be_read_back(qr, mask):
    assert read_qr(qr(f"qrCode('https://example.org/{mask}', {mask})")) == f"https://example.org/{mask}"


def test_a_text_that_does_not_fit_is_refused(qr):
    assert qr("(() => { try { qrCode('x'.repeat(214)); return 'made'; } catch (e) { return e.name; } })()") == "RangeError"


# ---------------------------------------------------------------- the pages themselves


def test_the_pages_load_nothing_from_outside_and_run_no_script_from_text():
    from khubin.ui.page import POLICY, TYPES
    assert "http" not in POLICY and "unsafe" not in POLICY and POLICY.startswith("default-src 'none'")
    for f in WEB.rglob("*"):
        if f.suffix in (".js", ".html", ".css"):
            code = f.read_text("utf-8")
            assert not re.search(r"https?://(?!www\.w3\.org/2000/svg)", code), f.name
            assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\(|new Function|style=\"|\son\w+=\"", code), f.name
        assert f.is_dir() or f.suffix in TYPES or f.name == "OFL.txt", f.name


def test_the_icon_is_drawn_like_the_mark():
    head = js("common.js")("HEAD")
    assert (WEB.parent / "icons" / "khubin.svg").read_text().count(head) == 2
