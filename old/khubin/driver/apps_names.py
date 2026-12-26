"""What people call programs, in Thai and English, and which installed program they mean.

Starting something unrelated is worse than starting nothing, because then the AI takes over and looks at the screen. So
the whole of what was said has to fit a program: "google" is not Google Chrome, "report" is not the Report Viewer, and
"video" is the thing one wants to see, not the player. Only a slip of the finger or of the ear is forgiven.
"""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher
from typing import TYPE_CHECKING, NamedTuple

if TYPE_CHECKING:
    from .system import Program


class Kind(NamedTuple):
    """A sort of program that people ask for without naming one."""
    names: str                      # what it is called
    program_names: str = ""         # the same, but only after "program" or "app": "the mail" is not a program
    categories: str = ""            # all of these (words of the freedesktop menu specification) make a program one of them
    ids: str = ""                   # or it is one of these
    opens: str = ""                 # the person's own choice for this sort of file or address comes first, see System.default_for


KINDS = (
    Kind("browser, web browser, internet browser, default browser, เบราว์เซอร์, เบราเซอร์, บราวเซอร์, บราวส์เซอร์, เว็บเบราว์เซอร์, "
         "เว็บบราวเซอร์, โปรแกรมท่องเว็บ, โปรแกรมเปิดเว็บ, โปรแกรมเล่นเน็ต", "internet, web, อินเทอร์เน็ต, อินเตอร์เน็ต, เว็บ",
         "WebBrowser", opens="https"),
    Kind("files, file manager, file browser, file explorer, windows explorer, explorer, finder, my computer, nautilus, ไฟล์, "
         "ตัวจัดการไฟล์, จัดการไฟล์, ไฟล์เมเนเจอร์, ไฟล์แมเนเจอร์, ไฟล์เอ็กซ์พลอเรอร์, มายคอมพิวเตอร์, ตัวจัดการแฟ้ม", "file, แฟ้ม",
         "FileManager", opens="inode/directory"),
    Kind("terminal, command line, command prompt, cmd, console, shell, gnome terminal, เทอร์มินัล, เทอร์มินอล, เทอมินัล, เทอมินอล, "
         "คอมมานด์ไลน์, คอมมานด์พรอมต์, บรรทัดคำสั่ง, หน้าต่างคำสั่ง", "", "TerminalEmulator"),
    Kind("text editor, notepad, note pad, gedit, plain text editor, โน้ตแพด, เท็กซ์เอดิเตอร์, เท็กซ์เอดิเตอ, เท็กเอดิเตอร์, "
         "ตัวแก้ไขข้อความ", "text, editor, แก้ไขข้อความ, พิมพ์ข้อความ, จดโน้ต, จดบันทึก", "TextEditor", opens="text/plain"),
    Kind("calculator, เครื่องคิดเลข, เครื่องคำนวณ, เครื่องคำนวน, คิดเลข, แคลคูเลเตอร์, แคลคิวเลเตอร์", "", "Calculator"),
    Kind("excel, exel, microsoft excel, ms excel, spreadsheet, spreadsheets, calc, เอ็กเซล, เอ็กเซลล์, เอ็กซ์เซล, เอ็กเซ็ล, สเปรดชีต, "
         "สเปรดชีท, สเปรดชีส, สเปรตชีต, ไมโครซอฟต์เอ็กเซล, ตารางคำนวณ, ตารางคำนวน, แคลค์", "ตาราง", "Spreadsheet",
         opens="application/vnd.oasis.opendocument.spreadsheet"),
    Kind("word, microsoft word, ms word, word processor, writer, เวิร์ด, เวิด, ไมโครซอฟต์เวิร์ด, ไรเตอร์, ประมวลผลคำ",
         "พิมพ์งาน, พิมพ์เอกสาร", "WordProcessor", opens="application/vnd.oasis.opendocument.text"),
    Kind("powerpoint, power point, microsoft powerpoint, ms powerpoint, ppt, impress, พาวเวอร์พอยต์, พาวเวอร์พอยท์, พาวเวอร์พอย, เพาเวอร์พอยต์, "
         "เพาเวอร์พอยท์, อิมเพรส", "presentation, slides, นำเสนอ, นำเสนองาน, สไลด์, ทำสไลด์, พรีเซนต์", "Presentation",
         opens="application/vnd.oasis.opendocument.presentation"),
    Kind("settings, setting, system settings, system setting, system preferences, control panel, control center, control centre, "
         "computer settings, ubuntu settings, ตั้งค่า, การตั้งค่า, ตั้งค่าเครื่อง, การตั้งค่าเครื่อง, ตั้งค่าระบบ, การตั้งค่าระบบ, ตั้งค่าคอม, "
         "ตั้งค่าคอมพิวเตอร์, แผงควบคุม, เซตติ้ง, เซตติ้งส์, คอนโทรลพาเนล, คอนโทรลพาแนล",
         ids="org.gnome.Settings, gnome-control-center, org.gnome.ControlCenter, "
         "com.apple.systempreferences, "
         "windows.immersivecontrolpanel_cw5n1h2txyewy!microsoft.windows.immersivecontrolpanel"),
    Kind("system monitor, task manager, activity monitor, resource monitor, ทาสก์แมเนเจอร์, ทาสก์เมเนเจอร์, ตัวจัดการงาน",
         ids="org.gnome.SystemMonitor, gnome-system-monitor, org.gnome.Usage, "
         "com.apple.ActivityMonitor, "
         "{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\Taskmgr.exe"),
    Kind("calendar, ปฏิทิน, คาเลนดาร์", "", "Calendar", opens="text/calendar"),
    Kind("clock, clocks, alarm clock, นาฬิกา, นาฬิกาปลุก", "alarm, timer, จับเวลา, ตั้งปลุก", "Clock"),
    Kind("camera, webcam, กล้อง, กล้องถ่ายรูป, เว็บแคม", "ถ่ายรูป", ids="org.gnome.Snapshot, org.gnome.Cheese, "
         "com.apple.PhotoBooth, "
         "Microsoft.WindowsCamera_8wekyb3d8bbwe!App"),
    Kind("mail client, email client, mail reader", "mail, email, e-mail, เมล, อีเมล, อ่านเมล, อ่านอีเมล", "Email",
         opens="mailto"),
    Kind("music player, audio player, เครื่องเล่นเพลง", "music, เพลง, ฟังเพลง, เล่นเพลง", "Audio, Player"),
    Kind("video player, movie player, media player, เครื่องเล่นวิดีโอ", "video, videos, movie, movies, วิดีโอ, ดูวิดีโอ, เล่นวิดีโอ, ดูหนัง",
         "Video, Player", opens="video/mp4"),
    Kind("image viewer, picture viewer, photo viewer", "image, picture, photo, รูป, รูปภาพ, ดูรูป, ดูภาพ, ดูรูปภาพ",
         ids="org.gnome.eog, org.gnome.Loupe, "
         "com.apple.Preview, "
         "Microsoft.Windows.Photos_8wekyb3d8bbwe!App", opens="image/png"),
    Kind("photo editor, image editor, picture editor", "แต่งรูป, แต่งภาพ, ตกแต่งรูป, ตกแต่งภาพ, แก้ไขรูป, แก้ไขภาพ",
         ids="gimp, gimp_gimp, org.gimp.GIMP, org.kde.krita, krita_krita, com.github.PintaProject.Pinta, pinta_pinta, org.gnome.Shotwell, "
         "com.apple.Photos, com.apple.pixelmator, com.pixelmatorteam.pixelmator.x, "
         "Microsoft.Paint_8wekyb3d8bbwe!App, {1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\mspaint.exe"),
    Kind("pdf viewer, pdf reader, document viewer, acrobat reader, adobe reader", "pdf, อ่าน pdf, ดู pdf, เปิด pdf",
         ids="org.gnome.Evince, org.gnome.Papers, "
         "com.apple.Preview", opens="application/pdf"),
    Kind("app store, software store, software center, software centre, ubuntu software, app center, app centre, แอปสโตร์, แอพสโตร์, "
         "ศูนย์แอป, ศูนย์ซอฟต์แวร์", "store, สโตร์", ids="snap-store_snap-store, snap-store_ubuntu-software, org.gnome.Software, "
         "com.apple.AppStore, "
         "Microsoft.WindowsStore_8wekyb3d8bbwe!App"),
    Kind("libreoffice, libre office, openoffice, microsoft office, ms office, ลิเบรออฟฟิศ, ไมโครซอฟต์ออฟฟิศ", "office, ออฟฟิศ",
         ids="libreoffice-startcenter, libreoffice_libreoffice, org.libreoffice.LibreOffice, "
         "org.libreoffice.script"),
    Kind("document scanner", "scanner, scan, สแกนเนอร์, สแกน, สแกนเอกสาร", "Scanning"),
    Kind("disk utility, disk manager", "", ids="org.gnome.DiskUtility, "
         "com.apple.DiskUtility"),
)

