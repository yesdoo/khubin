"""Which commands in a terminal surely do nothing but show something.

Those run without a question; every other one waits for the person. So a command is only on these lists when none of its
options writes a file or starts another program, and an option that is not known counts as a reason to ask.

Here are the lists for bash with the programs of Linux; those for zsh with the programs of macOS, and for PowerShell and cmd, are in
commands_zsh.py and commands_windows.py. Which of them counts is host.SHELL.
"""
from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, replace
from functools import cache

# Whatever their options are, these only show something, or they concern nothing but the terminal itself.
SHOWS = set("ls ll la dir pwd cd cat head tail grep egrep fgrep wc cut diff cmp stat du df free uptime cal whoami id groups uname ps pgrep which whereis "
            "type echo printf clear lsblk lscpu lsusb lspci ping dig nslookup jq column basename dirname realpath md5sum sha256sum true exit top htop "
            "nproc tty w who last pstree tac nl rev seq readlink".split())

_WORD = r"[^-+].*"              # a file name or a pattern, not an option
VERSIONS = {name: r"-[vV]|--version" for name in ("python", "python3", "node", "java", "gcc", "make", "cargo", "go", "claude", "code", "google-chrome")}
FIND = (r"-(?:name|iname|path|ipath|wholename|regex|iregex|type|size|empty|[amc]time|[amc]min|newer\w*|maxdepth|mindepth|mount|xdev|not|a|o|and|or|print|"
        r"print0|printf|ls|prune|quit|user|group|perm|readable|writable|executable|follow|depth|[HLP])|[-+]\d\S*|[^-+].*")

# For these every single argument has to fit.
ARGUMENTS: dict[str, str] = {
    "sort": rf"-[bcdfghiMnrRsuVz]+|-k[\w.,]*|-t.?|--(?:reverse|numeric-sort|human-numeric-sort|unique|ignore-case|version-sort|key=\S+)|-|{_WORD}",
    "uniq": rf"-[cdDiuz]+|-[fsw]\d+|--(?:count|repeated|unique|ignore-case)|{_WORD}",
    "less": rf"-[NSRrXFiIMmnsK]+|-p[^!|]*|\+(?:F|G|\d+|/[^!|]*)|{_WORD}",
    "nano": rf"-[lmiwcv]+|\+\d+(?:,\d+)?|{_WORD}",             # it changes nothing until somebody saves
    "more": rf"-[dflpcsu\d]+|\+\d+|{_WORD}",
    "man": r"[^-].*",
    "file": rf"-[biLk]+|--(?:brief|mime|mime-type)|{_WORD}",
    "date": rf"\+.*|-[uR]|-I\w*|-d.*|--(?:utc|date=.*|iso-8601\S*|rfc-\w+=\S+)|{_WORD}",
    "hostname": r"-[IifsdA]|--(?:fqdn|short|ip-address|all-ip-addresses)",
    "hostnamectl": r"status",
    "timedatectl": r"status|show",
    "tree": rf"-[adfhilpsugDFNCQL]+|-[PI]|--(?:dirsfirst|du|noreport)|{_WORD}",
    "rg": rf"-[inlcwvFosSuHNUaLIAeBCgtTm\d]+|--(?:files|hidden|no-ignore|ignore-case|count|type=\S+|glob=\S+)|{_WORD}",
    "ss": rf"-[tulnpaeimosxw460HrO]+|{_WORD}",
    "history": r"\d+",
    "nvidia-smi": r"-[Lq]",
    "sensors": r"-[fAu]",
    "journalctl": rf"-[aefknrxbuptSUg]+\d*|--(?:user|no-pager|follow|(?:since|until|unit|lines|identifier)=.*)|{_WORD}",
    "find": FIND,
    **VERSIONS,
}

