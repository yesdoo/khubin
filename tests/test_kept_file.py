import os
import subprocess
import sys

import pytest

from khubin.host import kept_file
from khubin.host.kept_file import KeptFile

RECORD = {"email": "person@example.com", "name": "ก ไก่", "refresh": "x" * 4000, "ends": 1.5}


def test_it_comes_back_and_nobody_else_can_read_it(tmp_path):
    f = KeptFile(tmp_path / "new folder" / "chatgpt.json")
    assert f.load() is None
    f.save({"old": 1})
    f.save(RECORD)
    assert f.load() == RECORD and [p.name for p in f.path.parent.iterdir()] == ["chatgpt.json"]
    if sys.platform == "win32":
        assert b"person@example.com" not in f.path.read_bytes() and b"xxxx" not in f.path.read_bytes()
    else:
        assert f.path.stat().st_mode & 0o777 == 0o600


def test_an_open_file_of_the_same_name_does_not_stay_open_to_all(tmp_path):
    f = KeptFile(tmp_path / "chatgpt.json")
    (tmp_path / "chatgpt.json.new").write_text("left over")
    f.save(RECORD)
    assert f.load() == RECORD and (sys.platform == "win32" or f.path.stat().st_mode & 0o777 == 0o600)


@pytest.mark.parametrize("raw", [b"", b"{", b"[1]", b"\x01\x00\x00\x00 from another computer", b"\xff\xfe"])
def test_a_file_that_is_of_no_use(tmp_path, raw):
    f = KeptFile(tmp_path / "chatgpt.json")
    f.path.write_bytes(raw)
    assert f.load() is None


def test_a_virus_scanner_holds_it_for_a_moment(tmp_path, monkeypatch):
    real, tries = kept_file.os.replace, []

    def replace(a, b):
        tries.append(a)
        if len(tries) < 3:
            raise PermissionError(13, "in use")
        return real(a, b)
    monkeypatch.setattr(kept_file.os, "replace", replace)
    monkeypatch.setattr(kept_file.time, "sleep", lambda s: None)
    f = KeptFile(tmp_path / "chatgpt.json")
    f.save(RECORD)
    assert f.load() == RECORD and len(tries) == 3
    monkeypatch.setattr(kept_file.os, "replace", lambda a, b: (_ for _ in ()).throw(PermissionError(13, "in use")))
    with pytest.raises(PermissionError):
        f.save({"new": 1})
    assert f.load() == RECORD                                   # the old one is still there


def test_an_error_does_not_tell_what_was_to_be_kept(tmp_path):
    (tmp_path / "file").write_text("in the way")
    with pytest.raises(OSError) as e:
        KeptFile(tmp_path / "file" / "chatgpt.json").save(RECORD)
    assert "xxxx" not in str(e.value) and "person" not in str(e.value)


def test_one_process_at_a_time(tmp_path):
    f = KeptFile(tmp_path / "chatgpt.json")
    other = """import sys; sys.path.insert(0, sys.argv[1])
from pathlib import Path; from kept_file import KeptFile
held = KeptFile(Path(sys.argv[2])).take(); print(held is not None, flush=True); sys.stdin.readline()"""

    def start():
        p = subprocess.Popen([sys.executable, "-c", other, os.path.dirname(kept_file.__file__), str(f.path)], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, text=True)
        return p, p.stdout.readline().strip()
    p, got = start()
    assert got == "True" and f.take() is None
    p.kill()                                                    # it dies with the lock in its hand
    p.communicate()
    held = f.take()
    assert held is not None
    q, got = start()
    assert got == "False"
    q.communicate("\n")
    held.close()
    f.take().close()


def test_a_folder_that_does_not_exist_stops_nobody(tmp_path):
    KeptFile(tmp_path / "not there" / "chatgpt.json").take().close()