# Other names of single programs: the menu's name -> what people say. They count only when the program is installed.
NICKNAMES = {
    "google chrome": "chrome, โครม, กูเกิลโครม, กูเกิ้ลโครม, กูเกิล โครม, คโรม, โครมกูเกิล",
    "chromium web browser": "chromium, โครเมียม", "chromium": "โครเมียม",
    "firefox": "mozilla, mozilla firefox, ไฟร์ฟอกซ์, ไฟฟอกซ์, ไฟเออร์ฟอกซ์, ไฟร์ฟอก",
    "firefox web browser": "firefox, mozilla firefox, ไฟร์ฟอกซ์, ไฟฟอกซ์, ไฟเออร์ฟอกซ์",
    "command prompt": "cmd", "windows powershell": "powershell, พาวเวอร์เชลล์", "paint": "ms paint, microsoft paint, เพนต์, เพนท์",
    "microsoft edge": "edge, ms edge, เอดจ์, ไมโครซอฟต์เอดจ์", "brave web browser": "brave, เบรฟ", "brave": "เบรฟ",
    "thunderbird mail": "thunderbird, mozilla thunderbird, ธันเดอร์เบิร์ด, ทันเดอร์เบิร์ด", "thunderbird": "ธันเดอร์เบิร์ด, ทันเดอร์เบิร์ด",
    "visual studio code": "code, vscode, vs code, วีเอสโค้ด, วิชวลสตูดิโอโค้ด", "sublime text": "sublime",
    "gnu image manipulation program": "gimp, กิมป์", "vlc media player": "vlc, วีแอลซี", "obs studio": "obs, โอบีเอส",
    "anydesk": "เอนี่เดสก์, เอนี่เดส, แอนี่เดสก์, แอนี่เดส, แอนนี่เดสก์, แอนนี่เดส", "rustdesk": "รัสต์เดสก์, รัสเดสก์, รัสเดส",
    "teamviewer": "ทีมวิวเวอร์", "chatgpt": "แชตจีพีที, แชทจีพีที", "claude": "claude desktop, คล็อด, โคลด",
    "spotify": "สปอติฟาย", "discord": "ดิสคอร์ด", "slack": "สแล็ก, สแล็ค", "telegram": "เทเลแกรม", "telegram desktop": "เทเลแกรม",
    "zoom": "ซูม", "zoom workplace": "zoom, ซูม", "skype": "สไกป์", "steam": "สตีม", "line": "ไลน์", "microsoft teams": "teams, ทีมส์",
    "whatsapp": "วอตส์แอปป์, วอทส์แอพ", "blender": "เบลนเดอร์", "rhythmbox": "ริทึมบ็อกซ์", "libreoffice draw": "libre draw",
    "safari": "ซาฟารี", "finder": "ไฟน์เดอร์, ไฟเดอร์", "textedit": "text edit, เท็กซ์เอดิต", "facetime": "เฟซไทม์", "podcasts": "พอดแคสต์", "iterm": "iterm2, ไอเทอม",
}

