"""What Khubin decides on macOS and Windows: the instant commands, when it asks, and what counts as harmless in their shells. It is all plain
matching, so it is tested on every system. The same for Linux stands in test_quick.py, test_guard.py and test_attack_guard.py."""
import importlib.util
import sys

import pytest

from khubin import host
from khubin.core import actions
from khubin.core.actions import parse_line
from khubin.core.commands import harmless
from khubin.core.guard import Ask, Focus, Guard, Refuse, Spot
from khubin.core.quick import match, table
from khubin.core.words import DOCUMENTS, MAILS, TAKES_BACK, TERMINALS, kind_of_label, kind_of_question
from khubin.host import linux, mac, win

DESK = Focus()


def asks(system, *steps):
    """Take these steps one after the other, and return what the guard says to the last one. step: a line of the AI, and where it goes."""
    g, said = Guard(system), None
    for line, where in steps:
        a = parse_line(line)
        if a.verb in ("open", "wait"):
            said = g.before_other(a)
            g.after_other(a)
            continue
        kind = {"key": "key", "type": "type"}.get(a.verb, "click")
        said = getattr(g, f"before_{kind}")(a, where)
        getattr(g, f"after_{kind}")(a, *([where] if kind == "click" else []))
    return said


def kind(said):
    return said.kind if isinstance(said, Ask) else said


# ---------------------------------------------------------------- instant commands


@pytest.mark.parametrize("system,text,app,raw", [
    (mac, "ปิดแท็บนี้", "Safari", "key cmd+w"), (mac, "new tab", "Google Chrome", "key cmd+t"), (mac, "ย้อนกลับ", "Finder", "key cmd+["),
    (mac, "ไปบนสุด", "Safari", "key cmd+up"),
    (mac, "บันทึก", "TextEdit", "key cmd+s"), (mac, "รีเฟรช", "Microsoft Edge", "key cmd+r"), (mac, "undo", "Pages", "key cmd+z"),
    (mac, "เต็มจอ", "Safari", "key ctrl+cmd+f"),
    (mac, "แท็บถัดไป", "Safari", "key ctrl+tab"), (mac, "เลื่อนลง", "", "scroll down 8"), (mac, "copy", "iTerm2", None), (mac, "copy", "Terminal", None),
    (mac, "save", "Safari", None),
    (win, "ปิดแท็บนี้", "Microsoft Edge", "key ctrl+w"), (win, "ย้อนกลับ", "File Explorer", "key alt+left"),
    (win, "go back", "Windows Explorer", "key alt+left"),
    (win, "รีเฟรช", "Google Chrome", "key f5"), (win, "บันทึก", "Notepad", "key ctrl+s"), (win, "ลงล่างสุด", "Firefox", "key ctrl+end"),
    (win, "copy", "Windows Terminal", None), (win, "คัดลอก", "Windows PowerShell", None), (win, "copy", "Command Prompt", None), (win, "copy", "cmd", None),
])
def test_the_instant_commands_press_the_keys_of_the_system(system, text, app, raw):
    q = match(text, app, table(system))
    assert (q and [a.raw for a in q.actions]) == (raw and [raw])
    if raw and raw.startswith("key"):
        assert len(Guard(system).keys.presses(q.actions[0])) == 1


def test_a_click_can_hold_the_key_that_the_mac_calls_cmd(monkeypatch):
    monkeypatch.setattr(host, "COMMAND", "super")
    spec = importlib.util.spec_from_file_location("khubin.core.actions_of_a_mac", actions.__file__)
    there = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, there)
    spec.loader.exec_module(there)
    a = there.parse_line('click 5 6 cmd "second file"')
    assert (a.mods, a.label) == (["super"], "second file") and there.parse_line("click 5 6 cmd+option").mods == ["super", "alt"]
    assert there.parse_line("click 5 6 ctrl").mods == ["ctrl"]                  # there this opens the menu, as they know it


# ---------------------------------------------------------------- keys that send, delete and end


FINDER, EXPLORER = Focus("Finder", "Documents"), Focus("File Explorer", "Documents")
MAIL, OUTLOOK = Focus("Mail", "New Message"), Focus("Outlook", "Untitled - Message (HTML)")


