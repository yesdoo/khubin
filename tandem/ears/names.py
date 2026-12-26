"""Names of programs, sites and services, and other English words, that people drop into a Thai sentence.

The recogniser writes most of them well by itself. Where it hesitates ("โคม" or "Chrome"?), a name from this list wins;
and whatever way it comes out ("you tube", "ยูทูป", "Youtube"), it is written the way its owner writes it.

After the bar stand Thai spellings that can only mean this name. Tone marks and silenced letters may differ, see
spelling.py. Names whose Thai form is or sounds like an ordinary word have none ("ไลน์" is in "ออนไลน์", "จีร่า" in "จีราฟ"):
the AI and the starting of programs understand the Thai form anyway.
"""
from __future__ import annotations

NAMES = """
Chrome | โครม
Google Chrome | กูเกิลโครม
Chromium
Firefox | ไฟร์ฟอกซ์, ไฟฟอกซ์
Safari | ซาฟารี
Microsoft Edge | ไมโครซอฟต์เอดจ์, ไมโครซอฟต์เอจ
Edge
Brave
Opera
Google | กูเกิล
Gmail | จีเมล
Google Maps | กูเกิลแมพ, กูเกิลแมป, กูเกิลแมปส์
Google Drive | กูเกิลไดรฟ์, กูเกิลไดร์ฟ
Google Docs | กูเกิลด็อกส์, กูเกิลดอค, กูเกิลดอก
Google Sheets | กูเกิลชีต, กูเกิลชีท
Google Slides | กูเกิลสไลด์
Google Calendar | กูเกิลคาเลนดาร์, กูเกิลแคเลนดาร์, กูเกิลแคเลนเดอร์
Google Meet | กูเกิลมีต, กูเกิลมีท
Google Translate | กูเกิลทรานสเลท, กูเกิลทรานสเลต, กูเกิลแทรนสเลต
Google Photos | กูเกิลโฟโต้
Google Keep | กูเกิลคีป
Google Forms | กูเกิลฟอร์ม
Google Classroom | กูเกิลคลาสรูม
Google Play | กูเกิลเพลย์
Google Earth | กูเกิลเอิร์ธ
YouTube | ยูทูบ, ยูทูป
YouTube Music | ยูทูบมิวสิก, ยูทูปมิวสิก, ยูทูบมิวสิค, ยูทูปมิวสิค
Wikipedia | วิกิพีเดีย
Bing
DuckDuckGo
Microsoft | ไมโครซอฟต์
Word
Microsoft Word | ไมโครซอฟต์เวิร์ด
Excel | เอ็กเซล, เอกเซล
Microsoft Excel | ไมโครซอฟต์เอ็กเซล
PowerPoint | พาวเวอร์พอยต์, เพาเวอร์พอยต์
Microsoft Office | ไมโครซอฟต์ออฟฟิศ
Outlook | เอาต์ลุก, เอาท์ลุค
OneNote | วันโน้ต
OneDrive | วันไดรฟ์, วันไดร์ฟ
Microsoft Teams | ไมโครซอฟต์ทีม
SharePoint
Copilot
Power BI | พาวเวอร์บีไอ
Notepad
LINE
LINE OA | ไลน์โอเอ
LINE MAN | ไลน์แมน
WhatsApp | วอตส์แอป, วอทส์แอพ, ว็อทแอพ
Telegram | เทเลแกรม
Messenger
Discord | ดิสคอร์ด
Slack
WeChat | วีแชต, วีแชท
Signal
Skype
Zoom
Webex
Facebook | เฟซบุ๊ก, เฟซบุ๊ค, เฟสบุ๊ก, เฟสบุ๊ค
Instagram | อินสตาแกรม
TikTok | ติ๊กต็อก
TikTok Shop | ติ๊กต็อกช็อป
Twitter | ทวิตเตอร์
Threads
LinkedIn | ลิงก์อิน, ลิงค์อิน
Pinterest | พินเทอเรสต์
Reddit
Snapchat | สแนปแชต, สแนปแชท
Pantip | พันทิป
Shopee | ช้อปปี้, ชอปปี้
Lazada | ลาซาด้า
Amazon | แอมะซอน, อเมซอน
eBay | อีเบย์
AliExpress | อาลีเอ็กซ์เพรส
Alibaba | อาลีบาบา
Taobao
Temu
Shein
Kaidee
Grab
foodpanda | ฟู้ดแพนด้า
Agoda | อโกด้า, อาโกด้า
Booking.com
Traveloka | ทราเวลโลก้า
Airbnb | แอร์บีเอ็นบี
Expedia
Klook
Wongnai
IKEA | อิเกีย
HomePro
K PLUS
KBank
SCB Easy
Krungthai NEXT
PromptPay
TrueMoney | ทรูมันนี่
PayPal | เพย์พาล
Binance
Bitkub
Spotify | สปอติฟาย, สปอทิฟาย
Netflix | เน็ตฟลิกซ์, แน็ตฟลิกซ์
Disney Plus | ดิสนีย์พลัส
Apple Music
JOOX
SoundCloud
Viu
iQIYI
WeTV
TrueID | ทรูไอดี
Prime Video
HBO
Twitch
Steam
Roblox
Minecraft | มายคราฟต์
VLC
OBS
ChatGPT | แชตจีพีที, แชทจีพีที
Claude
Claude Code
Gemini
Perplexity
Midjourney
Grok
DeepSeek
NotebookLM
Cursor
OpenAI
Hugging Face
Photoshop | โฟโต้ชอป, โฟโตชอป
Illustrator | อิลลัสเตรเตอร์
Lightroom
Premiere Pro
After Effects
InDesign
Acrobat
Adobe
Canva | แคนวา
Figma | ฟิกมา
CapCut
Blender
GIMP
Inkscape
Krita
AutoCAD
SketchUp
DaVinci Resolve
Freepik
Shutterstock
GitHub | กิตฮับ, กิทฮับ
GitLab
VS Code | วีเอสโค้ด
Visual Studio Code | วิชวลสตูดิโอโค้ด
Visual Studio | วิชวลสตูดิโอ
Docker
Postman
Python
JavaScript
TypeScript
PyCharm
Android Studio
Xcode
Stack Overflow
Colab
Cloudflare
AWS
Azure
Firebase
MySQL
PostgreSQL
DBeaver
Arduino
Raspberry Pi
Unity
Unreal Engine
Linux
Ubuntu | อูบุนตู
macOS
Android | แอนดรอยด์
Notion
Trello | เทรลโล
Jira
Asana
ClickUp
Confluence
Obsidian
Evernote
Todoist
Airtable
Miro
Dropbox | ดรอปบ็อกซ์
iCloud | ไอคลาวด์
WeTransfer
Salesforce
HubSpot
Odoo
SAP
FlowAccount
Shopify
WordPress | เวิร์ดเพรส
Wix
Zapier
Grammarly
LibreOffice | ลิเบอร์ออฟฟิศ, ลิเบรออฟฟิศ
LibreOffice Writer
LibreOffice Calc
LibreOffice Impress
Thunderbird | ธันเดอร์เบิร์ด
AnyDesk | เอนี่เดสก์, แอนี่เดสก์, แอนนี่เดสก์
TeamViewer | ทีมวิวเวอร์
RustDesk
VirtualBox
App Store | แอปสโตร์
Play Store | เพลย์สโตร์
FileZilla
Tailscale
Bitwarden
Bluetooth | บลูทูธ
Wi-Fi
USB
HDMI
PDF | พีดีเอฟ
iPhone | ไอโฟน
iPad | ไอแพด
MacBook | แมคบุ๊ก
AirPods
Samsung | ซัมซุง
NVIDIA | เอ็นวิเดีย
Starbucks | สตาร์บัคส์, สตาร์บักส์
"""

