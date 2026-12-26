r"""Which commands in cmd and PowerShell surely do nothing but show something. The counterpart of core/commands.py, whose rules are those of a
Unix shell and must not judge a line for these: there "dir C:\;Remove-Item x" is one harmless word, because a backslash protects what
follows it. In PowerShell it is two commands, and "ls (rm x)" removes x.

So here a line has to be made of plain letters: whatever could begin another command, or mean something else in one of the two shells,
counts as a reason to ask.
"""
from __future__ import annotations

import re

PLAIN = r"[\w .:\\/*?~,+-]*"
LINE = re.compile(rf"(?:{PLAIN}|\"{PLAIN}\")*")
# name -> what its arguments may look like; for most of them anything plain
SHOWS: dict[str, str] = {
    **dict.fromkeys(("dir", "cd", "chdir", "ls", "gci", "get-childitem", "pwd", "gl", "get-location", "cls", "clear", "ver", "whoami", "tasklist", "systeminfo", "ping",
                     "tracert", "nslookup", "findstr", "tree", "get-process", "gps", "get-service", "gsv", "get-command", "gcm", "get-help", "echo"), ".*"),
    **dict.fromkeys(("type", "cat", "gc", "get-content", "more"), r"[^/]*"),
    "ipconfig": r"(?:/all)?", "hostname": "", "get-date": "", "date": r"/t", "time": r"/t", "netstat": r"[-/][\w ]*", "where": r"[\w.*?]+", "where.exe": r"[\w.*?]+",
    "python": r"--version|-V", "node": r"--version|-v", "winget": r"list|search [\w. -]+|show [\w. -]+", "git": r"status|log|diff|branch", "wsl": r"-l(?: -v)?|--list(?: --verbose)?"}
PRIVATE = re.compile(r"\.ssh\b|\.aws\b|\.env\b|\bid_(?:rsa|ed25519|ecdsa)|credential|secret|passw|token|\.(?:pem|key|kdbx|p12|pfx)\b|\\sam\b|vault", re.I)


def harmless(command: str) -> bool:
    line = command.strip()
    if not LINE.fullmatch(line) or PRIVATE.search(line):
        return False
    name, _, rest = line.partition(" ")
    allowed = SHOWS.get(name.lower())
    return not line or allowed is not None and re.fullmatch(allowed, rest.strip()) is not None