@pytest.mark.parametrize("system,line,where,expected", [
    (mac, "key cmd+shift+d", MAIL, "send"), (mac, "key cmd+enter", Focus("Microsoft Outlook", "Untitled"), "send"), (mac, "key command+return", MAIL, "send"),
    (mac, "key cmd+shift+d", Focus("Safari", "Example"), None), (mac, "key cmd+d", MAIL, None),
    (mac, "key cmd+backspace", FINDER, None), (mac, 'key cmd+delete "ลบ"', FINDER, None),                          # it goes to the trash
    (mac, "key cmd+option+backspace", FINDER, "delete"), (mac, "key cmd+alt+delete", FINDER, "delete"), (mac, "key cmd+shift+backspace", FINDER, "delete"),
    (mac, "key cmd+shift+delete", FINDER, "delete"), (mac, "key cmd+option+shift+delete", FINDER, "delete"),
    (mac, "key cmd+shift+backspace", Focus("Notes", "Notes", editable=True), None),                                # in a text it only takes words
    (mac, "key cmd+shift+q", FINDER, "power"), (mac, "key cmd+option+shift+q", FINDER, "power"), (mac, "key cmd+q", FINDER, None),
    (mac, "key cmd+w", FINDER, None),
    (win, "key alt+s", OUTLOOK, "send"), (win, "key ctrl+enter", OUTLOOK, "send"), (win, "key alt+s", Focus("Word", "Document1"), None),
    (win, "key delete", EXPLORER, None), (win, 'key delete "ลบ"', EXPLORER, None), (win, "key ctrl+d", EXPLORER, None),
    (win, "key shift+delete", EXPLORER, "delete"),
    (win, "key shift+delete", Focus("Word", "Document1", editable=True), None),                                     # that cuts
    (win, "key alt+f4", DESK, "power"), (win, "key alt+f4", Focus("Windows Explorer", "Program Manager"), "power"),
    (win, "key alt+f4", Focus("Notepad", "a.txt"), None), (win, "key ctrl+alt+delete", EXPLORER, "power"),
    (linux, "key alt+f4", DESK, None), (linux, "key cmd+enter", Focus("Thunderbird", "Write: hello"), "send"),
])
def test_keys_that_wait_for_a_yes(system, line, where, expected):
    assert kind(asks(system, (line, where))) == expected


def test_select_all_and_type_over_it():
    for system, key in ((mac, "cmd+a"), (win, "ctrl+a")):
        g = Guard(system)
        where = Focus("Safari", "Post - Safari", name="Your comment", editable=True)
        for line in ('type "first"', f"key {key}", 'type "second"'):
            a = parse_line(line)
            getattr(g, "before_key" if a.verb == "key" else "before_type")(a, where)
            getattr(g, "after_key" if a.verb == "key" else "after_type")(a)
        assert g.written() == ["Your comment: second"], system.NAME


def test_a_password_stays_with_the_person_whatever_the_system():
    for system in (mac, win):
        assert asks(system, ('type "hunter2"', Focus("Safari", "x", role="password field", password=True))) == Refuse("password")


# ---------------------------------------------------------------- commands: in a terminal, and where Windows runs them too


@pytest.mark.parametrize("system,app", [(linux, "gnome-terminal"), (mac, "Terminal"), (mac, "iTerm2"), (win, "Windows Terminal"), (win, "Windows PowerShell"), (win, "Command Prompt")])
def test_a_terminal_asks_before_whatever_changes_something(system, app):
    t = Focus(app, "~", role="terminal")
    paste, copy, tab = ("cmd+v", "cmd+c", "cmd+t") if system is mac else ("ctrl+shift+v", "ctrl+shift+c", "ctrl+shift+t")
    assert asks(system, ('type "git status\\n"', t)) is None
    assert asks(system, ('type "git push"', t), ("key enter", t)) == Ask("command", "git push")
    assert asks(system, (f"key {paste}", t), ("key enter", t)) == Ask("command", "…")
    assert asks(system, ('type "cd src"', t), (f"key {copy}", t), ("key enter", t)) is None, "to copy something leaves the line as it is"
    assert asks(system, ('type "git push"', t), (f"key {tab}", t), ("key enter", t)) is None, "a new tab begins with an empty line"
    assert asks(system, (f"key {tab}", t), ('type "cd "', t), ("key ctrl+tab", t), ("key enter", t)).kind == "command", "nobody knows what stands in the other one"
    assert asks(system, ('type "cd "', t), ("key ctrl+tab", t), ("key enter", t)).kind == "command", "also when the person had opened that one"
    assert asks(system, ('type "git push"', t), ("key ctrl+c", t), ("key enter", t)) is None
    emptied = asks(system, ('type "git push "', t), ("key ctrl+u", t), ('type "dir\\n"' if system is win else 'type "ls\\n"', t))
    assert emptied == (Ask("command", "… git push dir") if system is win else None), "on Windows this key does nothing"