# Words around the name. What is left when they are gone still has to be the whole name.
FILLERS = ("the", "a", "an", "my", "of", "window", "please", "หน้าต่าง", "ของ", "ขึ้นมา", "ให้", "หน่อย", "ที", "ด้วย", "นะ", "ครับ", "ค่ะ", "คะ")
SAYS_PROGRAM = ("app", "application", "program", "software", "โปรแกรม", "แอปพลิเคชัน", "แอปพลิเคชั่น", "แอพพลิเคชัน", "แอพพลิเคชั่น", "แอป", "แอพ")
SAYS_NEW = ("new", "another", "one more", "in a new window", "new window", "ใหม่", "หน้าต่างใหม่", "อีกหน้าต่าง", "อันใหม่", "อีกอัน")
SAYS_BROWSER = ("browser", "web browser", "เบราว์เซอร์", "บราวเซอร์", "เว็บเบราว์เซอร์")
# Makers in front of a name and words behind it that people leave out: Google Chrome, Telegram Desktop.
MAKERS = r"(?:google|microsoft|mozilla|gnome|gnu|kde|jetbrains|adobe|apache)"
TAILS = r"(?:web browser|browser|desktop|media player|engine|community edition|community|professional|ultimate)"
# Names of programs that are just as well something on the screen or a folder: they need the word "app" next to them.
DOUBTFUL = {"videos", "video", "help", "logs", "music", "photos", "pictures", "documents", "notes", "contacts", "maps", "news", "mail",
            "messages", "tasks", "web", "text", "file", "report", "reports", "document", "home", "desktop", "downloads", "search", "store"}

