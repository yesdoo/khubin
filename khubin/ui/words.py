"""The words of the bar and the settings window: those of core/texts.py, and here the ones that only the pages need."""
from __future__ import annotations

import re

from ..core.texts import TEXTS

MORE: dict[str, tuple[str, str]] = {
    # the bar
    "placeholder_more": ("บอกเพิ่มได้เลย", "Add something"),
    "your_turn": ("รอคำตอบจากคุณ", "Waiting for your answer"),
    "step_n": ("ขั้นที่ {0}", "Step {0}"),
    "send": ("ส่ง", "Send"),
    "stop": ("หยุด", "Stop"),
    "continue": ("ทำต่อ", "Continue"),
    "retry": ("ลองใหม่", "Try again"),
    "close": ("ปิด", "Close"),
    "mic_on": ("เปิดไมโครโฟน", "Turn the microphone on"),
    "mic_off": ("ปิดไมโครโฟน", "Turn the microphone off"),
    "menu": ("เมนู", "Menu"),
    "hide_bar": ("ซ่อนแถบ", "Hide the bar"),
    "show_bar": ("เปิดแถบ", "Open the bar"),
    "quit": ("ปิดคู่บิน", "Quit Khubin"),
    "yes_all": ("งานนี้ไม่ต้องถามเรื่องแบบนี้อีก", "Don't ask again about this kind of step in this request"),
    "more_lines": ("ยังมีอีก {0} บรรทัด", "{0} more lines"),
    "answer_here": ("พิมพ์คำตอบ", "Type your answer"),
    "usage_used": ("ใช้โควตา AI ไปแล้ว {0}%", "{0}% of your AI limit used"),
    "usage_resets": ("เริ่มนับใหม่ {0}", "Starts again {0}"),
    "remove_note": ("เอาออก", "Remove"),
    # settings: general
    "sec_general": ("ทั่วไป", "General"),
    "set_hotkey_sub": ("กดอีกครั้งเพื่อซ่อน", "Press it again to hide the bar"),
    "hotkey_change": ("คลิกเพื่อเปลี่ยนปุ่มลัด", "Click to change the shortcut"),
    "hotkey_press": ("กดปุ่มที่ต้องการ", "Press the new keys"),
    "hotkey_escape": ("กด Esc เพื่อใช้ปุ่มเดิม", "Esc keeps the old one"),
    "hotkey_alone": ("ต้องกดพร้อม {hold}", "Hold {hold} together with it"),
    "hotkey_common": ("โปรแกรมต่าง ๆ ใช้ปุ่มนี้อยู่แล้ว ลองเพิ่ม {free}", "Programs already use this one. Try adding {free}"),
    "hotkey_bad_key": ("ปุ่มนี้ใช้ทำปุ่มลัดไม่ได้", "This key cannot be used in a shortcut"),
    "hotkey_in_use": ("มีโปรแกรมอื่นใช้ปุ่มลัดนี้อยู่แล้ว เลือกปุ่มอื่น", "Another program uses this shortcut. Choose a different one"),
    "hotkey_busy": ("โปรแกรมอื่นใช้คีย์บอร์ดอยู่ รอสักครู่แล้วลองใหม่", "Another program is holding the keyboard. Try again in a moment"),
    "set_login": ("เปิดคู่บินเองเมื่อเข้าเครื่อง", "Start Khubin when I log in"),
    "set_login_sub": ("กดปุ่มลัดหรือสั่งจากมือถือได้ทันที ส่วนแถบจะซ่อนไว้ก่อน", "The shortcut and your phone work right away. The bar stays hidden"),
    "set_position_sub": ("ลากแถบไปวางเองก็ได้", "Or drag the bar there yourself"),
    "pos_left": ("ซ้าย", "Left"),
    "pos_center": ("กลาง", "Centre"),
    "pos_right": ("ขวา", "Right"),
    "set_theme": ("สีของแถบ", "Colours of the bar"),
    "set_theme_sub": ("เลือกชุดสี หรือใส่รหัสสีเอง", "Pick a set, or enter colour codes"),
    "theme_own": ("สีของคู่บิน", "Khubin"),
    "theme_paper": ("กระดาษ", "Paper"),
    "theme_sea": ("ทะเล", "Sea"),
    "theme_forest": ("ป่า", "Forest"),
    "theme_contrast": ("คมชัดสูง", "High contrast"),
    "theme_background": ("พื้นหลัง", "Background"),
    "theme_text": ("ตัวอักษร", "Text"),
    "theme_accent": ("สีเน้น", "Accent"),
    "theme_bad": ("ใส่รหัสสี 6 ตัว เช่น #1A2B3C", "Enter a colour code such as #1A2B3C"),
    "theme_unclear": ("สองสีนี้ใกล้กันเกินไป แถบจึงใช้สีตัวอักษรที่อ่านออกแทน",
                      "These two colours are too close, so the bar uses a text colour you can read"),
    # settings: how it works
    "sec_work": ("การทำงาน", "How it works"),
    "set_model_sub": ("มีผลตั้งแต่คำสั่งถัดไป", "Takes effect with your next request"),
    "instructions_example": ("เช่น เขียนแทนฉันให้ลงท้ายด้วยค่ะ ตอบเมลให้สั้น ใช้ Chrome เสมอ",
                             "For example: keep my mails short and polite. Always use Chrome"),
    "instructions_long": ("ยาวเกินไป {0} ตัวอักษร จึงยังไม่ได้บันทึก", "{0} characters too long, so it is not saved yet"),
    "saved": ("บันทึกแล้ว", "Saved"),
    "saves_when_left": ("บันทึกเมื่อพิมพ์เสร็จ", "Saved when you are done"),
    # settings: voice
    "sec_voice": ("เสียง", "Voice"),
    "set_early": ("เริ่มทำตั้งแต่ยังพูดไม่จบ", "Start while I am still talking"),
    "set_early_sub": ("เฉพาะขั้นที่ย้อนกลับได้ เช่น เปิดโปรแกรม", "Only steps that can be undone, such as opening a program"),
    "mic_default": ("ตัวที่ระบบเลือกไว้", "The one the system uses"),
    "mic_missing": ("ไม่ได้ต่ออยู่", "Not connected"),
    "mic_none": ("เครื่องนี้ไม่มีไมโครโฟน แต่พูดผ่านมือถือหรือ Mac ได้", "There is no microphone here, but you can talk through your phone or Mac"),
    # settings: safety
    "sec_safety": ("ความปลอดภัย", "Safety"),
    "safety_stop": ("กด Esc สองครั้งเพื่อหยุดทันที ถ้าคุณคลิกหรือพิมพ์เอง คู่บินจะหยุดรอคุณ",
                    "Press Esc twice to stop it at once. When you click or type yourself, it waits for you"),
    "set_confirm_sub": ("การลบ การจ่ายเงิน และคำสั่งในเทอร์มินัลจะถามก่อนเสมอ", "Deleting, paying and terminal commands always ask first"),
    "set_countdown": ("รอก่อนส่ง", "Wait before sending"),
    "seconds": ("วินาที", "seconds"),
    "countdown_range": ("ใส่ได้ตั้งแต่ {0} ถึง {1} วินาที", "Between {0} and {1} seconds"),
    "less": ("ลด", "Less"),
    "more": ("เพิ่ม", "More"),
    "set_blocked": ("โปรแกรมที่ห้ามแตะ", "Programs to stay out of"),
    "set_blocked_sub": ("คู่บินจะไม่คลิกและไม่พิมพ์ในโปรแกรมเหล่านี้", "Khubin never clicks or types in these"),
    "blocked_add": ("เพิ่มชื่อโปรแกรม", "Add a program"),
    "blocked_have": ("มีชื่อนี้อยู่แล้ว", "This one is on the list already"),
    "blocked_long": ("ชื่อยาวเกิน {0} ตัวอักษร", "This name is longer than {0} characters"),
    "blocked_full": ("เพิ่มได้ไม่เกิน {0} ชื่อ", "The list holds at most {0} names"),
    "blocked_none": ("ยังไม่มี", "None"),
    "remove_x": ("เอา {0} ออก", "Remove {0}"),
    # settings: phone and Mac
    "remote_intro": ("ดูหน้าจอนี้ พูด และสั่งงานจากมือถือหรือ Mac ของคุณ ผ่าน Tailscale เท่านั้น คนอื่นบนอินเทอร์เน็ตเข้าไม่ได้",
                     "See this screen, talk and give requests from your own phone or Mac. Only through Tailscale: nobody else on the internet can get in"),
    "remote_switch": ("เปิดให้ใช้จากเครื่องอื่น", "Allow my other devices"),
    "remote_starting": ("กำลังเปิด", "Switching on"),
    "remote_run": ("ทำแค่ครั้งแรก: เปิดเทอร์มินัล วางคำสั่งนี้ แล้วใส่รหัสผ่านของเครื่อง",
                   "Only once: open a terminal, paste this command and enter your computer's password"),
    "remote_check": ("ทำแล้ว ตรวจอีกครั้ง", "Done, check again"),
    "remote_checking": ("กำลังตรวจ", "Checking"),
    "remote_no_tailscale": ("เครื่องนี้ต้องมี Tailscale และล็อกอินไว้ก่อน มือถือหรือ Mac จึงจะเข้ามาได้ ติดตั้งได้ที่ tailscale.com/download",
                            "This computer needs Tailscale, signed in, before your phone or Mac can reach it. Get it at tailscale.com/download"),
    "remote_signed_out": ("ยังไม่ได้ล็อกอิน Tailscale ในเครื่องนี้", "Tailscale is not signed in on this computer"),
    "remote_no_https": ("ต้องเปิด HTTPS Certificates ในหน้าผู้ดูแล Tailscale ก่อน", "Turn on HTTPS Certificates in the Tailscale admin console first"),
    "remote_no_owner": ("ใน Tailscale เครื่องนี้เป็นของ tag ไม่ใช่ของคน จึงไม่รู้ว่าใครเป็นเจ้าของ ล็อกอิน Tailscale ในเครื่องนี้ด้วยบัญชีของคุณก่อน",
                        "In Tailscale this computer belongs to a tag, not to a person, so nobody can be let in. Sign it in to Tailscale with your own account first"),
    "remote_public": ("ที่อยู่นี้เปิดสู่อินเทอร์เน็ต ต้องปิด Tailscale Funnel ก่อน", "This address is open to the whole internet. Turn Tailscale Funnel off first"),
    "remote_failed": ("เปิดไม่ได้: {0}", "Could not be switched on: {0}"),
    "remote_pair": ("จับคู่เครื่องใหม่", "Pair a new device"),
    "remote_scan": ("สแกนด้วยกล้องมือถือที่เปิด Tailscale อยู่", "Scan this with the camera of a phone that has Tailscale on"),
    "remote_type": ("หรือเปิดที่อยู่ข้างล่าง แล้วพิมพ์รหัสนี้", "Or open the address below and type this code"),
    "remote_left": ("ใช้ได้อีก {0}", "Valid for {0}"),
    "remote_expired": ("รหัสหมดอายุแล้ว", "The code has expired"),
    "remote_new": ("ขอรหัสใหม่", "New code"),
    "remote_devices": ("เครื่องที่จับคู่ไว้", "Paired devices"),
    "remote_nobody": ("ยังไม่มีเครื่องที่จับคู่ไว้", "No device is paired yet"),
    "remote_now": ("กำลังใช้อยู่", "Connected now"),
    "remote_seen": ("ใช้ล่าสุด {0}", "Last used {0}"),
    "remove": ("เอาออก", "Remove"),
    "remove_sure": ("เอาออกเลยไหม?", "Remove it?"),
    "copy": ("คัดลอก", "Copy"),
    "copied": ("คัดลอกแล้ว", "Copied"),
    # settings: what was done
    "sec_history": ("งานที่ผ่านมา", "Recent requests"),
    "history_none": ("ยังไม่มีงาน เมื่อสั่งงานแล้ว ทุกขั้นที่ทำจะมาอยู่ที่นี่", "Nothing yet. Every step of your requests will be listed here"),
    "history_note": ("ไม่ได้บันทึกลงเครื่อง ปิดคู่บินแล้วหายไป", "Not saved to the disk. Gone when Khubin closes"),
    "not_done": ("ทำไม่สำเร็จ", "Not done"),
    "steps_n": ("{0} ขั้น", "{0} steps"),
    "steps_1": ("1 ขั้น", "1 step"),
    "steps_0": ("ไม่มีขั้นตอน", "No steps"),
    "took_s": ("{0} วินาที", "{0} s"),
    "took_min": ("{0} นาที", "{0} min"),
    "did_say": ("บอกว่า “{0}”", "Said “{0}”"),
    "did_ask": ("ถามว่า “{0}”", "Asked “{0}”"),
    "did_guide": ("ให้คุณคลิก {0}", "Asked you to click {0}"),
    "did_draw": ("วาดบนหน้าจอ “{0}”", "Drew on the screen “{0}”"),
    "did_style": ("เปลี่ยนสีแถบ", "Changed the bar's colours"),
    "did_speed": ("เปลี่ยนความเร็ว", "Changed the speed"),
    "did_mute": ("ปิดไมโครโฟน", "Turned the microphone off"),
    "why_stale": ("หน้าจอตรงนั้นเปลี่ยนไปก่อน", "That part of the screen had changed"),
    "why_late": ("ปุ่มที่กดไปก่อนหน้าเพิ่งทำงาน เลยไม่กดซ้ำ", "The button pressed before had only just answered"),
    "why_cancelled": ("หยุดก่อนถึงขั้นนี้", "Stopped before this step"),
    "why_person": ("คุณจับเมาส์ก่อน", "You took the mouse"),
    "why_own_window": ("เป็นหน้าต่างของคู่บินเอง มีแต่คุณที่ใช้ได้", "It is a window of Khubin itself, which only you use"),
    "why_off_screen": ("อยู่นอกหน้าจอ", "It was outside the screen"),
    "why_no_app": ("ไม่มีโปรแกรมนี้ในเครื่อง", "This program is not installed"),
    "why_no_window": ("หน้าต่างโปรแกรมยังไม่ขึ้น", "Its window had not come yet"),
    "why_declined": ("คุณบอกว่าไม่ทำ", "You said no"),
    "why_no_answer": ("ไม่มีใครตอบ", "Nobody answered"),
    "why_broken_off": ("ถูกหยุดกลางคัน", "It was broken off"),
    "why_password": ("ช่องรหัสผ่าน คุณต้องพิมพ์เอง", "A password field: only you type there"),
    "why_secret": ("เลขบัตร คุณต้องพิมพ์เอง", "Card numbers are only typed by you"),
    "why_address": ("ไม่เปิดที่อยู่แบบนี้", "This kind of address is not opened"),
    "why_blocked": ("อยู่ในโปรแกรมที่ห้ามแตะ", "This program is on your list to stay out of"),
    # settings: about
    "sec_about": ("เกี่ยวกับ", "About"),
    "version": ("รุ่น {0}", "Version {0}"),
    "about_what": ("พูดหรือพิมพ์สิ่งที่อยากให้ทำ แล้วดูคู่บินทำให้บนหน้าจอ", "Say or type what you want done, and watch it happen on your screen"),
    "about_keys": ("ปุ่มที่ควรรู้", "Keys worth knowing"),
    "key_open": ("เปิดหรือซ่อนแถบ", "Open or hide the bar"),
    "key_stop": ("หยุดทุกอย่างทันที", "Stop everything at once"),
    "key_line": ("ขึ้นบรรทัดใหม่", "Start a new line"),
    "key_last": ("เรียกคำสั่งก่อนหน้า", "Bring back your last request"),
    "about_private": ("ระหว่างทำงานคู่บินส่งภาพหน้าจอและคำสั่งของคุณไปให้ AI ที่คุณเลือกเท่านั้น เสียงพูดแปลงเป็นข้อความในเครื่องนี้ ไม่เก็บภาพหรือเสียงไว้ในเครื่อง",
                      "While a request runs, pictures of the screen and your words go to the AI that you have chosen, and to nobody else. Speech becomes text on this computer, and neither pictures nor sound are kept on it"),
    "set_debug_sub": ("เก็บข้อความที่สั่งและทุกขั้นที่ทำไว้ใน {0}", "Also keeps what you asked and every step in {0}"),
}
ALL = {**MORE, **TEXTS}                     # the core's own always win over the ones kept here
KEYS = {"super": "Super", "ctrl": "Ctrl", "alt": "Alt"}         # what stands on the keys of a PC with Linux
KEY = re.compile(r"\{(hold|free)\}")


def say(language: str, key: str, *args: object) -> str:
    """One text, "" for a key that nobody has words for."""
    both = ALL.get(key)
    if not both:
        return ""
    text = both[0 if language == "th" else 1]
    return text.format(*args) if args else text


def words(language: str, names: dict[str, str] | None = None, free: str = "super", hold: tuple[str, ...] = tuple(KEYS)) -> dict[str, str]:
    """All words in one language, for a page. names, free, hold: see Keys in system.py."""
    i, stands = 0 if language == "th" else 1, {**KEYS, **(names or {})}
    *others, last = [stands[k] for k in hold if k in KEYS]
    have = {"free": stands[free], "hold": ", ".join(others) + (" หรือ ", " or ")[i] + last if others else last}
    return {key: KEY.sub(lambda m: have[m[1]], both[i]) for key, both in ALL.items()}