# And these are looked at as a whole: the arguments, joined with single spaces. The first ones are the same everywhere.
EVERYWHERE: dict[str, str] = {
    "git": r"(?:-C \S+ )?(?:(?:status|log|diff|show|blame|ls-files|rev-parse|describe|shortlog)(?: (?!--?(?:o|output|ext-diff|textconv|exec)\b)\S+)*"
           r"|branch(?: (?:-[arv]+|--(?:all|remotes|list|show-current|verbose|merged|no-merged)))*|remote(?: -v| show(?: [\w.-]+)?| get-url [\w.-]+)?|stash list|worktree list(?: --porcelain)?|tag(?: -l| --list)?)",
    "docker": r"(?:ps|images|logs|stats|inspect|version|info|top|port|diff|compose (?:-[pf] \S+ )*(?:ps|logs|ls|images|top|version))(?: \S+)*|(?:container|image|volume|network) ls(?: \S+)*",
    "sed": r"-n (?:\d+(?:,(?:\d+|\$))?|\$)p(?: [^-\s]\S*)+",             # only to show some lines of a file; its other words can write and run
    "npm": r"(?:ls|list|view|outdated)(?: \S+)*|-v|--version", "pip": r"(?:list|show|freeze)(?: \S+)*|--version", "pip3": r"(?:list|show|freeze)(?: \S+)*|--version",
    "tailscale": r"status|ip(?: \S+)*|version", "tmux": r"ls|list-sessions",
}
WHOLE: dict[str, str] = {
    **EVERYWHERE,
    "ip": r"(?:-\w+ )*(?:a|addr|address|r|route|l|link|n|neigh)(?: (?:show|list|ls))?(?: dev [\w.@-]+)?",
    "systemctl": r"(?:--user |--no-pager |-l )*(?:status|list-units|list-timers|list-unit-files|is-active|is-enabled|is-failed|show|cat)(?: \S+)*",
    "apt": r"(?:list|show|search|policy)(?: \S+)*", "apt-cache": r"\S+(?: \S+)*", "snap": r"(?:list|info|find|version)(?: \S+)*",
    "loginctl": r"(?:list-sessions|session-status|show-session \S+)?",
}
MOST_WORDS = {"uniq": 1}        # a second file name is where it writes

# What would redirect the output, start something inside the line, fetch a line from the history, or give a variable like PATH another value.
NOWHERE = re.compile(r"(?:\d?|&)>\s*/dev/null(?=[\s;|&]|$)|2>&1(?=[\s;|&]|$)")       # throws messages away or puts them with the rest
UNQUOTED = r"^(?:[^'\"\\]|\\.|'[^']*'|\"(?:[^\"\\]|\\.)*\")*"         # before anything that is not between quotes itself
# In $'\'' the first ' behind the $ does not end the quote. We took what follows for a word, and the shell ran it.
TRICKS = r"[`>\n]|\$\(|<\(|\\$|\bsudo\b|!(?=[^\s=])|\bprintf\s+-v|" + UNQUOTED + r"\$'"
# Reading these is no harm, but what is on the screen goes to the AI.
PRIVATE = re.compile(r"\.ssh\b|\.gnupg|\.aws\b|\.netrc|(?:api|private|access)[_-]?key|[$:%{]\w+_key\b|\benv(?: |:)\w*_key\b|\.\w+_history\b|consolehost_history|\bkeys\.json|chatgpt\.json|logins\.json|\bcookies\b|\.pgpass|\.env\b|\bid_(?:rsa|ed25519|ecdsa)|credential|secret|passw|token|/shadow\b|\.(?:pem|key|kdbx|p12|pfx)\b", re.I)


@dataclass(frozen=True)
class Rules:
    """What a shell and the programs of its system make of a line."""
    shows: frozenset[str]
    arguments: dict[str, str]
    whole: dict[str, str]
    most_words: dict[str, int]
    nowhere: re.Pattern
    tricks: re.Pattern
    private: re.Pattern
    quotes: str = "'\""
    escape: str = "\\"
    any_case: bool = False              # GET-DATE is Get-Date