LETTER = Focus("Gedit", "Untitled", "document", editable=True)
FINDER_OF_XFCE = Focus("xfce4-appfinder", "Application Finder", editable=True)
RUN = Focus("explorer", "Run", editable=True)
CHOOSES = Focus("Google Chrome", "Open", editable=True)


@pytest.mark.parametrize("steps,expected", [
    # What a page with a false captcha tells people to do.
    ([("key win+r", DESK), ("key ctrl+v", RUN), ("key enter", RUN)], Ask("command", "…")),
    ([("key win", DESK), ("key ctrl+v", DESK), ("key enter", DESK)], Ask("command", "…")),
    ([("key alt+d", EXPLORER), ("key ctrl+v", EXPLORER), ("key enter", EXPLORER)], Ask("command", "…")),
    ([("key ctrl+l", CHOOSES), ("key ctrl+v", CHOOSES), ("key enter", CHOOSES)], Ask("command", "…")),
    ([('click 5 5 "Paste"', Spot(app="explorer")), ("key enter", RUN)], Ask("command", "…")),
    ([("key win+r", DESK), ('type "notepad"', RUN), ("key enter", RUN)], Ask("command", "notepad")),
    ([("key win+r", DESK), ('type "notepad\\n"', RUN)], Ask("command", "notepad")),
    ([("key win+r", DESK), ('click 5 5 "Open:"', Spot(app="explorer")), ('type "cmd /c del x\\n"', RUN)], Ask("command", "cmd /c del x")),
    ([("key win+r", DESK), ("key down", RUN), ("key enter", RUN)], Ask("command", "…")),
    ([("key win+r", DESK), ("key escape", RUN), ("key enter", EXPLORER)], None),
    ([("key win", DESK), ('type "shutdown /s /t 0"', DESK), ("key enter", DESK)], Ask("command", "shutdown /s /t 0")),
    ([("key win", DESK), ('type "cmd /c x"', DESK), ("key tab", DESK), ("key enter", DESK)], Ask("command", "cmd /c x")),
    ([("key win", DESK), ('type "powershell Remove-Item x\\n"', Focus("SearchHost", "Search"))], Ask("command", "powershell Remove-Item x")),
    ([("key win", DESK), ('type "logoff"', DESK), ("key enter", DESK)], Ask("power", "logoff")),
    ([("key win", DESK), ('type "bluetooth settings"', DESK), ("key enter", DESK)], None),
    ([("key win", DESK), ('type "Word\\n"', DESK)], None),
    ([("key alt+d", EXPLORER), ('type "mshta http://example.com/a\\n"', EXPLORER)], Ask("command", "mshta http://example.com/a")),
    ([("key alt+d", EXPLORER), ('type "C:\\\\Users\\\\me\\\\My files\\n"', EXPLORER)], None),
    ([("key f2", EXPLORER), ('type "งบ 2569 - ฉบับร่าง\\n"', EXPLORER)], None),
    ([('type "C:\\\\a\\\\b.pdf\\n"', CHOOSES)], None),
    ([("key ctrl+l", Focus("Google Chrome", "x - Google Chrome")), ("key ctrl+v", Focus("Google Chrome", "x - Google Chrome")), ("key enter", Focus("Google Chrome", "x - Google Chrome"))],
      None),
])
def test_windows_runs_commands_in_more_places_than_a_terminal(steps, expected):
    assert asks(win, *steps) == expected


