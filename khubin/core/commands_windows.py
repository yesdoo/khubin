"""What only shows something in PowerShell and in cmd, and where else Windows runs commands. See commands.py.

Nobody tells us which of the two waits at the prompt, and in the same window there may be a bash too. So a name is only on this list when it
is harmless for all of them: `sc query x` asks for a service in cmd, and in Windows PowerShell it writes a file called query. A command that
one of them does not know does nothing there.
"""
from __future__ import annotations

import re

from .commands import EVERYWHERE, PRIVATE, VERSIONS, Rules, is_program

# Of PowerShell, with the short names that mean nothing else elsewhere.
_CMDLETS = """get-childitem get-content get-location set-location push-location pop-location get-item get-itemproperty get-itempropertyvalue get-process
    get-service get-date get-help get-command get-alias get-history get-host get-member get-volume get-disk get-partition get-physicaldisk get-psdrive
    get-netipaddress get-netipconfiguration get-netadapter get-nettcpconnection get-netroute get-dnsclientserveraddress get-hotfix get-computerinfo
    get-ciminstance get-winevent get-eventlog get-filehash get-acl get-culture get-uiculture get-timezone get-package get-appxpackage get-module
    get-installedmodule get-executionpolicy get-scheduledtask get-printer get-printjob get-localuser get-localgroup get-localgroupmember get-winuserlanguagelist
    get-startapps get-uptime get-error select-string select-object sort-object measure-object group-object where-object format-table format-list format-wide
    out-string out-host out-null out-default test-path test-connection test-netconnection resolve-path resolve-dnsname compare-object split-path join-path
    convertto-json convertfrom-json convertto-csv convertfrom-csv write-output write-host clear-host gci gc gl gps gsv gcm gal sls ft fl fw select measure
    group where $psversiontable""".split()
# Of cmd, and programs that Windows brings along.
_PROGRAMS = """dir cd chdir pushd popd cls clear type cat ls pwd echo ver vol exit whoami tasklist systeminfo netstat ping tracert pathping nslookup getmac
    driverquery findstr ps help man history diff wc head tail grep uptime which id uname""".split()
SHOWS = frozenset(_CMDLETS + _PROGRAMS)

_WORD = r"[^-+/].*"             # a file name or a pattern, not an option

ARGUMENTS: dict[str, str] = {
    "hostname": r"[^\s\S]",                                     # nothing at all
    "ipconfig": r"/(?:all|displaydns|allcompartments)",
    "arp": r"-a",
    "route": r"print|-[46]",
    "tree": rf"/[fa]|{_WORD}",
    "more": rf"/[ecps]|\+\d+|{_WORD}",
    "sort": rf"/r|/\+\d+|-(?:property|descending|unique|top|bottom|casesensitive)|{_WORD}",       # not /o, nor -o: there it writes
    "find": rf"/(?:[vcni]|off(?:line)?)|{_WORD}",               # not the find of Linux, which can delete
    "powercfg": r"/(?:l|list|q|query|a|availablesleepstates|getactivescheme)",
    "py": r"-0p?|--list|--list-paths|--version",
    "dotnet": r"--(?:version|info|list-sdks|list-runtimes)",
    **VERSIONS,
}

WHOLE: dict[str, str] = {
    **EVERYWHERE,
    "date": r"/t", "time": r"/t",                               # without it, cmd asks for a new one
    "reg": r"query \S+(?: \S+)*",
    "schtasks": r"/query(?: \S+)*",
    "winget": r"(?:list|search|show)(?: \S+)*|--version|--info",
    "wsl": r"(?:-l|--list)(?: (?:-v|--verbose|-q|--quiet|--running|-o|--online))*|--status|--version",
}

_NOWHERE = re.compile(r"(?:\d?|\*)>\s*(?:nul|\$null)(?=[\s;|&]|$)|2>&1(?=[\s;|&]|$)", re.I)
# Brackets and braces hold code, ^ and ` hide what follows, and a variable may hold anything: only a few well known ones are read. Behind
# two slashes stands another computer, and Windows signs in there with the person's name and password.
_TRICKS = re.compile(r"[`<>^(){}@\n]|\$(?!env:\w|home\b|pwd\b|psversiontable\b)|^(?!(?:[^%]|%\w+%)*\Z)|\bsudo\b|!(?=[^\s=])|\\['\"]|"
                     r"(?<![\w:\\/])(?:\\\\|//)(?=\w)", re.I)
# All of `env:` at once would show whatever keys other programs keep there.
POWERSHELL = Rules(SHOWS, ARGUMENTS, WHOLE, {}, _NOWHERE, _TRICKS,
                   re.compile(PRIVATE.pattern + r"|\benv:(?=[\s\\/]|$)|ntuser\.dat|login data|\\sam\b", re.I), escape="", any_case=True)

# Pages that pretend to be a captcha have people paste a command into one of these: the window "Run", the search of Start, and the address bar of
# the Explorer, which also sits in the windows where a file is chosen. A name alone only opens something there.
_START_AND_EXPLORER = re.compile(r"^$|explorer|search|^start|task ?m(?:anager|gr)", re.I)
_RUN_BOX = re.compile(r"^(?:run|เรียกใช้|create new task|สร้างงานใหม่)$", re.I)
_CHOOSES_A_FILE = re.compile(r"^(?:open|save as|file upload|browse.*|เปิด|บันทึกเป็น|อัปโหลดไฟล์|เรียกดู.*)$", re.I)
_EXPLORER = re.compile(r"explorer", re.I)
_ADDRESS_BAR = re.compile(r"^address|address bar|ที่อยู่", re.I)
# The Explorer hands what begins like "ms-msdt:" to whatever program wants such addresses, and signs in on the computer behind two slashes with the
# person's name and password: in the own network that is what they have asked for, elsewhere it is not.
_ELSEWHERE = re.compile(r"^\W*(?!(?:https?|file|shell|ms-settings|mailto|[a-z]):)[a-z][\w.+-]+:\S|^\W*(?:\\\\|//)(?!(?:10|127|192\.168|172\.(?:1[6-9]|2\d|3[01])|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7]))\.)"
                        r"[\w-]+\.(?![\w.-]*(?:local|lan|internal|home\.arpa|ts\.net)\b)", re.I)
_COMMAND_LINE = re.compile(r"^…|\s[-/]\w|[|<>]|&&|^\W*(?:\S+[\\/])?(?:cmd|powershell|pwsh|wsl|bash|mshta|rundll32|regsvr32|wscript|cscript|msiexec|certutil|bitsadmin|wmic|"
                           r"net1?|sc|reg|schtasks|taskkill|diskpart|logoff|shutdown|tsdiscon)(?:\.exe)?\W+\S", re.I)


def runs_in(app: str, title: str, field: str, text: str) -> bool:
    here = _START_AND_EXPLORER.search(app) or _CHOOSES_A_FILE.search(title) and _ADDRESS_BAR.search(field)
    names = _EXPLORER.search(app) and field and not _ADDRESS_BAR.search(field) and not re.search(r"[\\/]", text)       # a file is renamed there, or looked for: "ext:pdf"
    return bool(here and (_RUN_BOX.search(title) or _COMMAND_LINE.search(text) or not names and (is_program("windows", text) or app and _ELSEWHERE.search(text))))