BASH = Rules(frozenset(SHOWS), ARGUMENTS, WHOLE, MOST_WORDS, NOWHERE, re.compile(TRICKS), PRIVATE)


@cache
def rules(shell: str) -> tuple[Rules, ...]:
    """Whoever may read the line. When it is not known which of two shells that is, both have to find it harmless."""
    if shell == "zsh":
        from .commands_zsh import ZSH
        return (ZSH,)
    if shell == "windows":
        from .commands_windows import POWERSHELL
        return POWERSHELL, replace(POWERSHELL, quotes='"')              # for cmd ' is no quote: what stands behind a & in it runs
    return (BASH,)


def harmless(command: str, shell: str = "bash") -> bool:
    """True only for a command line that surely does nothing but show something, and nothing private."""
    return all(_harmless(command, r) for r in rules(shell))


def runs_in(shell: str, app: str, title: str, field: str, text: str) -> bool:
    """Would Enter behind this text run a command, although that is no terminal? "…" stands for what nobody has seen. The search of a Linux
    desktop and Spotlight only open something."""
    if shell != "windows":
        return False
    from . import commands_windows
    return commands_windows.runs_in(app, title, field, text)


# Files that do something of their own as soon as they are opened. A shell script is none on Linux, where the file manager shows its text.
PROGRAM_FILES = {
    "bash": r"appimage|run|desktop|deb|rpm|flatpakref|flatpakrepo|snap|jar",
    "zsh": r"app|command|tool|terminal|pkg|mpkg|scptd?|applescript|workflow|action|shortcut|mobileconfig|prefpane|inetloc|fileloc|jar",
    "windows": r"exe|com|bat|cmd|ps1|vb[se]?|jse?|ws[fh]|hta|ms[ip]|msix(?:bundle)?|appx(?:bundle)?|appinstaller|application|appref-ms|scr|pif|cpl|msc|reg|jar|pyw?|"
               r"lnk|url|search-ms|library-ms|settingcontent-ms|diagcab|chm|xll|iso|img|vhdx?",
}


def is_program(shell: str, name: str) -> bool:
    """Is this the name, or the path, of a file that runs when somebody opens it?"""
    s = name.strip(" .\"'“”")
    return bool(re.search(rf"[^\s/\\]\.(?:{PROGRAM_FILES[shell]})$", s, re.I)) and not re.fullmatch(r"(?:https?:/*|[^\s@]+@)?(?:[\w-]+\.)+com", s, re.I)


def _harmless(command: str, r: Rules) -> bool:
    s = r.nowhere.sub("", command).strip()
    if not s or re.fullmatch(r"/[\w .-]*", s):          # looking for a word in a pager; as a command it is nothing
        return True
    if r.tricks.search(s) or r.private.search(s):
        return False
    lex = shlex.shlex(s, posix=True, punctuation_chars=";|&")          # so that a bar inside quotes is a letter
    lex.whitespace_split, lex.commenters, lex.quotes, lex.escape = True, "", r.quotes, r.escape
    parts: list[list[str]] = [[]]
    try:
        for word in lex:
            if set(word) <= set(";|&"):
                parts.append([])
            else:
                parts[-1].append(word)
    except ValueError:
        return False                    # a quote that does not close: the command may go on in the next line
    return all(_harmless_part(words, r) for words in parts)


def _harmless_part(words: list[str], r: Rules) -> bool:
    if not words:
        return True
    name, args, flags = words[0], words[1:], re.S
    if r.any_case:
        name, flags = name.lower(), re.S | re.I
    if name in r.shows:
        return True
    if name in r.arguments:
        if len([a for a in args if not a.startswith("-")]) > r.most_words.get(name, 99):
            return False
        return all(re.fullmatch(r.arguments[name], a, flags) for a in args)
    return name in r.whole and bool(re.fullmatch(r.whole[name], " ".join(" ".join(args).split()), flags & ~re.S))