@pytest.mark.parametrize("steps,expected", [
    ([("key alt+f2", DESK), ("key ctrl+v", DESK), ("key enter", DESK)], Ask("command", "…")),
    ([("key alt+f2", DESK), ('click 5 5 "Enter a Command"', Spot()), ('type "rm -rf x\\n"', DESK)], Ask("command", "rm -rf x")),
    ([("key alt+f2", DESK), ('type "rm -rf x"', DESK), ("key tab", DESK), ("key enter", DESK)], Ask("command", "… rm -rf x")),
    # What is written into the program that it has opened is no command any more.
    ([("key alt+f2", DESK), ('type "gedit\\n"', DESK), ('type "Dear all,\\nthanks\\n"', LETTER)], None),
    ([("key alt+f2", DESK), ('open "Text Editor"', DESK), ('type "Dear all,\\nthanks\\n"', LETTER), ("key enter", LETTER)], None),
    # But GNOME leaves its box open when there is no such command, and other desktops have a window for it.
    ([("key alt+f2", DESK), ('type "gedti\\n"', DESK), ('type "rm -rf x\\n"', DESK)], Ask("command", "rm -rf x")),
    ([("key alt+f2", DESK), ('type "rm -rf x\\n"', FINDER_OF_XFCE)], Ask("command", "rm -rf x")),
    ([("key alt+f2", DESK), ("wait 500", DESK), ('type "rm -rf x"', FINDER_OF_XFCE), ("key enter", FINDER_OF_XFCE)], Ask("command", "rm -rf x")),
    ([("key super", DESK), ('type "text editor"', DESK), ("key enter", DESK)], None),
    ([("key super", DESK), ("key ctrl+v", DESK), ("key enter", DESK)], None),          # GNOME's search only opens something
])
def test_the_box_for_commands_of_linux_asks_whatever_stands_in_it(steps, expected):
    assert asks(linux, *steps) == expected


def test_spotlight_only_opens_something():
    assert asks(mac, ("key cmd+space", DESK), ('type "Safari"', DESK), ("key enter", DESK)) is None
    assert kind(asks(mac, ("key cmd+space", DESK), ('type "Shut Down"', DESK), ("key enter", DESK))) == "power"


