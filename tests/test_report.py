"""A report may be read by everybody. Whatever stands in the log, only what we know gets into it."""
import random
import urllib.parse

import pytest

from khubin import report


@pytest.fixture(autouse=True)
def our_files(tmp_path, monkeypatch):
    """A program folder with just the files that the logs below speak of."""
    here = tmp_path / "khubin"
    for name in ("core/session.py", "core/brain.py", "ui/app.py"):
        (here / name).parent.mkdir(parents=True, exist_ok=True)
        (here / name).touch()
    monkeypatch.setattr(report, "HERE", here)


SECRETS = ["สมชาย ใจดี", "somchai", "anan@example.com", "/home/somchai", r"C:\Users\สมชาย", "โอนเงิน 38,734 บาท", "hunter2", "ส่งเมลถึงหมอ", "0812345678", "AB-1234", "bank.example"]

LOG = r'''2026-12-26 09:00:00,001 INFO khubin 1.0.0 starting on win
2026-12-26 09:00:01,001 INFO driver is ready
2026-12-26 09:00:01,101 INFO [ears] loading /home/somchai/.local/share/khubin/models/ears
2026-12-26 09:00:01,201 ERROR ears did not start: [Errno 2] No such file: '/home/somchai/models/encoder.onnx'
2026-12-26 09:00:02,001 ERROR ears ended with -9 (1 times in the last minute)
2026-12-26 09:00:03,001 ERROR ears ended with -9 (2 times in the last minute)
2026-12-26 09:00:05,000 INFO turn {"n": 1, "look_ms": 90, "first_text_ms": 1100, "actions": 2, "tokens": 3900, "asked": "ส่งเมลถึงหมอ"}
2026-12-26 09:00:06,000 INFO action {"n": 1, "verb": "type", "label": "hunter2", "x": 3, "y": 4, "ok": false, "err": "stale", "ms": 12, "text": "โอนเงิน 38,734 บาท"}
2026-12-26 09:00:06,100 INFO action {"n": 2, "verb": "anan@example.com", "ok": true, "err": "to anan@example.com", "ms": "0812345678"}
2026-12-26 09:00:07,000 INFO task {"result": "fail", "text": "สมชาย ใจดี", "seconds": 4.2, "turns": 1, "actions": 2}
2026-12-26 09:00:08,000 ERROR Task exception was never retrieved
future: <Task finished name='Task-17' coro=<App.run() done, defined at C:\Users\สมชาย\khubin\core\app.py:93> exception=KeyError('AB-1234')>
Traceback (most recent call last):
  File "C:\Users\สมชาย\AppData\Local\Programs\KhubinDesktop\app\khubin\core\session.py", line 104, in submit
    raise KeyError("AB-1234")
  File "C:\Users\สมชาย\AppData\Local\Programs\KhubinDesktop\python314.zip\json\decoder.py", line 9, in decode
KeyError: 'AB-1234'
2026-12-26 09:00:09,000 WARNING driver: no_line the window "bank.example" has gone
2026-12-26 09:00:10,000 INFO the window of somchai says hunter2
'''


def test_only_what_we_know_gets_in():
    said, left = report.events(LOG.splitlines())
    whole = "\n".join(said)
    for secret in SECRETS:
        assert secret not in whole, secret
    assert said == [
        "09:00:00 start 1.0.0 win", "09:00:01 driver ready", "09:00:01 ears did not start", "09:00:02 ears ended with -9, 1 in a minute",
        "09:00:03 ears ended with -9, 2 in a minute", "09:00:05 turn n=1 look_ms=90 first_text_ms=1100 actions=2 tokens=3900",
        "09:00:06 action n=1 verb=type ok=False err=stale ms=12", "09:00:06 action n=2 ok=True", "09:00:07 task result=fail seconds=4.2 turns=1 actions=2",
        "09:00:08 KeyError in khubin/core/session.py:104 submit", "09:00:09 driver says ?"]
    assert left == 4


def test_a_mistake_is_told_by_its_kind_and_our_own_place():
    said, _ = report.events(['2026-12-26 09:00:08,000 ERROR x', 'Traceback (most recent call last):', '  File "/home/somchai/khubin/ui/app.py", line 7, in <module>',
                             "    open('/home/somchai/diary')", "json.decoder.JSONDecodeError: Expecting value: 'hunter2'"])
    assert said == ["09:00:08 JSONDecodeError in khubin/ui/app.py:7 <module>"]


@pytest.mark.parametrize("path", ["/home/somchai/khubin/diary.py", "/home/khubin/somchai/x.py", r"C:\Users\khubin\private\app.py", "/usr/lib/python3/json.py"])
def test_files_that_are_not_ours_are_not_named(path):
    said, _ = report.events(["2026-12-26 09:00:08,000 ERROR x", "Traceback (most recent call last):", f'  File "{path}", line 7, in f', "Secret of Anan: x"])
    assert said == ["09:00:08 a mistake"]


