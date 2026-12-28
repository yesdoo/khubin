"""Every sentence the person can read, in Thai and English. Keep them short: they are read while something moves.

What the bar shows below a problem says what to do. When that is a command, it stands behind a colon and a space, and nothing else does:
the bar makes it a thing to copy. Sentences that name a system or its settings are in host/, and win over the ones here.
"""
from __future__ import annotations

from .. import host

TEXTS: dict[str, tuple[str, str]] = {
    # the bar
    "placeholder": ("บอกได้เลยว่าอยากให้ทำอะไร", "Tell me what to do"),
    "listening": ("ฟังอยู่ พูดได้เลย", "Listening"),
    "listening_phone": ("กำลังฟังจากมือถือ", "Listening to your phone"),
    "listening_laptop": ("กำลังฟังจากอีกเครื่อง", "Listening to your other computer"),
    "looking": ("กำลังดูหน้าจอ", "Looking at the screen"),
    "thinking": ("กำลังคิด", "Thinking"),
    "slow": ("ใช้เวลานานกว่าปกติ รอสักครู่", "This is taking longer than usual"),
    "working": ("กำลังทำ", "Working"),
    "stopped": ("หยุดแล้ว", "Stopped"),
    "paused": ("หยุดรอคุณอยู่", "Paused for you"),
    "paused_sub": ("กด ▶ หรือบอก “ทำต่อ” เมื่อพร้อม", "Press ▶ or say “continue” when you are ready"),
    "paused_sub_deaf": ("กด ▶ เมื่อพร้อม", "Press ▶ when you are ready"),
    "done": ("เสร็จแล้ว", "Done"),
    "waiting_you": ("รอคุณคลิกจุดที่วงไว้", "Click the circled spot to go on"),
    "nothing_to_do": ("ไม่มีงานที่ค้างอยู่", "Nothing is running"),
    # what a step is called while it happens: {0} is the name of the thing
    "do_click": ("คลิก {0}", "Click {0}"),
    "do_double": ("ดับเบิลคลิก {0}", "Double-click {0}"),
    "do_right": ("คลิกขวา {0}", "Right-click {0}"),
    "do_drag": ("ลาก {0}", "Drag {0}"),
    "do_scroll": ("เลื่อนหน้าจอ", "Scroll"),
    "do_type": ("พิมพ์ {0}", "Type {0}"),
    "do_key": ("กด {0}", "Press {0}"),
    "do_open": ("เปิด {0}", "Open {0}"),
    "do_url": ("ไปที่ {0}", "Go to {0}"),
    "do_move": ("ขยับเมาส์", "Move the mouse"),
    # asking before a risky step: {0} is the thing, {1} the program
    "yes": ("ทำเลย", "Go ahead"),
    "no": ("ไม่ทำ", "Don't"),
    "ask_send": ("พร้อมส่งแล้ว ให้ส่งเลยไหม?", "Ready to send. Send it?"),
    "ask_publish": ("คนอื่นจะเห็นสิ่งนี้ ให้เผยแพร่เลยไหม?", "Other people will see this. Publish it?"),
    "ask_delete": ("ลบแล้วอาจกู้คืนไม่ได้ ให้ลบเลยไหม?", "This may be gone for good. Delete it?"),
    "ask_cancel": ("จะยกเลิกรายการนี้ ทำเลยไหม?", "This cancels an order, a booking or a request. Go ahead?"),
    "ask_pay": ("จะสั่งซื้อหรือจ่ายเงิน ยืนยันไหม?", "This buys or pays for something. Confirm?"),
    "about_money": ("ขั้นนี้เป็นเรื่องเงิน ยืนยันไหม?", "This step is about money. Confirm?"),
    "ask_account": ("ขั้นนี้เกี่ยวกับบัญชีหรือสิทธิ์การใช้งาน ทำเลยไหม?", "This step is about an account or a permission. Go ahead?"),
    "installs": ("จะติดตั้งโปรแกรม ทำเลยไหม?", "This installs a program. Go ahead?"),
    "opens_program": ("ไฟล์นี้เป็นโปรแกรม เปิดแล้วจะทำอะไรกับเครื่องนี้ก็ได้ เปิดเลยไหม?", "This file is a program. Once it is open it can do anything on this computer. Open it?"),
    "takes_words": ("ลิงก์นี้พาข้อความไปให้เว็บปลายทางด้วย เปิดเลยไหม?", "This link takes words along to the site. Open it?"),
    "permits": ("จะอนุญาตคำขอนี้ ทำเลยไหม?", "This gives permission. Go ahead?"),
    "accepts_terms": ("จะยอมรับเงื่อนไขในนามของคุณ ทำเลยไหม?", "This accepts terms in your name. Go ahead?"),
    "ask_step": ("ขั้นนี้ต้องให้คุณยืนยันก่อน ทำเลยไหม?", "This step needs your OK. Go ahead?"),
    "ask_command": ("จะสั่งเครื่องด้วยคำสั่งนี้ในเทอร์มินัล ทำเลยไหม?", "About to run this command. Run it?"),
    "ask_answer": ("จะตอบโปรแกรมที่ถามอยู่ในเทอร์มินัล ส่งคำตอบนี้เลยไหม?", "A program in the terminal waits for an answer. Give it this one?"),
    "answers": ("โปรแกรม: {0}", "Program: {0}"),
    "only_enter": ("(กด Enter โดยไม่พิมพ์อะไร)", "(only Enter)"),
    "ask_discard": ("งานที่ยังไม่ได้บันทึกจะหายไป ทำเลยไหม?", "Unsaved work will be lost. Go ahead?"),
    "ask_overwrite": ("จะเขียนทับของเดิม ทำเลยไหม?", "This replaces what is there. Go ahead?"),
    "ask_power": ("จะปิดเครื่อง รีสตาร์ต หรือออกจากระบบ ทำเลยไหม?", "This shuts down, restarts or signs out. Go ahead?"),
    "signs_out": ("จะออกจากระบบ ทำเลยไหม?", "This signs you out. Go ahead?"),
    "ask_long": ("ทำมานานแล้วยังไม่เสร็จ ให้ทำต่อไหม?", "This is taking many steps. Keep going?"),
    "say_clearly": ("ถ้าจะให้ทำ พูดว่า “ยืนยัน” หรือกดปุ่ม “ทำเลย”", "To go ahead, say “confirm” or press “Go ahead”"),
    "ask_detail": ("กด “{0}” ใน {1}", "“{0}” in {1}"),
    "ai_says": ("AI: {0}", "AI: {0}"),
    "in_terminal": ("เทอร์มินัล: {0}", "Terminal: {0}"),
    "half_seen": ("คู่บินมองไม่เห็นคำสั่งนี้ทั้งบรรทัด ดูในเทอร์มินัลก่อนตอบ", "Khubin cannot see the whole command. Look at it in the terminal first"),
    "half_seen_elsewhere": ("คู่บินมองไม่เห็นคำสั่งนี้ทั้งบรรทัด ดูบนหน้าจอก่อนตอบ", "Khubin cannot see the whole command. Look at it on the screen first"),
    "ask_countdown": ("จะส่งให้เองใน {0} วินาที", "Sending in {0} seconds"),
    # problems
    "no_key": ("คู่บินยังไม่ได้เชื่อมต่อกับ AI", "Khubin is not connected to an AI yet"),
    "no_key_sub": ("เชื่อมต่อได้ในการตั้งค่า", "Connect one in Settings"),
    "bad_key": ("AI ไม่รับคีย์นี้", "The AI does not accept this key"),
    "bad_key_sub": ("ตรวจดูหรือใส่คีย์ใหม่ในการตั้งค่า", "Check it, or enter another one, in Settings"),
    "own_brain": ("ไฟล์ brain.py ในโฟลเดอร์การตั้งค่าใช้ไม่ได้", "The file brain.py in your settings folder does not work"),
    "own_brain_sub": ("ดูสาเหตุในเทอร์มินัลด้วยคำสั่ง: khubin doctor", "This command in a terminal tells you why: khubin doctor"),
    "limit": ("ใช้โควตา AI ครบแล้ว", "Your usage limit for the AI is reached"),
    "limit_sub": ("ใช้ได้อีกครั้ง {0} น.", "Available again at {0}"),
    "limit_near": ("ใช้โควตา AI ใกล้ครบแล้ว", "Close to your usage limit for the AI"),
    "budget": ("ใช้ครบงบเดือนนี้ที่คุณตั้งไว้แล้ว", "The budget you have set for this month is used up"),
    "budget_sub": ("เพิ่มงบได้ในการตั้งค่า", "You can raise it in Settings"),
    "budget_near": ("ใกล้ครบงบเดือนนี้ที่คุณตั้งไว้แล้ว", "Close to the budget you have set for this month"),
    "consent_sub": ("ถ้ายอมรับ ให้ยืนยันในการตั้งค่า หรือเลือก AI อื่น", "If you agree, say so in Settings, or choose another AI there"),
    "overloaded": ("ตอนนี้ AI ไม่ว่าง รอสักครู่แล้วลองใหม่", "The AI is very busy. Try again in a moment"),
    "network": ("ต่ออินเทอร์เน็ตไม่ได้", "No internet connection"),
    "lan_refused": ("ระบบยังไม่ให้คู่บินต่อกับเครื่องอื่นในเครือข่ายของคุณ", "The system does not let Khubin reach other computers in your network yet"),
    "lan_refused_sub": ("อนุญาตในการตั้งค่าของระบบ", "Allow it in the settings of the system"),
    "lan_name_sub": ("ดูว่าเครื่องนั้นเปิดอยู่ และชื่อถูกต้อง", "Is that computer on, and is the name right?"),
    "refused": ("ช่วยเรื่องนี้ไม่ได้", "I can't help with that"),
    "unknown": ("มีบางอย่างผิดพลาด ลองอีกครั้ง", "Something went wrong. Please try again"),
    "driver_dead": ("ควบคุมหน้าจอไม่ได้ กด “ลองใหม่” ถ้ายังไม่ได้ ให้ปิดแล้วเปิดคู่บินใหม่", "Can't control the screen. Press “Try again”; if that does not help, restart Khubin"),
    "locked": ("หน้าจอล็อกอยู่ ปลดล็อกก่อน แล้วกด “ลองใหม่”", "The screen is locked. Unlock it, then press “Try again”"),
    "locked_uac": ("ระบบถามคุณอยู่", "The system is asking you something"),
    "locked_uac_sub": ("ตอบคำถามบนหน้าจอเอง แล้วกด “ลองใหม่”", "Answer it on the screen yourself, then press “Try again”"),
    "not_allowed_screen": ("ระบบยังไม่ให้คู่บินดูหน้าจอ", "The system does not let Khubin see the screen yet"),
    "not_allowed_screen_sub": ("อนุญาตในการตั้งค่าของระบบ แล้วกด “ลองใหม่”", "Allow it in the settings of the system, then press “Try again”"),
    "not_allowed_control": ("ระบบยังไม่ให้คู่บินใช้เมาส์และคีย์บอร์ด", "The system does not let Khubin use the mouse and the keyboard yet"),
    "not_allowed_control_sub": ("อนุญาตในการตั้งค่าของระบบ แล้วกด “ลองใหม่”", "Allow it in the settings of the system, then press “Try again”"),
    "out_of_reach": ("หน้าต่างนี้เป็นของโปรแกรมที่มีสิทธิ์สูงกว่าคู่บิน มีแต่คุณที่ใช้ได้", "This window belongs to a program with more rights than Khubin. Only you can use it"),
    "out_of_reach_sub": ("ทำขั้นนี้เอง แล้วกด “ลองใหม่” ให้คู่บินทำต่อ", "Do this step yourself, then press “Try again” and Khubin goes on"),
    "blind": ("ตอนนี้คู่บินมองไม่เห็นว่าคุณจับเมาส์หรือคีย์บอร์ดเมื่อไร จึงยังไม่กดอะไร", "Khubin can't notice your hand on the mouse or the keyboard right now, so it presses nothing"),
    "blind_sub": ("ถ้ามีช่องให้ใส่รหัสผ่านเปิดอยู่ ใส่ให้เสร็จหรือปิดก่อน แล้วกด “ลองใหม่”", "If something is asking for a password, enter it or close it first, then press “Try again”"),
    "no_mic": ("เครื่องนี้ไม่มีไมโครโฟน พิมพ์สั่งได้ หรือพูดผ่านมือถือ", "No microphone here. Type, or talk through your phone"),
    "mic_denied": ("ระบบยังไม่ให้คู่บินใช้ไมโครโฟน อนุญาตได้ในการตั้งค่าของระบบ ระหว่างนี้พิมพ์สั่งได้",
                   "The system does not let Khubin use the microphone. Allow it in the settings of the system. Until then you can type"),
    "mic_lost": ("ไมโครโฟนหลุด เสียบใหม่ หรือพิมพ์สั่งแทนได้", "The microphone was disconnected. Plug it in again, or type"),
    "mic_other": ("ไม่พบไมโครโฟนที่เลือกไว้ ใช้ “{0}” แทน", "The chosen microphone is not here. Using “{0}”"),
    "ears_dead": ("ระบบฟังเสียงใช้ไม่ได้ ยังพิมพ์สั่งได้", "Speech is not available. You can still type"),
    "ears_coming": ("กำลังโหลดระบบฟังเสียง {0}% ระหว่างนี้พิมพ์สั่งได้", "Fetching the speech recognition: {0}%. Until then you can type"),
    "ears_off": ("ยังไม่ได้โหลดระบบฟังเสียง โหลดได้ในการตั้งค่า > เสียง", "The speech recognition has not been fetched yet. You can do that in Settings > Voice"),
    "ears_failed": ("โหลดระบบฟังเสียงยังไม่สำเร็จ คู่บินจะลองใหม่เอง ระหว่างนี้พิมพ์สั่งได้", "The speech recognition could not be fetched yet. Khubin tries again by itself. Until then you can type"),
    "ai_ready": ("AI ในเครื่องนี้พร้อมแล้ว สั่งงานได้เลย", "The AI on this computer is ready. Tell me what to do"),
    "ears_ready": ("ฟังเสียงได้แล้ว กดไมโครโฟนที่แถบแล้วพูดได้เลย", "Khubin can listen now. Press the microphone in the bar and talk"),
    "hotkey_taken": ("ปุ่มลัดเปิดแถบมีโปรแกรมอื่นใช้อยู่ เลือกปุ่มอื่นในการตั้งค่า", "Another program uses the shortcut for this bar. Pick another in Settings"),
    "too_long": ("บทสนทนายาวเกินไปแล้ว กด “ลองใหม่” ได้เลย", "This conversation has become too long. Press “Try again”"),
    "no_answer": ("ยังไม่ได้ทำ เพราะไม่มีคำตอบ กด “ลองใหม่” เพื่อทำต่อ", "Not done, because nobody answered. Press “Try again” to go on"),
    "mic_quiet": ("ปิดไมโครโฟนให้แล้ว เพราะเงียบไป {0}", "Microphone off after {0} of silence"),
    "same_thing": ("ลองหลายครั้งแล้วยังไม่สำเร็จ ลองสั่งอีกแบบ หรือทำขั้นนี้เองแล้วกด “ลองใหม่”", "Tried several times without success. Ask in another way, or do this step yourself and press “Try again”"),
    # when there is no bar to say it with
    "no_start": ("คู่บินเปิดไม่ขึ้น ดูสาเหตุได้ในเทอร์มินัลด้วยคำสั่ง: khubin doctor", "Khubin could not start. This command in a terminal tells you why: khubin doctor"),
    "no_bar": ("แสดงแถบของคู่บินไม่ได้ ลองเปิดคู่บินอีกครั้ง ถ้ายังไม่ขึ้น ดูสาเหตุในเทอร์มินัลด้วยคำสั่ง: khubin doctor",
               "Khubin's bar cannot be shown. Open Khubin again; if that does not help, this command in a terminal tells you more: khubin doctor"),
    # the command in a terminal
    "not_running": ("คู่บินยังไม่ได้เปิด เปิดได้ด้วยคำสั่ง: khubin", "Khubin is not running. Start it with: khubin"),
    "already_running": ("คู่บินเปิดอยู่แล้ว", "Khubin is already running"),
    "say_what": ("จะให้ทำอะไร? เช่น: khubin \"เปิดเครื่องคิดเลข\"", "What shall it do? For example: khubin \"open the calculator\""),
    # a new version; update_<code> for each code of khubin/update.py
    "update_begins": ("กำลังโหลดรุ่น {0} เสร็จแล้วคู่บินจะปิดและเปิดใหม่เอง", "Getting version {0}. Khubin will close and open again by itself"),
    "update_done": ("อัปเดตเป็นรุ่น {0} แล้ว", "Updated to version {0}"),
    "update_network": ("ต่อ GitHub ไม่ได้ ตรวจอินเทอร์เน็ตแล้วลองใหม่", "Cannot reach GitHub. Check the internet connection and try again"),
    "update_damaged": ("ไฟล์ที่โหลดมาไม่ตรงกับที่เราปล่อย จึงไม่ได้ติดตั้ง ลองใหม่อีกครั้ง", "The download is not the file we released, so it was not installed. Try again"),
    "update_stranger": ("ไฟล์นี้ไม่มีลายเซ็นของเรา จึงไม่ได้ติดตั้ง โหลดเองได้ที่ github.com/yesdoo/khubin", "This does not carry our signature, so nothing was installed. Get Khubin at github.com/yesdoo/khubin"),
    "update_room": ("พื้นที่ในดิสก์ไม่พอ ลบบางอย่างแล้วลองใหม่", "Not enough room on the disk. Free some and try again"),
    "update_system": ("รุ่นใหม่ต้องใช้ระบบที่ใหม่กว่านี้ อัปเดตระบบของเครื่องก่อน", "The new version needs a newer system. Update this computer first"),
    "update_place": ("ย้ายคู่บินไปไว้ในโฟลเดอร์แอปพลิเคชันก่อน แล้วเปิดใหม่จากที่นั่น", "Move Khubin into the Applications folder first, and open it from there"),
    "update_rights": ("คู่บินในเครื่องนี้ติดตั้งโดยผู้ใช้คนอื่น ให้คนนั้นอัปเดต", "Another user has installed Khubin on this computer. Ask them to update it"),
    "update_not_here": ("คู่บินชุดนี้ไม่ได้ติดตั้งจากไฟล์ที่เราปล่อย จึงอัปเดตเองไม่ได้ โหลดได้ที่ github.com/yesdoo/khubin", "This copy was not installed from a release, so it cannot update itself. Get Khubin at github.com/yesdoo/khubin"),
    "update_failed": ("อัปเดตไม่สำเร็จ ยังใช้รุ่นเดิมต่อได้ ลองใหม่ หรือโหลดเองที่ github.com/yesdoo/khubin", "The update did not work. You still have the old version. Try again, or get it at github.com/yesdoo/khubin"),
    # settings window
    "settings": ("การตั้งค่า", "Settings"),
    "set_language": ("ภาษาของแอป", "Language"),
    "set_model": ("โหมด AI", "AI mode"),
    "model_standard": ("มาตรฐาน (เหมาะกับงานทั่วไป)", "Standard (for most things)"),
    "model_careful": ("รอบคอบ (ช้าลงเล็กน้อย)", "Careful (a little slower)"),
    "model_light": ("ประหยัด (ใช้เงินหรือโควตาน้อยลง)", "Light (costs you less)"),
    "set_speed": ("ความเร็วเมาส์และการพิมพ์", "Mouse and typing speed"),
    "speed_slow": ("ช้า ดูตามทัน", "Slow, easy to follow"),
    "speed_normal": ("ปกติ", "Normal"),
    "speed_fast": ("เร็วที่สุด", "As fast as possible"),
    "set_confirm": ("ก่อนส่งข้อความ", "Before sending a message"),
    "confirm_ask": ("ถามทุกครั้ง", "Always ask"),
    "confirm_countdown": ("นับถอยหลังแล้วส่งให้เอง", "Count down, then send"),
    "set_instructions": ("สิ่งที่อยากให้จำไว้เสมอ", "What it should always keep in mind"),
    "set_hotkey": ("ปุ่มลัดเปิดแถบ", "Shortcut to open the bar"),
    "set_listen": ("เริ่มฟังทันทีเมื่อเปิดแถบ", "Start listening when the bar opens"),
    "set_mic": ("ไมโครโฟน", "Microphone"),
    "set_position": ("ตำแหน่งแถบ", "Position of the bar"),
    "set_remote": ("สั่งจากมือถือหรือ Mac", "Use from a phone or Mac"),
    "set_debug": ("บันทึกละเอียดเพื่อหาสาเหตุปัญหา", "Detailed log for finding problems"),
    # how long something lasts, see lasting()
    "time_s": ("{0} วินาที", "{0} seconds"),
    "time_1s": ("1 วินาที", "1 second"),
    "time_min": ("{0} นาที", "{0} minutes"),
    "time_1min": ("1 นาที", "1 minute"),
    "time_half": ("{0} นาทีครึ่ง", "{0}½ minutes"),
    "time_min_s": ("{0} นาที {1} วินาที", "{0} min {1} s"),
    "time_hour": ("1 ชั่วโมง", "1 hour"),
    # why a step was not carried out, in the list of recent requests; the other reasons are in ui/words.py
    "why_locked": ("หน้าจอล็อกอยู่ หรือระบบถามคุณอยู่", "The screen was locked, or the system was asking you something"),
    "why_not_allowed": ("ระบบยังไม่ให้คู่บินทำ", "The system did not let Khubin do it yet"),
    "why_out_of_reach": ("หน้าต่างนั้นมีแต่คุณที่ใช้ได้", "Only you can use that window"),
    "why_blind": ("ตอนนั้นมองไม่เห็นว่าคุณจับเมาส์หรือคีย์บอร์ดเมื่อไร", "Your hand could not be noticed just then"),
    "why_garbled": ("ข้อความในช่องไม่ตรงกับที่พิมพ์", "What stands there is not what was typed"),
    **host.TEXTS,
}


def tr(lang: str, key: str, *args) -> str:
    th, en = TEXTS[key]
    s = th if lang == "th" else en
    return s.format(*args) if args else s


def lasting(lang: str, seconds: float) -> str:
    """How long that is, the way people say it: 90 -> "1½ minutes". Up to an hour, the longest of our settings. ui/web/controls.js does the same."""
    if seconds < 60:
        return tr(lang, "time_1s") if seconds == 1 else tr(lang, "time_s", f"{seconds:g}")
    minutes, rest = divmod(round(seconds), 60)
    if minutes >= 60:
        return tr(lang, "time_hour")
    if rest:
        return tr(lang, "time_half", minutes) if rest == 30 else tr(lang, "time_min_s", minutes, rest)
    return tr(lang, "time_1min") if minutes == 1 else tr(lang, "time_min", minutes)