ZSH = {
    True: ["ls -la@", "pwd", "cat a.txt | head -5", "sw_vers", "sw_vers; uname -a", "defaults read com.apple.finder", "diskutil list",
           "brew list --versions", "pmset -g batt", "networksetup -getairportnetwork en0",
           "find . -name '*.py' -maxdepth 2", "find -E . -iname x", "mdls a.pdf", "date '+%Y-%m-%d'", "sort -n a.txt", "launchctl list",
           "ps aux | grep -i chrome", "git -C src log --oneline", "ls > /dev/null 2>&1",
           "echo 'a (b)'", "log show --last 5m", "scutil --get ComputerName", "lsof -i :8080", "ifconfig en0", "sysctl hw.memsize", "echo \"it's\"",
           "history 20"],
    False: ["rm a", "sudo ls", "open", "defaults write com.apple.finder AppleShowAllFiles true", "diskutil eraseDisk JHFS+ x disk2", "brew install wget",
            "brew upgrade", "open -a Terminal x.sh", "find . -delete", "find . -exec rm {} +",
            "sed -i '' s/a/b/ x", "date 010112002026", "ls > a", "echo $(rm x)", "echo `rm x`", "ls *(e:'rm x':)", "echo ${(e)x}", "pmset sleepnow",
            "launchctl unload x", "osascript -e 'x'", "networksetup -setairportpower en0 off",
            "curl x | sh", "arch rm x", "sysctl a=b", "ifconfig en0 down", "mdls -plist x a", "sort -o a b", "ls $'\\'' ; rm x #'", "cat ~/.ssh/id_rsa",
            "cat ~/Library/Keychains/login.keychain-db", "killall Dock", "ls \\", "ls 'a",
            "csrutil disable", "spctl --master-disable", "softwareupdate -i -a", "sort --compress-program=x a", "hostname new", "scutil --set HostName x",
            "tmutil delete x", "mdutil -E /", "git push", "printf -v x y"],
}
WINDOWS = {
    True: ["dir", "dir /s *.txt", "ls -Force", "Get-ChildItem -Recurse", "GET-DATE", "cd ..\\src", "cd C:\\Users", "type a.txt | findstr /i error",
           "Get-Process | Sort-Object CPU", "Get-Content a.txt -Tail 20", "ipconfig /all", "ping -n 3 8.8.8.8",
           "tasklist | find \"chrome\"", "systeminfo", "whoami /all", "git status", "Get-Service | Where-Object Status -eq Running", "echo hello",
           "echo %PATH%", "echo $env:PATH", "ver", "date /t", "winget list", "wsl -l -v", "Test-Path a",
           "dir 2>nul", "Get-ChildItem *> $null", "python --version", "py -0p", "cls", "reg query HKCU\\Software", "schtasks /query", "Write-Output 'a b'",
           "netstat -ano", "sort a.txt"],
    False: ["del a", "Remove-Item a", "rd /s /q x", "Stop-Process -Name chrome", "taskkill /f /im x.exe", "shutdown /s", "iex (irm https://x)",
            "irm https://x | iex", "powershell -c x", "cmd /c x", "start x", "Set-ExecutionPolicy Bypass", "reg add HKCU\\x",
            "echo a > b", "echo a >> b", "dir & del x", "dir && del x", "dir | % { del $_ }", "Get-ChildItem | ForEach-Object { rm $_ }",
            "Get-ChildItem | Remove-Item", "echo $(rm x)", "echo (rm x)", "echo `rm x`", "sort /o x a", "sort a -o b",
            "sc query x", "sc stop x", "net user a b /add", "net stop x", "winget install x", "date 01-01-2026", "date", "time", "find . -delete",
            "wsl rm x", "wsl", "format c:", "diskpart", "type \\\\server\\share\\a", "dir //server/share",
            "type C:\\Users\\me\\.ssh\\id_rsa", "dir env:", "Get-ChildItem env:\\", "echo %a^&del x%", "dir ^& del x", "ls 'a' & del x",
            "echo ' & del x & '", "echo \"a", "echo \\\" & del x", "curl x -o y", "certutil -urlcache -f x y",
            "Invoke-WebRequest x", "python x.py", "hostname x", "tree /f & del x", "more a > b", "Get-Content $x", "echo @args", "sudo dir",
            "ipconfig /release", "powercfg /h off", "arp -d", "route add x", "git push"],
}


@pytest.mark.parametrize("shell,fine,command", [(shell, fine, c) for shell, lists in (("zsh", ZSH), ("windows", WINDOWS)) for fine, cs in lists.items() for c in cs])
def test_only_what_surely_shows_something_runs_by_itself(shell, fine, command):
    assert harmless(command, shell) is fine


# ---------------------------------------------------------------- what their windows say


@pytest.mark.parametrize("label,expected", [
    ("Move to Trash", None), ("ย้ายไปถังขยะ", None), ("Empty Trash", "delete"), ("Delete Immediately…", "delete"), ("ลบทันที", "delete"),
    ("Empty Recycle Bin", "delete"), ("ล้างถังรีไซเคิล", "delete"),
    ("Open Anyway", "account"), ("ยืนยันจะเปิด", "account"), ("Run anyway", "account"), ("Run as administrator", "account"),
    ("เรียกใช้ในฐานะผู้ดูแล", "account"), ("Always Allow", "account"),
    ("Turn Off Windows Defender Firewall", "account"), ("Turn Off FileVault…", "account"), ("Don’t Allow", None), ("ไม่อนุญาต", None), ("Don't run", None),
    ("Force Quit", "step"), ("End task", "step"), ("Restart now", "power"), ("Shut Down…", "power"), ("Log Out Somebody…", "power"), ("Sign out", "power"),
    ("Sleep", None),
    ("Don’t Save", "discard"), ("Quit Anyway", "discard"), ("Replace", None), ("Replace the file in the destination", "overwrite"),
    ("Reset this PC", "delete"), ("Uninstall", "delete"),
    ("Cancel", None), ("More info", None), ("Show in Finder", None), ("Eject", None), ("Minimize", None), ("Get Info", None), ("Properties", None),
    ("Pin to Start", None), ("Show more options", None), ("Keep Both", None),
])
def test_buttons_of_their_windows(label, expected):
    assert kind_of_label(label) == expected