# These mean something else as well. Between English words they are written as the recogniser heard them.
EVERYDAY = {"Edge", "Brave", "Opera", "Word", "Excel", "Signal", "Zoom", "Slack", "Threads", "Grab", "Cursor", "Unity", "Notion",
            "Steam", "Messenger", "Postman", "LINE", "OneNote", "OneDrive", "WeChat", "ClickUp", "Docker", "Notepad"}

# What people do on a screen, said in English in a Thai sentence. They get less help than the names.
ACTIONS = ("copy", "paste", "scroll", "tab", "link", "login", "log out", "screenshot", "refresh", "enter", "undo", "folder", "email",
           "submit", "confirm", "cancel", "bookmark", "download", "upload", "password", "username", "dark mode", "comment", "reply", "reply all",
           "forward", "notification", "desktop", "window", "browser", "shutdown", "restart", "logout", "sign in", "full screen", "minimize")

# Programs on this computer whose names are ordinary words: helping them would hurt the words.
_ORDINARY = {"backups", "calculator", "calendar", "camera", "characters", "clocks", "connections", "console", "contacts", "disks", "extensions",
             "files", "fonts", "help", "image viewer", "logs", "mail", "maps", "messages", "music", "notes", "passwords", "photos", "pictures",
             "printers", "settings", "snapshot", "software", "terminal", "text editor", "tour", "tweaks", "videos", "weather", "web"}


def built_in() -> dict[str, list[str]]:
    """name -> its Thai spellings"""
    out: dict[str, list[str]] = {}
    for line in NAMES.strip().splitlines():
        name, _, thai = line.partition("|")
        out[name.strip()] = [t.strip() for t in thai.split(",") if t.strip()]
    return out


def installed() -> list[str]:
    """What the programs on this computer are called, as far as it is worth listening for."""
    from tandem.driver.apps_files import programs

    out = []
    for p in programs().values():
        words = [w for w in p.name.split() if not w[0].isdigit()]           # "LibreOffice 26.8 Calc"
        name = " ".join(words)
        if not p.hidden and name.isascii() and 3 <= len(name) and len(words) <= 3 and name.lower() not in _ORDINARY:
            out.append(name)
    return list(dict.fromkeys(out))
