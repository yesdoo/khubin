"""Desktop files: which programs there are, and the exact words that start them."""
import os
import stat

import pytest

from khubin.driver.linux import apps_files, programs
from khubin.driver.linux.apps_files import command, words


@pytest.fixture
def share(tmp_path, monkeypatch):
    """Two folders with desktop files, the person's own first; write(folder, id, text) puts one there."""
    own, system = tmp_path / "own", tmp_path / "system"
    monkeypatch.setenv("XDG_DATA_HOME", str(own))
    monkeypatch.setenv("XDG_DATA_DIRS", f"{system}:/nowhere/at/all")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "ubuntu:GNOME")

    def write(where, id_, text, head="[Desktop Entry]\nType=Application\n"):
        f = tmp_path / where / "applications" / f"{id_}.desktop"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes((head + text).encode("utf-8", "surrogateescape"))
        return f
    return write


def ids():
    return {id_ for id_, p in apps_files.programs().items() if not p.hidden}


def test_the_persons_own_file_comes_first_and_can_hide_a_program(share):
    share("system", "a", "Name=A\nExec=true\n")
    share("system", "b", "Name=B\nExec=true\n")
    share("system", "kde4/c", "Name=C\nExec=true\n")
    assert ids() == {"a", "b", "kde4-c"}
    share("own", "a", "Name=My A\nExec=true --mine\n")
    share("own", "b", "Name=B\nExec=true\nHidden=true\n")
    assert apps_files.programs()["a"].name == "My A" and "b" not in ids()


def test_a_change_is_noticed(share):
    f = share("system", "a", "Name=A\nExec=true\n")
    first = apps_files.programs()
    assert apps_files.programs() is first            # nothing is read again without a reason
    f.write_text("[Desktop Entry]\nType=Application\nName=Other\nExec=true\n")
    os.utime(f, (1, 1))
    assert apps_files.programs()["a"].name == "Other"
    f.unlink()
    assert ids() == set()


@pytest.mark.parametrize("text,there", [
    ("Name=A\nExec=true\n", True),
    ("Name=A\nExec=true\nNoDisplay=true\n", False),
    ("Name=A\nExec=true\nOnlyShowIn=KDE;\n", False), ("Name=A\nExec=true\nOnlyShowIn=KDE;GNOME;\n", True), ("Name=A\nExec=true\nNotShowIn=GNOME;\n", False),
    ("Name=A\nExec=true\nTryExec=surely-not-installed\n", False), ("Name=A\nExec=true\nTryExec=sh\n", True),
    ("Name=A\nExec=surely-not-installed %U\n", False), ("Name=A\nExec=/nowhere/x\n", False), ("Name=A\nExec=env LANG=C true\n", True), ("Name=A\nExec=env LANG=C nothing-there\n", False),
    ("Name=A\n", False), ("Exec=true\n", False), ("Name=A\nExec=\n", False), ("Name=A\nExec=\"true\n", False),
    ("Name=A\nDBusActivatable=true\n", True),
])
def test_what_belongs_in_the_menu(share, text, there):
    share("system", "a", text)
    assert ("a" in ids()) is there


def test_strange_files_do_no_harm(share):
    share("system", "good", "Name=Good\nExec=true\n")
    share("system", "empty", "", head="")
    share("system", "binary", "\udcff\udcfe\x00\x01=\n[[\n]]\n", head="")
    share("system", "nogroup", "Name=X\nExec=true\n", head="")
    share("system", "latin", "Name=Caf\udce9\nExec=true\n")
    share("system", "loop", "Name=L\nExec=true\n").with_name("away.desktop").symlink_to("/nowhere/gone.desktop")
    (share("system", "round/deep", "Name=D\nExec=true\n").parent / "circle").symlink_to("..")
    secret = share("system", "locked", "Name=X\nExec=true\n")
    secret.chmod(0)
    assert {"good", "latin", "loop", "round-deep"} <= ids() and not {"empty", "binary", "nogroup", "locked", "away"} & ids()
    secret.chmod(stat.S_IRUSR | stat.S_IWUSR)


def test_thai_names_count_whatever_the_language_of_the_desktop(share):
    share("system", "a", "Name=Camera\nName[de]=Kamera\nName[th]=กล้อง\nGenericName[th]=ถ่ายรูป\nKeywords[th]=ภาพ;วิดีโอ;\nExec=true\n")
    p = apps_files.programs()["a"]
    assert p.name == "Camera" and p.names == ("Camera", "กล้อง") and p.kinds == ("ถ่ายรูป",) and p.keywords == ("ภาพ", "วิดีโอ")


def test_snaps_only_where_they_can_run(monkeypatch):
    snap = "/var/lib/snapd/desktop/applications"
    monkeypatch.delenv("XDG_DATA_DIRS", raising=False)
    monkeypatch.setenv("HOME", "/home/somebody")
    assert snap in map(str, apps_files.folders()) and "/usr/share/applications" in map(str, apps_files.folders())
    monkeypatch.setenv("HOME", "/tmp/elsewhere")
    assert snap not in map(str, apps_files.folders())


