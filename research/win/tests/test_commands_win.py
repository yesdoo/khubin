import pytest

import fake_windows             # noqa: F401  puts the folder on the path
from commands_win import harmless


@pytest.mark.parametrize("line", ["dir", r"dir C:\Users\me", 'cd "C:\\Program Files"', "ipconfig /all", r"type notes.txt", "Get-ChildItem -Recurse *.py", "whoami", "", "dir รายงาน", "date /t", "ping 8.8.8.8"])
def test_these_only_show_something(line):
    assert harmless(line)


@pytest.mark.parametrize("line", [r"dir C:\;Remove-Item -Recurse C:\x", "ls (rm x)", "ls @(rm x)", "dir & del x", "dir | iex", "echo $(rm x)", "echo `rm", "type a > b", "echo %PATH%", "dir {rm x}",
                                  "ipconfig /release", "date", "time", "sort a /o b", "del x", "echo hi\ndel x", 'echo "a" ; ri x', r"type C:\Users\me\.ssh\id_rsa", "git push", "cat !x", "dir #x",
                                  "echo ^& del", "more /c x", "cd $x", "Get-Content (ri x)", "pwsh -c x", "dir\u2028del x", "dir\r del x"])
def test_these_wait_for_the_person(line):
    assert not harmless(line)