# On Windows this is one program, and the Terminal beside it is another; elsewhere it means whatever terminal there is.
ONLY_ITSELF = {"commandprompt", "cmd"}
# Everyday words that would pass for a name: a new file, a box and a drum (both are กล้อง, camera, without the tone marks).
NO_NAMES = {"ไฟล์ใหม่", "กล่อง", "กลอง"}


def plain(text: str) -> str:
    """Small letters, single spaces, and without the Thai marks that are left out or mixed up most often (โน๊ตแพด, โน้ตแพ็ด)."""
    s = unicodedata.normalize("NFKC", text).lower()
    s = re.sub("[็่้๊๋์ํ]", "", s)
    s = "".join(c if c.isalnum() or "ก" <= c <= "๙" or c in "+#" else " " for c in s)
    s = re.sub(r"(?<=[ก-๙])(?=[a-z0-9])|(?<=[a-z0-9])(?=[ก-๙])", " ", s)
    return " ".join(s.split())


def solid(text: str) -> str:
    """Without spaces: "power point" is "powerpoint", and Thai has none to begin with."""
    return plain(text).replace(" ", "")


def _split(names: str) -> list[str]:
    return [n for part in names.split(",") if (n := solid(part))]


class Asked(NamedTuple):
    """One way to read what was said."""
    text: str
    program: bool = False       # they said "program" or "app"
    new: bool = False           # one more window, please
    browser: bool = False       # they said it is a browser


def readings(query: str) -> list[Asked]:
    """What was said, and the same with less and less around it."""
    found = [Asked(plain(query))]
    for a in found:
        for fillers, change in ((FILLERS, {}), (SAYS_PROGRAM, {"program": True}), (SAYS_NEW, {"new": True}), (SAYS_BROWSER, {"browser": True})):
            for f in map(plain, fillers):
                for rest in (a.text.removeprefix(f), a.text.removesuffix(f)):
                    # an English word only as a whole; Thai is written without spaces
                    edge = rest != a.text and (f[0] > "z" or not rest or rest[0] == " " or rest[-1] == " ")
                    if edge and rest.strip() and (b := a._replace(text=rest.strip(), **change)) not in found and len(found) < 60:
                        found.append(b)
    return found


# ------------------------------------------------------------------ all names of all programs


class Guess(NamedTuple):
    score: float
    program: Program
    new: bool = False


