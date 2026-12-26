r"""Which commands in cmd and PowerShell surely do nothing but show something. The counterpart of core/commands.py, whose rules are those of a
Unix shell and must not judge a line for these: there "dir C:\;Remove-Item x" is one harmless word, because a backslash protects what
follows it. In PowerShell it is two commands, and "ls (rm x)" removes x.

So here a line has to be made of plain letters: whatever could begin another command, or mean something else in one of the two shells,
counts as a reason to ask.
"""
from __future__ import annotations

import re

PLAIN = r"[\w .:\\/*?~,+-]"
# One letter at a time: with a "*" inside of the brackets as well, a line that does not fit would be tried in every possible division, for hours.
LINE = re.compile(rf"(?:{PLAIN}|\"{PLAIN}*\")*")
# Another computer: to look at its files Windows signs in there, with a proof of the person's password that can be worked on at leisure.
ELSEWHERE = re.compile(r"(?:^|[\s\",:])[\\/]{2}|(?:^|\s)-c(?:omputername|n)\b", re.I)
# name -> what its arguments may look like; for most of them anything plain
SHOWS: dict[str, str] = {
    **dict.fromkeys(("dir", "cd", "chdir", "ls", "gci", "get-childitem", "pwd", "gl", "get-location", "cls", "clear", "ver", "whoami", "ping",
                     "tracert", "nslookup", "findstr", "tree", "get-process", "gps", "get-service", "gsv", "get-command", "gcm", "get-help", "echo"), ".*"),
    **dict.fromkeys(("type", "cat", "gc", "get-content", "more"), r"[^/]*"),
    **dict.fromkeys(("tasklist", "systeminfo"), r"(?i:(?!.*/s\b).*)"),               # /s: of another computer
    "ipconfig": r"(?:/all)?", "hostname": "", "get-date": "", "date": r"/t", "time": r"/t", "netstat": r"[-/][\w ]*", "where": r"[\w.*?]+", "where.exe": r"[\w.*?]+",
    "python": r"--version|-V", "node": r"--version|-v", "winget": r"list|search [\w. -]+|show [\w. -]+", "git": r"status|log|diff|branch", "wsl": r"-l(?: -v)?|--list(?: --verbose)?"}
# "env:" holds what programs are told at their start, often keys; the history of PowerShell holds all that was ever typed.
PRIVATE = re.compile(r"\.ssh\b|\.aws\b|\.env\b|\benv:|\bid_(?:rsa|ed25519|ecdsa)|credential|secret|passw|token|\.(?:pem|key|kdbx|p12|pfx)\b|\\sam\b|vault|_history\b|login data", re.I)


# These carry out what stands behind them.
CARRY_OUT = "cmd|powershell(?:_ise)?|pwsh|wt|conhost|wscript|cscript|mshta|rundll32|regsvr32|reg|regedit|msiexec|bash|wsl|python\\w*|pyw?|node|perl|ruby|java|javaw|curl|certutil|bitsadmin|" \
            "schtasks|sc|net|net1|taskkill|shutdown|format|diskpart|bcdedit|vssadmin|wmic|wbemtest|forfiles|start|explorer|winget|sudo|runas|cipher|takeown|icacls|robocopy|xcopy|ssh|scp|sftp|ftp|tar"
STARTS = re.compile(rf'^\s*"?(?:[^"]*[\\/])?(?:{CARRY_OUT})(?:\.(?:exe|com))?"?\s+\S|\.(?:exe|bat|cmd|ps1|vbs|vbe|jse?|wsf|wsh|hta|msi|msix|appx|scr|pif|cpl|msc|reg|lnk|jar|py|pyw)\b(?!/)', re.I)


def starts_something(line: str) -> bool:
    """Would this run as a command where one would not expect it? The search of Start and the line with the address in the Explorer look for what is written there,
    but they also carry out "powershell -c ..." and start files. The box of Win+R does nothing else: there every line is a command."""
    first = line.strip().partition(" ")[0]
    return not re.match(r"https?://", first, re.I) and STARTS.search(line) is not None


def harmless(command: str) -> bool:
    line = command.strip()
    if not LINE.fullmatch(line) or PRIVATE.search(line) or ELSEWHERE.search(line):
        return False
    name, _, rest = line.partition(" ")
    allowed = SHOWS.get(name.lower())
    return not line or allowed is not None and re.fullmatch(allowed, rest.strip()) is not None