def test_random_logs_give_nothing_away():
    """Pieces of real lines, mixed with secrets in every place."""
    r = random.Random(7)
    shapes = [*(line.split(" ", 3)[-1] for line in LOG.splitlines()), "driver: {} {}", "shortcut {}: {}", "khubin {} starting on {}", "a connection was refused: {}",
              "{} is ready", "driver hangs in {}; starting it again", '  File "{}", line 3, in {}', "Traceback (most recent call last):", "{}Error: {}", "settings: {}",
              "the AI is reached through {}", "the AI is reached through khubin.{}", "there is no AI: {}", "nothing here opens {}: {}"]
    for _ in range(3000):
        lines = []
        for _ in range(r.randint(1, 8)):
            s = r.choice(shapes)
            for _ in range(s.count("{}")):
                s = s.replace("{}", r.choice(SECRETS), 1)
            words = s.split(" ")
            if r.random() < 0.5:
                words.insert(r.randrange(len(words) + 1), r.choice(SECRETS))
            lines.append(("2026-12-26 09:00:08,000 INFO " if r.random() < 0.7 else "") + " ".join(words))
        whole = "\n".join(report.events(lines)[0])
        for secret in SECRETS:
            assert secret not in whole, (secret, lines)


def test_words_that_are_not_ours_become_a_question_mark():
    said, left = report.events(["2026-12-26 09:00:08,000 WARNING driver: somchai has a problem", "2026-12-26 09:00:08,000 INFO a connection was refused: Mac (Safari) of Anan",
                                "2026-12-26 09:00:08,000 INFO a connection was refused: time"])
    assert said == ["09:00:08 driver says ?", "09:00:08 phone refused: ?", "09:00:08 phone refused: time"] and left == 0


def test_which_ai_it_is_can_be_told_but_not_whose_file():
    line = "2026-12-26 09:00:08,000 INFO the AI is reached through "
    said, _ = report.events([line + "khubin.core.brain", line + "khubin.core.somchai", line + "somchai_brain"])
    assert said == ["09:00:08 the AI is reached through core.brain", *["09:00:08 the AI is reached through a file of their own"] * 2]


def the_report(log=LOG):
    checks = [(True, "The key for Claude works"), (False, "Screen control does not work: C:\\Users\\สมชาย is not a folder"), (None, "Reachable from phone and Mac at https://somchai.example")]
    return report.text("Windows 11, build 26200, AMD64", checks, {"state": "idle", "trouble": "/home/somchai", "ears": "no_mic", "mics": 0, "parts": {"driver": True, "ears": False}}, log.splitlines(), "1.0.0")


def test_the_whole_report():
    r = the_report()
    for secret in SECRETS:
        assert secret not in r, secret
    assert "NO  Screen control does not work\n" in r and "not running: ears" in r and "trouble ?" in r and "ears no_mic" in r
    assert r.isascii(), "then it needs little room in an address"


def test_the_address_fits_and_keeps_the_newest():
    log = "\n".join(f"2026-12-26 09:{i // 60:02}:{i % 60:02},000 INFO turn {{\"n\": {i}, \"look_ms\": {i}, \"tokens\": 100000}}" for i in range(600))
    link = report.address(the_report(log), "Windows 11")
    assert len(link) <= report.LONGEST
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(link).query)
    assert q["template"] == ["problem.yml"] and "n=599" in q["report"][0] and "Khubin 1.0.0" in q["report"][0]


def test_equal_events_in_a_row_are_counted():
    assert report.short(["09:00:01 ears did not start", "09:00:04 ears did not start", "09:00:05 end"]) == ["09:00:04 ears did not start  (2 times)", "09:00:05 end"]


def test_the_name_of_a_service_or_a_model_is_the_persons_own(home, monkeypatch):
    """"Reaches llm.somchai-trading.example" stood in the report, for everybody to read."""
    from khubin import doctor, host
    from khubin.core.brain import Check
    from khubin.core.settings import Settings
    from khubin.host import linux
    names = ("Reaches llm.somchai-trading.example", "Ollama has the model somchai-finetune", "llm.somchai-trading.example does not accept the key")
    monkeypatch.setattr(doctor, "load", lambda: type("Theirs", (), {"check": staticmethod(lambda: [Check(ok, n, n) for ok, n in zip((True, None, False), names)])}))
    monkeypatch.setattr(host, "trouble", lambda: "")
    monkeypatch.setattr(host, "tailscale", lambda: ("", ""))
    monkeypatch.setattr(host, "TEXTS", linux.TEXTS)
    Settings().set("hearing", {"way": "other", "of": {"other": {"address": "http://somchai-pc:8000/v1", "model": "somchai-whisper"}}})
    trouble = {"way": "other", "trouble": "slow", "says": "somchai-pc is too slow at the moment"}
    said, _ = report.collect({"state": "idle", "hearing": trouble})
    assert "somchai" not in said and "Ollama" not in said and "NO  The AI: something is wrong" in said, said
    assert "-   Speech recognition by other at home\n" in said and "hearing slow," in said, said
    assert "hearing ?," in report.collect({"hearing": {**trouble, "trouble": "somchai"}})[0] and "hearing fine," in report.collect({"state": "idle"})[0]
    assert [c.en for c in doctor.ai()] == list(names), "in the terminal of the person it stands in full"


def test_no_mail_without_an_address():
    assert report.mail(the_report()) == ""
    assert len(report.mail(the_report(), "help@example.org")) <= 1900


@pytest.mark.parametrize("log", [[], [""], ["Traceback (most recent call last):"], ["turn {"], ["2026-12-26 09:00:08,000 INFO turn [1]"]])
def test_odd_logs(log):
    said, _ = report.events(log)
    assert said == []