@pytest.mark.parametrize("line,out", [
    ("a b  c", ["a", "b", "c"]), ('a "b c" d', ["a", "b c", "d"]), (r'a "b \"c\" \$x \`y\` \\z"', ["a", 'b "c" $x `y` \\z']), ("a 'b \"c\"' d", ["a", 'b "c"', "d"]),
    (r"a b\ c", ["a", "b c"]), ('a ""', ["a", ""]), ('a x"y z"w', ["a", "xy zw"]), ("", []), ("a;b|c&&$(d) `e`", ["a;b|c&&$(d)", "`e`"]), ("ก ข", ["ก", "ข"]),
])
def test_words(line, out):
    assert [w.text for w in words(line)] == out


@pytest.mark.parametrize("line", ['a "b', "a 'b", '"'])
def test_open_quotes(line):
    with pytest.raises(ValueError):
        words(line)


U1, U2, F1 = "https://a.b/?x=1&y=%20", "https://c.d/", "file:///home/x/%E0%B8%81%20b.txt"


@pytest.mark.parametrize("line,urls,out", [
    ("p %U", (), ["p"]), ("p %U", (U1, U2), ["p", U1, U2]), ("p %u", (U1, U2), ["p", U1]), ("p --url=%u -x", (U1,), ["p", f"--url={U1}", "-x"]),
    ("p %F", (F1,), ["p", "/home/x/ก b.txt"]), ("p %f", (F1,), ["p", "/home/x/ก b.txt"]), ("p", (U1,), ["p", U1]), ("p", (F1,), ["p", "/home/x/ก b.txt"]),
    ("p %i --name %c --file %k 100%%", (), ["p", "--icon", "pic", "--name", "My name", "--file", "/x/p.desktop", "100%"]),
    ("p %d %D %n %N %v %m %z", (), ["p"]), ('p "%U"', (U1,), ["p", "%U", U1]),
])
def test_place_holders(share, line, urls, out):
    share("system", "p", "Name=My name\nExec=true\nIcon=pic\n")
    p = apps_files.programs()["p"]._replace(exec=line, file="/x/p.desktop")
    assert command(p, urls=urls) == out


@pytest.mark.parametrize("line,out", [
    ("p --a %U", ["p", "--a", "OPT", U1]), ("p --a", ["p", "--a", "OPT", U1]),
    ("flatpak run --file-forwarding com.x.Y @@u %U @@", ["flatpak", "run", "--file-forwarding", "com.x.Y", "OPT", "@@u", U1, "@@"]),
])
def test_our_own_options_stand_before_the_addresses(share, line, out):
    share("system", "p", "Name=P\nExec=true\n")
    assert command(apps_files.programs()["p"]._replace(exec=line), urls=(U1,), extra=("OPT",)) == out


def test_escapes_of_the_file_format(share):
    share("system", "p", "Name=A\\sB\\\\C\nExec=true \"a\\\\\\\\b\"\nKeywords=x\\;y;z;\n")
    p = apps_files.programs()["p"]
    assert p.name == "A B\\C" and command(p) == ["true", "a\\b"] and p.keywords == ("x;y", "z")


@pytest.mark.parametrize("line,flag", [
    ("/usr/bin/google-chrome-stable %U", True), ("chromium-browser %U", True), ("microsoft-edge-stable %U", True), ("brave-browser-stable %U", True),
    ("env A=b /opt/google/chrome/google-chrome --app-id=xyz", True), ("/usr/bin/flatpak run --branch=stable com.google.Chrome @@u %U @@", True),
    ("firefox %u", False), ("/home/me/operations/tool %U", False), ("/opt/chrome-tools/convert %U", False), ("flatpak run org.gnome.Maps", False),
])
def test_only_chromium_browsers_are_told_to_show_their_pages(share, line, flag):
    share("system", "p", "Name=P\nExec=true\n")
    runs = os.path.basename(apps_files.main_program(line))
    assert ("--force-renderer-accessibility" in programs._command(apps_files.programs()["p"]._replace(exec=line, runs=runs))) is flag


def test_one_more_window_uses_the_programs_own_way(share):
    share("system", "p", "Name=P\nExec=true --normal\nActions=private;new-window;\n[Desktop Action private]\nName=x\nExec=true --private\n"
                         "[Desktop Action new-window]\nName=New\nExec=true --more\n")
    p = apps_files.programs()["p"]
    assert programs._command(p) == ["true", "--normal"] and programs._command(p, new=True) == ["true", "--more"]


def test_a_program_for_the_terminal_gets_one(share, monkeypatch):
    share("system", "p", "Name=P\nExec=true %F\nTerminal=true\n")
    p = apps_files.programs()["p"]
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/x" if name == "gnome-terminal" else None)
    assert programs._command(p) == ["gnome-terminal", "--", "true"]
    monkeypatch.setattr("shutil.which", lambda name: None)
    with pytest.raises(OSError):
        programs._command(p)
