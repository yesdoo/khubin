"""Which commands in a terminal surely do nothing but show something.

Those run without a question; every other one waits for the person. So a command is only on these lists when none of its
options writes a file or starts another program, and an option that is not known counts as a reason to ask.
"""
from __future__ import annotations

import re
import shlex

# Whatever their options are, these only show something, or they concern nothing but the terminal itself.
SHOWS = set("ls ll la dir pwd cd cat head tail grep egrep fgrep wc cut diff cmp stat du df free uptime cal whoami id groups uname ps pgrep which whereis "
            "type echo printf clear lsblk lscpu lsusb lspci ping dig nslookup jq column basename dirname realpath md5sum sha256sum true exit top htop "
            "nproc tty w who last pstree tac nl rev seq readlink".split())

_WORD = r"[^-+].*"              # a file name or a pattern, not an option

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
    "find": r"-(?:name|iname|path|ipath|wholename|regex|iregex|type|size|empty|[amc]time|[amc]min|newer\w*|maxdepth|mindepth|mount|xdev|not|a|o|and|or|print|"
            r"print0|printf|ls|prune|quit|user|group|perm|readable|writable|executable|follow|depth|[HLP])|[-+]\d\S*|[^-+].*",
    **{name: r"-[vV]|--version" for name in ("python", "python3", "node", "java", "gcc", "make", "cargo", "go", "claude", "code", "google-chrome")},
}

# And these are looked at as a whole: the arguments, joined with single spaces.
WHOLE: dict[str, str] = {
    "git": r"(?:-C \S+ )?(?:(?:status|log|diff|show|blame|ls-files|rev-parse|describe|shortlog)(?: (?!--?(?:o|output|ext-diff|textconv|exec)\b)\S+)*"
           r"|branch(?: (?:-[arv]+|--(?:all|remotes|list|show-current|verbose|merged|no-merged)))*|remote(?: -v| show(?: [\w.-]+)?| get-url [\w.-]+)?|stash list|worktree list(?: --porcelain)?|tag(?: -l| --list)?)",
    "docker": r"(?:ps|images|logs|stats|inspect|version|info|top|port|diff|compose (?:-[pf] \S+ )*(?:ps|logs|ls|images|top|version))(?: \S+)*|(?:container|image|volume|network) ls(?: \S+)*",
    "sed": r"-n (?:\d+(?:,(?:\d+|\$))?|\$)p(?: [^-\s]\S*)+",             # only to show some lines of a file; its other words can write and run
    "ip": r"(?:-\w+ )*(?:a|addr|address|r|route|l|link|n|neigh)(?: (?:show|list|ls))?(?: dev [\w.@-]+)?",
    "systemctl": r"(?:--user |--no-pager |-l )*(?:status|list-units|list-timers|list-unit-files|is-active|is-enabled|is-failed|show|cat)(?: \S+)*",
    "npm": r"(?:ls|list|view|outdated)(?: \S+)*|-v|--version", "pip": r"(?:list|show|freeze)(?: \S+)*|--version", "pip3": r"(?:list|show|freeze)(?: \S+)*|--version",
    "apt": r"(?:list|show|search|policy)(?: \S+)*", "apt-cache": r"\S+(?: \S+)*", "snap": r"(?:list|info|find|version)(?: \S+)*",
    "tailscale": r"status|ip(?: \S+)*|version", "loginctl": r"(?:list-sessions|session-status|show-session \S+)?", "tmux": r"ls|list-sessions",
}
MOST_WORDS = {"uniq": 1}        # a second file name is where it writes

# What would redirect the output, start something inside the line, or fetch a line from the history.
_NOWHERE = re.compile(r"(?:\d?|&)>\s*/dev/null(?=[\s;|&]|$)|2>&1(?=[\s;|&]|$)")       # throws messages away or puts them with the rest
_TRICKS = re.compile(r"[`>\n]|\$\(|<\(|\\$|\bsudo\b|!(?=[^\s=])")
# Reading these is no harm, but what is on the screen goes to the AI.
_PRIVATE = re.compile(r"\.ssh\b|\.gnupg|\.aws\b|\.netrc|\.pgpass|\.env\b|\bid_(?:rsa|ed25519|ecdsa)|credential|secret|passw|token|/shadow\b|\.(?:pem|key|kdbx|p12|pfx)\b", re.I)


def harmless(command: str) -> bool:
    """True only for a command line that surely does nothing but show something, and nothing private."""
    s = _NOWHERE.sub("", command).strip()
    if not s or re.fullmatch(r"/[\w .-]*", s):          # looking for a word in a pager; as a command it is nothing
        return True
    if _TRICKS.search(s) or _PRIVATE.search(s):
        return False
    lex = shlex.shlex(s, posix=True, punctuation_chars=";|&")          # so that a bar inside quotes is a letter
    lex.whitespace_split, lex.commenters = True, ""
    parts: list[list[str]] = [[]]
    try:
        for word in lex:
            if set(word) <= set(";|&"):
                parts.append([])
            else:
                parts[-1].append(word)
    except ValueError:
        return False                    # a quote that does not close: the command may go on in the next line
    return all(_harmless_part(words) for words in parts)


def _harmless_part(words: list[str]) -> bool:
    if not words:
        return True
    name, args = words[0], words[1:]
    if name in SHOWS:
        return True
    if name in ARGUMENTS:
        if len([a for a in args if not a.startswith("-")]) > MOST_WORDS.get(name, 99):
            return False
        return all(re.fullmatch(ARGUMENTS[name], a, re.S) for a in args)
    return name in WHOLE and bool(re.fullmatch(WHOLE[name], " ".join(" ".join(args).split())))