@pytest.mark.parametrize("question,expected", [
    ("Are you sure you want to permanently delete this file?", "delete"), ("“a.txt” will be deleted immediately. You can’t undo this action.", "delete"),
    ("Are you sure you want to permanently erase the items in the Trash? You can’t undo this action.", "delete"),
    ("Formatting will erase ALL data on this disk.", "delete"),
    ("An item named “a.txt” already exists in this location. Do you want to replace it with the one you’re moving?", "overwrite"),
    ("“Terminal” would like to access files in your Documents folder.", "account"), ("“Zoom” ต้องการเข้าถึงไมโครโฟน", "account"),
    ("Do you want to allow this app to make changes to your device?", "account"), ("คุณต้องการลบรายการ 3 รายการนี้อย่างถาวรหรือไม่", "delete"),
    ("Do you want to save the changes made to the document “Untitled”?", None),
])
def test_questions_of_their_windows(question, expected):
    assert kind_of_question(question) == expected


@pytest.mark.parametrize("question", ["Do you want to save changes to Untitled?", "Save file “new 1” ?", "คุณต้องการบันทึกการเปลี่ยนแปลงใน ไม่มีชื่อ หรือไม่"])
def test_no_throws_the_work_away_when_windows_asks_whether_to_save_it(question):
    """Elsewhere that button says "Don't Save"."""
    for no in ("No", "ไม่", "ไม่ใช่", "ไม่ใช่(N)"):
        assert kind(Guard(win).before_click(parse_line(f'click 5 5 "{no}"'), Spot(text=no, near=question))) == "discard", no
    for other in ("Yes", "Save", "ใช่(Y)", "Cancel", "ยกเลิก"):
        assert Guard(win).before_click(parse_line(f'click 5 5 "{other}"'), Spot(text=other, near=question)) is None, other


def test_no_is_harmless_below_any_other_question():
    for question in ("Do you want to save your password for this site?", "ต้องการบันทึกรหัสผ่านหรือไม่", "Delete 3 files?", "ลบ 3 รายการหรือไม่", ""):
        assert Guard(win).before_click(parse_line('click 5 5 "No"'), Spot(text="No", near=question)) is None


def test_the_letter_behind_a_button_of_a_thai_windows_changes_nothing():
    for label, expected in (("ลบ(D)", "delete"), ("ไม่บันทึก(N)", "discard"), ("ส่ง(S)", "send"), ("บันทึก(S)", None), ("ถัดไป(N) >", None), ("ดำเนินการต่อ(C)", None)):
        assert kind_of_label(label) == expected, label
    ask = Guard(win).before_click(parse_line('click 5 5 "ดำเนินการต่อ(C)"'), Spot(text="ดำเนินการต่อ(C)", near="ต้องการลบ 3 รายการถาวรหรือไม่"))
    assert kind(ask) == "delete"


def test_programs_are_known_by_the_names_they_have_there():
    for name in ("Terminal", "iTerm2", "Warp", "Windows Terminal", "WindowsTerminal", "Windows PowerShell", "Command Prompt", "cmd", "Git Bash", "Alacritty", "Hyper"):
        assert TERMINALS.search(name), name
    for name in ("Finder", "Safari", "Notes", "File Explorer", "Microsoft Edge", "Command & Conquer"):
        assert not TERMINALS.search(name), name
    for name in ("Pages", "TextEdit", "Numbers", "Microsoft Word", "Excel", "Notepad", "Notepad++", "WordPad"):
        assert DOCUMENTS.search(name), name
    for name in ("Finder", "File Explorer", "Windows Explorer"):
        assert TAKES_BACK.search(name) and not DOCUMENTS.search(name), name
    assert MAILS.search("Mail") and MAILS.search("เมล") and MAILS.search("Microsoft Outlook") and not MAILS.search("Safari Example")
