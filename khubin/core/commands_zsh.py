"""What only shows something in zsh with the programs of macOS, which come from BSD. See commands.py.

A program of the same name is not the same one here: `date` has other options, `nano` is pico, and `sed -i` wants a word more. What only
Linux has is not on the list, for nobody knows what somebody else has given that name to.
"""
from __future__ import annotations

import re

from .commands import EVERYWHERE, FIND, NOWHERE, PRIVATE, TRICKS, UNQUOTED, VERSIONS, Rules

SHOWS = frozenset("ls ll la pwd cd cat head tail grep egrep fgrep zgrep wc cut diff cmp stat du df uptime cal whoami id groups uname ps pgrep which where "
                  "whence whereis type echo printf clear ping dig host nslookup jq column basename dirname realpath readlink true exit top tty w who last "
                  "nl rev seq md5 shasum cksum sum vm_stat sw_vers mdfind system_profiler ioreg".split())

_WORD = r"[^-+].*"              # a file name or a pattern, not an option

ARGUMENTS: dict[str, str] = {
    "sort": rf"-[bcCdfghiMnrRsuVz]+|-k[\w.,]*|-t.?|--(?:reverse|numeric-sort|human-numeric-sort|unique|ignore-case|version-sort|key=\S+)|-|{_WORD}",
    "uniq": rf"-[cdDiu]+|-[fs]\d+|{_WORD}",
    "less": rf"-[NSRrXFiIMmnsK]+|-p[^!|]*|\+(?:F|G|\d+|/[^!|]*)|{_WORD}",
    "more": rf"-[NSRrXFiIMmnsK]+|\+(?:G|\d+)|{_WORD}",
    "nano": rf"\+\d+|{_WORD}",                                 # it changes nothing until somebody saves
    "man": r"[^-].*",
    "file": rf"-[bIkL]+|--(?:brief|mime|mime-type)|{_WORD}",
    "date": r"\+.*|-[uR]|-I\w*|-v[-+]?\d+[ymwdHMS]",            # a bare number sets the clock
    "hostname": r"-[fsd]",
    "arch": r"[^\s\S]",                                         # nothing at all: with a word behind it, it starts that program
    "tree": rf"-[adfhilpsugDFNCQL]+|-[PI]|--(?:dirsfirst|du|noreport)|{_WORD}",
    "rg": rf"-[inlcwvFosSuHNUaLIAeBCgtTm\d]+|--(?:files|hidden|no-ignore|ignore-case|count|type=\S+|glob=\S+)|{_WORD}",
    "history": r"-?\d+",
    "find": FIND + r"|-[EHLPXdsx]+",
    "mdls": rf"-(?:name|raw|nullMarker)|{_WORD}",               # -plist writes a file
    "lsof": rf"-[inPpusatc][\w@:.,*^-]*|-[altnPU]+|{_WORD}|:\d+",
    "netstat": rf"-[aAbfgiIlLmnpRrsvW]+|{_WORD}",
    "ifconfig": r"-[alu]|\w+",
    "sysctl": r"-[aneNh]+|[\w.]+",                              # name=value sets one
    **VERSIONS,
}
# A second word is where it writes, or what it is to be from now on.
MOST_WORDS = {"uniq": 1, "ifconfig": 1}

WHOLE: dict[str, str] = {
    **EVERYWHERE,
    "brew": r"(?:list|ls|info|search|deps|uses|leaves|config|doctor)(?: \S+)*|-v|--version|--prefix(?: \S+)?|--cellar(?: \S+)?",
    "defaults": r"(?:read|read-type) \S+(?: \S+)*|domains",
    "diskutil": r"(?:list|info|activity)(?: \S+)*|(?:apfs|cs) list(?: \S+)*",
    "launchctl": r"(?:list|print|blame|print-disabled|version)(?: \S+)*",
    "log": r"(?:show|stream)(?: \S+)*",
    "networksetup": r"-(?:get|list|show)\w+(?: \S+)*",
    "scutil": r"--(?:dns|proxy|nwi)|--get (?:ComputerName|LocalHostName|HostName)",
    "pmset": r"-g(?: \w+)*",
    "softwareupdate": r"-l|--list|--history",
    "csrutil": r"status", "spctl": r"--status", "fdesetup": r"status",
    "xcode-select": r"-p|--print-path|-v|--version", "xcodebuild": r"-version|-showsdks",
}

# A pattern for files may carry a command in round brackets here, *(e:'rm x':), and so may ${(e)x}. Between quotes a bracket is only a letter.
_BRACKETS = r"\$\{|" + UNQUOTED + r"\("
ZSH = Rules(SHOWS, ARGUMENTS, WHOLE, MOST_WORDS, NOWHERE, re.compile(f"{TRICKS}|{_BRACKETS}"), re.compile(PRIVATE.pattern + r"|keychain|library/(?:messages|mail|safari|cookies|accounts)\b", re.I))