class Book:
    """The names of everything that is installed, ready for asking."""

    def __init__(self, programs: dict[str, Program]):
        self.programs = [p for p in programs.values() if not p.hidden]
        self._ids = {p.id.lower(): p for p in reversed(programs.values())}
        self._technical: dict[str, list[Program]] = {}
        self._names: dict[str, list[Program]] = {}
        self._kinds: dict[str, list[Program]] = {}              # how a sort of program is called -> who is one
        self._program_names: dict[str, list[Program]] = {}
        self.opens: dict[str, str] = {}                         # name of a sort -> sort of file it is chosen by
        for p in self.programs:
            for name in p.names:
                self._name(name, p)
            for t in {p.id, *p.technical} - {""}:
                self._technical.setdefault(t.lower(), []).append(p)
        for kind in KINDS:
            its = [p for p in self.programs if _is(p, kind)]
            for index, names in ((self._kinds, kind.names), (self._program_names, kind.program_names)):
                for n in _split(names) if its else ():
                    index[n] = its
                    if kind.opens:
                        self.opens[n] = kind.opens

    def _name(self, name: str, p: Program) -> None:
        short = re.sub(rf"\s+v?\d[\d.]*\b", "", name)           # LibreOffice 26.8 Calc
        words = plain(short)
        bare = re.sub(rf"^{MAKERS} | {TAILS}$", "", words)
        # A name that leaves only a word such as "web" or "text" behind is not shortened.
        shorter = bare if bare not in DOUBTFUL and len(bare) > 3 else ""
        for n in dict.fromkeys(solid(x) for x in (name, short, shorter, *NICKNAMES.get(words, "").split(","))):
            if n and p not in self._names.setdefault(n, []):
                self._names[n].append(p)

    # ---- asking

    def sure(self, query: str) -> tuple[list[Program], bool, str]:
        """(the programs that fit, the best first; whether one more window is wanted; what type of file decides between them).
        No programs when nothing fits well."""
        raw = " ".join(query.split()).lower()
        technical = re.fullmatch(r"\w+(?:[-_.]\w+)+", raw)         # nobody says "gnome-calculator" and means something else
        p = self._ids.get(raw.removesuffix(".desktop"))
        if p and (technical or not p.hidden and not p.terminal and raw not in DOUBTFUL):    # but "info" may be a page
            return [p], False, ""
        if technical and (its := self._technical.get(raw)):
            return its, False, ""
        if len(raw) > 80 or raw in NO_NAMES:
            return [], False, ""
        asked = readings(query)
        for a in asked:
            n = solid(a.text)
            its = self._fitting(n, a)
            if its:
                return its, a.new, self.opens.get(n, "")
        # The AI reads in the list of windows how the driver calls a program: "Evince". Nobody else calls the Document Viewer so.
        its = [p for p in self._technical.get(raw, []) if not p.terminal and raw not in DOUBTFUL]
        if its:
            return its, False, ""
        for a in asked:
            its, n = self._slip(solid(a.text), a)
            if its:
                return its, a.new, self.opens.get(n, "")
        return [], False, ""

    def _fitting(self, n: str, a: Asked) -> list[Program]:
        named = self._names.get(n, []) if a.program or n not in DOUBTFUL else []
        kind = self._kinds.get(n) or (self._program_names.get(n, []) if a.program else [])
        # "Terminal" is the name of one program and a sort of program: the one that is called so comes first.
        its = [*named, *(p for p in kind if p not in named)] if all(p in kind for p in named) and not (named and n in ONLY_ITSELF) else named
        return [p for p in its if not a.browser or "WebBrowser" in p.categories]

    def _slip(self, n: str, a: Asked) -> tuple[list[Program], str]:
        """The name that differs by one slip, or by two in a long one. Nothing when two programs are equally near."""
        if len(n) < 5:
            return [], ""
        near = [(d, name) for index in (self._names, self._kinds) for name in index
                if name[0] == n[0] and len(name) > 5 and name not in DOUBTFUL
                and not name.startswith(n) and not n.startswith(name)           # "video" and "videos" are two words
                and (d := slips(n, name, 2 if min(len(n), len(name)) >= 9 else 1)) is not None]
        if not near:
            return [], ""
        best = min(d for d, _ in near)
        names = [name for d, name in near if d == best]
        found = [self._fitting(name, a) for name in names]
        same = all({p.id for p in f} == {p.id for p in found[0]} for f in found)
        return (found[0], names[0]) if same else ([], "")

    def like(self, query: str, limit: int) -> list[Guess]:
        """Everything that could be meant, the likeliest first."""
        n, words = solid(query)[:60], set(plain(query)[:200].split())
        if not n:
            return [Guess(1.0, p) for p in sorted(self.programs, key=lambda p: p.name.lower())][:limit]
        first, new, _ = self.sure(query)
        out = {p.id: Guess(1.0 - i / 100, p, new) for i, p in enumerate(first)}
        for index, weight in ((self._names, 0.75), (self._kinds, 0.7), (self._program_names, 0.65)):
            for name, its in index.items():
                s = weight * _alike(n, name)
                for p in its if s >= 0.42 else ():
                    if p.id not in out or out[p.id].score < s:
                        out[p.id] = Guess(s, p)
        for p in self.programs:
            said = set(plain(" ".join((*p.names, *p.kinds, *p.keywords))).split())
            if p.id not in out and any(w in said for w in words if len(w) > 2):
                out[p.id] = Guess(0.4, p)
        return sorted(out.values(), key=lambda g: -g.score)[:limit]


def _is(p: Program, kind: Kind) -> bool:
    return p.id in kind.ids.replace(" ", "").split(",") or bool(kind.categories) and not p.terminal \
        and set(kind.categories.replace(" ", "").split(",")) <= p.categories


def _alike(a: str, b: str) -> float:
    if len(a) > 2 and len(b) > 2 and (a in b or b in a):
        return 0.6 + 0.4 * min(len(a), len(b)) / max(len(a), len(b))
    ratio = SequenceMatcher(None, a, b).ratio()
    return ratio if ratio >= 0.6 else 0.0


def slips(a: str, b: str, most: int) -> int | None:
    """How many letters were left out, added, exchanged or swapped between two words; None for more than `most`."""
    if abs(len(a) - len(b)) > most:
        return None
    before: list[int] = []
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        last, row, older = row, [i], before
        for j, y in enumerate(b, 1):
            cost = min(last[j] + 1, row[j - 1] + 1, last[j - 1] + (x != y))
            if i > 1 and j > 1 and x == b[j - 2] and a[i - 2] == y:
                cost = min(cost, older[j - 2] + 1)
            row.append(cost)
        before = last
        if min(row) > most:
            return None
    return row[-1] if row[-1] <= most else None
