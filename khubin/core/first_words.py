"""The words of the first five minutes, and of choosing an AI or a speech recognition later, Thai and English, for first_run.py.

Names of buttons and lists of macOS and Windows stand in quotes, exactly as the system writes them. When a system changes one of them,
it changes here and nowhere else. \\u2060 keeps two halves of a Thai word on one line, where a browser would part them.

Our own name is คู่บิน in Thai sentences, but Khubin wherever somebody has to find it in a list or a folder of the system: there it
stands in Latin letters, whatever the language.
"""
from __future__ import annotations

from dataclasses import dataclass

Pair = tuple[str, str]                  # Thai, English
Button = tuple[str, Pair]               # what it does (see First.press), and what stands on it


@dataclass(frozen=True)
class Words:
    title: Pair
    lines: tuple[Pair, ...] = ()        # sentences
    steps: tuple[Pair, ...] = ()        # numbered: what to do outside of our window
    note: Pair | None = None            # smaller, at the end
    main: Button | None = None
    other: Button | None = None
    request: Pair | None = None         # what the practice button asks for
    examples: tuple[Pair, ...] = ()


@dataclass(frozen=True)
class Way:
    """One way to an AI, or to somebody who turns speech into words, for the page that lets the person choose."""
    id: str                             # what the host knows it by
    name: Pair
    sub: Pair                           # what one needs for it, and who sees the pictures or gets the sound
    once: Pair | None = None            # said in its place when it only needs a click, because it is connected or has its key
    best: bool = False
    more: bool = False                  # only behind "More ways"
    # only for a way that needs a key:
    who: str = ""                       # whose key it is
    page: str = ""                      # where one gets it
    steps: tuple[Pair, ...] = ()
    note: Pair | None = None            # what one has to know before the pictures go there
    agree: bool = False                 # and has to agree to: it stands first, and the button says so
    fields: tuple[tuple[str, Pair], ...] = ()   # more than a key: all of it goes on together, as JSON
    asks: bool = False                  # has a page that explains it first, without anything to type

    @property
    def own_page(self) -> bool:
        return bool(self.page or self.fields or self.asks)


PRIVACY = "https://github.com/yesdoo/khubin/blob/main/PRIVACY.md"
RECIPE = "https://github.com/yesdoo/khubin/blob/main/docs/speech-at-home.md"        # how to let a computer of one's own listen
OWN = "own"                             # the speech recognition that comes with the program

LATER: Button = ("skip", ("ไว้ทีหลัง", "Not now"))
TYPE: Button = ("skip", ("พิมพ์อย่างเดียวก่อน", "I'll type for now"))
# Left out when the AI runs on this computer.
BESIDE: Pair = ("ตอนไมโครโฟนเปิดอยู่ คำที่คุณคุยกับคนข้าง ๆ ก็กลายเป็นข้อความ และส่งไปให้ {ai}",
                "While the microphone is on, what you say to people beside you becomes text too and goes to {ai}.")
# Where the sound goes: the first one is only true for our own speech recognition, the second one takes its place when they have chosen another.
HERE: Pair = ("เสียงแปลงเป็นข้อความในเครื่องนี้ ไม่มีเสียงถูกส่งออกไป", "Speech becomes text on this computer. No sound leaves it.")
SENT: Pair = ("เสียงของคุณ รวมถึงที่คุยกับคนข้าง ๆ ส่งไปให้ {hearer} แปลงเป็นข้อความ คุณเลือกไว้ในการตั้งค่า > เสียง",
              "Your voice, also what you say to people beside you, goes to {hearer} to be turned into text. You have chosen that in Settings > Voice.")
SETTINGS: Button = ("settings", ("เปิดการตั้งค่า", "Open Settings"))

# What macOS 27.3 warns of is what any program with this permission could do. Say so, and do not talk it away.
HONEST: Pair = (
    "คำเตือนสีแดงห้าข้อบอกว่าโปรแกรมที่ได้สิทธิ์นี้ทำอะไรได้บ้าง และเป็นความจริง macOS ไม่มีสิทธิ์แบบที่แคบกว่านี้ให้ขอ "
    "คู่บินใช้สิทธิ์นี้แค่ดูว่าปุ่มไหนอยู่ตรงไหน แล้วคลิกและพิมพ์ตามที่คุณสั่ง อนุญาตเฉพาะเมื่อคุณเชื่อ\u2060ใจคู่บิน",
    "The five red warnings say what a program with this permission could do, and they are true. macOS has no smaller one that we could ask "
    "for. Khubin uses it to find buttons, to click and to type, for what you ask it to do. Allow it only if you trust Khubin.")

WORDS: dict[str, Words] = {
    "hello": Words(
        ("บอก แล้วดูคู่บินทำให้", "Say it, and watch it done"),
        (("พูดหรือพิมพ์สิ่งที่อยากให้ทำ คู่บินจะดูหน้าจอ แล้วใช้เมาส์และคีย์บอร์ดทำให้ต่อหน้าคุณ",
          "Say or type what you want. Khubin looks at the screen and uses the mouse and the keyboard, right in front of you."),
         ("หยุดได้ทุกเมื่อ กด Esc สองครั้ง หรือคลิกเอง", "Stop it at any time: press Esc twice, or click yourself."),
         ("ก่อนส่ง จ่ายเงิน หรือลบถาวร จะถามคุณก่อน", "It asks before it sends, pays or deletes for good."),
         ("คู่บินใช้ฟรี แต่ต้องมี AI ช่วยคิด อีกสองหน้าคุณจะได้เลือกเอง มีทั้งแบบฟรีและแบบเสียเงิน",
          "Khubin is free, but an AI has to think for it. You choose one in a moment: some are free, some cost money.")),
        note=("เมื่อกดเริ่ม คู่บินจะโหลดระบบฟังเสียงมาเก็บในเครื่องนี้ ราว 680 MB ทำอย่างอื่นไปด้วยได้ ถ้าใช้เน็ตมือถืออยู่ เลือกโหลดทีหลัง",
              "When you start, Khubin fetches its speech recognition to this computer, about 680 MB. You can go on meanwhile. On mobile internet, fetch it later."),
        main=("start", ("เริ่มเลย", "Start")), other=("start_later", ("เริ่มเลย แต่โหลดระบบฟังเสียงทีหลัง", "Start, and fetch it later"))),
    "try": Words(
        ("ลองดูก่อน", "Try it first"),
        (("พิมพ์ว่า “เลื่อนลง” แล้วกด Enter คำสั่งง่าย ๆ แบบนี้ทำได้ทันที ไม่ต้องล็อกอินหรือใช้อินเทอร์เน็ต",
          "Type “scroll down” and press Enter. Plain commands like this work at once, without signing in and without the internet."),),
        main=None, other=("skip", ("ข้าม", "Skip")),
        examples=(("เปิด Chrome แล้วหาร้านกาแฟแถวนี้", "Open Chrome and look for a coffee shop nearby"),
                  ("หน้านี้พูดถึงอะไร", "What is this page about?"),
                  ("เปลี่ยนภาพพื้นหลังตรงไหน", "Where do I change the wallpaper?"),
                  ("ย้ายรูปที่โหลดมาไปไว้ในโฟลเดอร์ใหม่", "Put the pictures I downloaded into a new folder"),
                  ("เขียนตอบเมลนี้ว่าได้ครับ เจอกันบ่ายสอง", "Answer this mail: yes, see you at two"),
                  ("สอนวิธีใส่ตารางใน Word", "Show me how to add a table in Word"),
                  ("กรอกแบบฟอร์มนี้จากไฟล์ที่เปิดอยู่", "Fill in this form from the file that is open"),
                  ("ปิดแท็บ", "Close the tab"))),
    "ai": Words(
        ("เลือก AI ที่จะช่วยคุณ", "Choose the AI that helps you"),
        (("ระหว่างที่ทำงานที่คุณสั่ง AI จะได้เห็นภาพหน้าจอและคำสั่งของคุณ เลือกเจ้าที่คุณเชื่อ\u2060ใจ",
          "While it works on something you asked for, the AI sees pictures of your screen and your words. Choose one that you trust."),
         ("คีย์คือรหัสยาว ๆ จากบริษัท AI ไม่ใช่แพ็กเกจรายเดือน ใช้เท่าไรจ่ายเท่านั้น ยกเว้นคีย์ฟรีของ Google",
          "A key is a long code from the AI company, not a monthly plan. You pay by use, except with Google's free key.")),
        note=("ปิดหน้าต่างที่เป็นความลับก่อนสั่งงาน ภาพไม่เก็บลงเครื่องนี้", "Close private windows before you ask for something. Pictures are not kept on this computer."),
        other=LATER),
    "ai_key": Words(
        ("ใส่คีย์ของ {who}", "Your {who} key"),
        main=("page", ("เปิดหน้าสร้างคีย์", "Open the page for keys")), other=("back", ("ย้อนกลับ", "Back"))),
    "ai_other": Words(
        ("ต่อกับบริการอื่น", "Connect another service"),
        (("ใช้ได้กับทุกบริการที่รับคำสั่งแบบเดียวกับ OpenAI และต้องเลือกรุ่นที่ดูภาพได้ ภาพหน้าจอและคำสั่งของคุณจะส่งไปที่ที่อยู่นี้",
          "Any service that is OpenAI compatible works, with a model that can see pictures. Pictures of your screen and your words go to this address."),),
        note=("ดูก่อนว่าบริการนั้นเก็บภาพไปใช้ต่อหรือไม่ รุ่นที่ใช้ฟรีมักเก็บ", "Look up first what this service does with the pictures. Models that cost nothing often keep them."),
        other=("back", ("ย้อนกลับ", "Back"))),
    "ai_local": Words(
        ("ใช้ AI ในเครื่องนี้", "Use an AI on this computer"),
        (("ไม่มีภาพหรือคำสั่งออกจากเครื่อง และไม่มีค่าใช้จ่าย", "No picture and no word leaves this computer, and it costs nothing."),
         ("ยังเป็นแบบทดลอง เหมาะกับงานสั้น ๆ ทีละขั้น และยังพลาดบ่อย งานหลายขั้นมักทำไม่สำเร็จ เข้าใจภาษาอังกฤษดีกว่าภาษาไทย",
          "This is an experiment. It is for short, single steps, and often misses even those. Tasks with several steps mostly fail."),
         ("ต้องมีการ์ดจอที่มีหน่วยความจำ 6 GB ขึ้นไป หรือ Mac ที่มีหน่วยความจำ 16 GB ขึ้นไป บน Mac ส่วนใหญ่น่าจะช้า ราว 5 ถึง 15 วินาทีต่อขั้น",
          "You need a graphics card with 6 GB of memory or more, or a Mac with 16 GB or more. Most Macs will be slow: we expect 5 to 15 seconds for each step.")),
        note=("ถ้าเปิด Ollama หรือ LM Studio ที่มีรุ่นดูภาพได้อยู่แล้ว คู่บินจะใช้อันนั้น ถ้าไม่มี จะโหลดมาเก็บในเครื่องนี้ ราว 3.4 GB",
              "If Ollama or LM Studio is open with a model that can see pictures, Khubin uses that. Otherwise it fetches one to this computer, about 3.4 GB."),
        main=("go", ("เตรียมให้พร้อม", "Get it ready")), other=("back", ("ย้อนกลับ", "Back"))),
    "ai_wait": Words(
        ("กำลังเชื่อมต่อ AI", "Connecting the AI"),
        main=("skip", ("ไปต่อ", "Go on")), other=("cancel", ("ยกเลิก", "Cancel"))),
    "ai_consent": Words(
        ("ก่อนที่ {ai} จะเห็นหน้าจอ", "Before {ai} sees your screen"),
        main=("agree", ("ยอมรับ", "I agree")), other=("elsewhere", ("เลือก AI อื่น", "Choose another AI"))),
    "hear": Words(                                              # only in the settings
        ("เลือกระบบฟังเสียง", "Choose the speech recognition"),
        (("ของคู่บินเองฟังไทยและอังกฤษได้ดีอยู่แล้ว เจ้าอื่นอาจเขียนคำอังกฤษและชื่อได้ถูกต้องกว่า",
          "Khubin's own is good at Thai and English. Others may write English names better."),
         ("ถ้าเลือกเจ้าอื่น เสียงของทุกประโยคที่ไมโครโฟนได้ยินจะส่งไปที่นั่น รวมถึงที่คุณคุยกับคนข้าง ๆ ยกเว้นคำสั่งสั้น ๆ อย่าง “หยุด” ซึ่งคู่บินฟังเอง",
          "If you choose another, the sound of every sentence goes there, also what you say to people beside you. Only short commands like “stop” are heard right here."))),
    "hear_first": Words(                                        # ours is not here yet, and without it nobody would hear "stop"
        ("ต้องมีของคู่บินเองก่อน", "Khubin's own comes first"),
        (("โหลดเสร็จแล้วจึงจะเลือกบริการอื่นหรือคอมพิวเตอร์ในวงแลนได้ ต้องมีอันนี้ก่อน เพราะคำว่า “หยุด” คู่บินฟังเองเสมอ",
          "Once it is here, you can choose a service or a computer in your network. It has to be here first, because Khubin always hears “stop” by itself."),)),
    "hear_other": Words(
        ("บริการอื่น หรือคอมพิวเตอร์ในวงแลน", "Another service, or a computer in your network"),
        (("ใช้ได้กับโปรแกรมและบริการที่รับเสียงแบบเดียวกับ OpenAI เช่น llama.cpp, Ollama, speaches และ LocalAI แต่ LM Studio ยังทำไม่ได้ เสียงของทุกประโยคจะส่งไปที่ที่อยู่นี้",
          "For programs and services that take sound the way OpenAI does, such as llama.cpp, Ollama, speaches and LocalAI. LM Studio cannot. The sound of every sentence goes to this address."),),
        note=("ส่วนใหญ่ฟังภาษาไทยไม่ดีไปกว่าของคู่บินเอง ถ้าเป็นบริการบนอินเทอร์เน็ต ดูก่อนว่าเก็บเสียงไปใช้ต่อหรือไม่",
              "Most of them hear Thai no better than Khubin's own. For a service on the internet, look up first whether it keeps the sound."),
        other=("back", ("ย้อนกลับ", "Back"))),
    "hear_wait": Words(
        ("กำลังลองระบบฟังเสียง", "Trying the speech recognition"), other=("cancel", ("ยกเลิก", "Cancel"))),
    "see": Words(
        ("ให้คู่บินเห็นหน้าจอ", "Let Khubin see the screen"),
        (("macOS เรียกสิ่งนี้ว่าการบันทึกหน้าจอ แต่คู่บินไม่ได้อัดวิดีโอ แค่ดูภาพระหว่างทำงานที่คุณสั่ง",
          "macOS calls this recording. Khubin records nothing: it looks at pictures while it works on something you asked for."),),
        (("กดปุ่มข้างล่าง แล้วกดเปิดการตั้งค่าในหน้าต่างของ macOS", "Press the button below, then open the settings in the window of macOS"),
         ("เปิดสวิตช์ข้าง Khubin ใน “{screen}” ถ้าไม่มี Khubin ในรายการ ให้กด + ข้างใต้แล้วเลือก และใส่รหัสผ่านของเครื่องถ้า macOS ถาม",
          "Turn on the switch beside Khubin in “{screen}”. If Khubin is not in the list, add it with the + below. Enter your password if macOS asks"),
         ("ถ้า macOS ให้เลือก “ออกแล้วเปิดใหม่” กดได้เลย คู่บินจะกลับมาที่หน้านี้", "If macOS offers to quit and reopen Khubin, do so. You come back to this page")),
        main=("allow", ("ให้เห็นหน้าจอ", "Let it see")), other=LATER),
    "see_again": Words(
        ("macOS จะถามอีกครั้ง", "macOS asks once more"),
        (("คราวนี้ถามว่าให้คู่บินดูทั้งหน้าจอโดยไม่ต้องให้คุณเลือกหน้าต่างทุกครั้งไหม กด “อนุญาต”",
          "This time it asks whether Khubin may look at the whole screen without you picking a window each time. Click “Allow”."),),
        note=("macOS จะถามแบบนี้อีกเป็นระยะ", "macOS repeats this question from time to time."),
        main=("allow", ("ถามอีกครั้ง", "Ask me again")), other=LATER),
    "show": Words(
        ("ลองถามว่าอยู่ตรงไหน", "Ask where something is"),
        (("คู่บินจะวงให้ดูบนหน้าจอ โดยไม่กดอะไรแทนคุณ", "Khubin draws a circle around it and presses nothing."),),
        request=("ปรับเสียงตรงไหน", "Where do I change the volume?"),
        main=("ask", ("ลองถาม", "Ask")), other=("skip", ("ข้าม", "Skip"))),
    "control_switch": Words(
        ("ให้คู่บินคลิกและพิมพ์แทนคุณ", "Let Khubin click and type for you"),
        (("ถ้ายังไม่อนุญาต คู่บินจะวงให้ดูว่าต้องกดตรงไหน แต่กดเองไม่ได้", "Without this Khubin can circle what to press, but not press it."),),
        (("กดปุ่มข้างล่าง แล้วกดเปิดการตั้งค่าในหน้าต่างของ macOS", "Press the button below, then open the settings in the window of macOS"),
         ("เปิดสวิตช์ข้าง Khubin ใน “{pane}” แล้วใส่รหัสผ่านของเครื่อง", "Turn on the switch beside Khubin in “{pane}” and enter your password")),
        main=("allow", ("ให้คลิกและพิมพ์ได้", "Let it click and type")), other=LATER),
    "control_273": Words(
        ("ให้คู่บินคลิกและพิมพ์แทนคุณ", "Let Khubin click and type for you"),
        (("ถ้ายังไม่อนุญาต คู่บินจะวงให้ดูว่าต้องกดตรงไหน แต่กดเองไม่ได้", "Without this Khubin can circle what to press, but not press it."),),
        (("กดปุ่มข้างล่าง การตั้งค่าจะเปิดที่ “{pane}”", "Press the button below: the settings open at “{pane}”"),
         ("กด + แล้วเลือก Khubin ในกลุ่มที่เพิ่งขอสิทธิ์ (Recently Requested) ถ้าไม่เห็น ให้หาในแอปพลิเคชัน (Applications) ถ้ามีปุ่ม “Add” ให้กดด้วย",
          "Click + and choose Khubin under “Recently Requested”, or in Applications if it is not there. If there is a button “Add”, click it"),
         ("กด “ข้ามการป้องกันระบบ” (Override System Protections) ทางซ้าย ไม่ใช่ปุ่มสี “เลือกแอป” (Choose Apps) เพราะถ้ากดปุ่มนั้น macOS จะไม่ยอมให้คู่บินคลิก",
          "Click “Override System Protections” on the left, not the coloured “Choose Apps”: with that one macOS lets no click of Khubin through"),
         ("กด OK ให้ครบห้าข้อ แล้วกดปุ่มอนุญาตสีแดงล่างซ้าย ถ้าปุ่มยังเป็นสีเทา แปลว่ายังมี OK เหลืออยู่ข้างบน จากนั้นใส่รหัสผ่านของเครื่องหรือใช้ Touch ID",
          "Click all five OKs, then the red Allow button at the bottom left. As long as that is grey, an OK further up is missing. Then your password or Touch ID")),
        note=HONEST, main=("allow", ("เปิดการตั้งค่า", "Open the settings")), other=LATER),
    "control_some": Words(
        ("ยังขาดอีกนิดเดียว", "Almost there"),
        (("คุณเลือก “เลือกแอป” (Choose Apps) ไว้ ซึ่ง macOS จะบอกว่าอนุญาตแล้ว แต่ไม่ยอมให้คลิกหรือพิมพ์จริง",
          "You picked “Choose Apps”. macOS then says that Khubin is allowed, but lets no click and no key through."),),
        (("ในรายการ “{pane}” เลือก Khubin แล้วกด −", "In the list “{pane}” select Khubin and click −"),
         ("กด + แล้วเลือก Khubin อีกครั้ง", "Click + and choose Khubin again"),
         ("คราวนี้กด “ข้ามการป้องกันระบบ” (Override System Protections)", "This time click “Override System Protections”")),
        note=HONEST, main=("allow", ("เปิดการตั้งค่า", "Open the settings")), other=LATER),
    "do": Words(
        ("คราวนี้ให้ทำให้", "Now let it do something"),
        (("ลองกด Esc สองครั้งระหว่างที่ทำก็ได้ คู่บินจะหยุดทันที", "If you like, press Esc twice while it works: it stops at once."),),
        request=("เปิดเครื่องคิดเลข แล้วคิด 15% ของ 1,290", "Open the calculator and work out 15% of 1,290"),
        main=("ask", ("ลองสั่ง", "Try it")), other=("skip", ("ข้าม", "Skip"))),
    "voice_mac": Words(
        ("พูดแทนพิมพ์", "Talk instead of typing"),
        (HERE, BESIDE),
        note=("macOS จะถาม กด “อนุญาต”", "macOS asks: click “Allow”."),
        main=("allow", ("เปิดไมโครโฟน", "Turn on the microphone")), other=TYPE),
    "voice_other": Words(
        ("พูดแทนพิมพ์", "Talk instead of typing"),
        (HERE, BESIDE),
        main=("allow", ("เปิดไมโครโฟน", "Turn on the microphone")), other=TYPE),
    "voice_wait": Words(                                        # the speech recognition is on its way
        ("พูดแทนพิมพ์", "Talk instead of typing"),
        (HERE, BESIDE),
        main=("later", ("ไปต่อ", "Go on")), other=TYPE),
    "voice_fetch": Words(                                       # it was put off
        ("พูดแทนพิมพ์", "Talk instead of typing"),
        (HERE, BESIDE,
         ("ต้องโหลดระบบฟังเสียงก่อน ราว 670 MB ทำอย่างอื่นไปด้วยได้", "The speech recognition has to be fetched first, about 670 MB. You can go on meanwhile.")),
        main=("fetch", ("โหลดเลย", "Fetch it now")), other=TYPE),
    "voice_try": Words(
        ("พูดว่า “เลื่อนลง”", "Say “scroll down”"),
        (("หรือพูดอะไรก็ได้ สิ่งที่คู่บินได้ยินจะขึ้นที่แถบด้านบน", "Or anything else. What Khubin hears appears in the bar at the top."),
         ("ปิดไมโครโฟนได้ทุกเมื่อที่แถบ หรือพูดว่า “ปิดไมค์” {quiet}", "Turn the microphone off in the bar, or say “stop listening”. {quiet}")),
        main=("skip", ("ไปต่อ", "Go on"))),
    "voice_off_mac": Words(
        ("ไมโครโฟนถูกปิดไว้", "The microphone is off"),
        (("macOS ถามแค่ครั้งเดียว ถ้าจะเปิดทีหลัง ต้องไปที่ การตั้งค่าระบบ > ความเป็นส่วนตัวและความปลอดภัย > ไมโครโฟน",
          "macOS asks only once. To change it: System Settings > Privacy & Security > Microphone."),),
        main=SETTINGS, other=TYPE),
    "voice_off_other": Words(
        ("ไมโครโฟนถูกปิดไว้", "The microphone is off"),
        (("เปิดได้ที่ การตั้งค่า > ความเป็นส่วนตัวและความปลอดภัย > ไมโครโฟน ที่ข้อสำหรับแอปเดสก์ท็อป",
          "Turn it on in Settings > Privacy & security > Microphone, at “Let desktop apps access your microphone”."),),
        main=SETTINGS, other=TYPE),
    "ready": Words(
        ("พร้อมแล้ว", "Ready"),
        (("เรียกคู่บินได้จากทุกโปรแกรมด้วยปุ่มนี้ กดอีกครั้งเพื่อซ่อน", "Call Khubin from any program with these keys. Press them again to hide it."),),
        note=("ดูหน้านี้อีกครั้ง หรือแจ้งปัญหา ได้ที่เมนู ⋮ ของแถบ", "To see these pages again, or to report a problem: the menu ⋮ of the bar."),
        main=("finish", ("เริ่มใช้งาน", "Start using Khubin"))),
    "move": Words(
        ("ย้ายคู่บินไปที่แอปพลิเคชันก่อน", "Move Khubin to Applications first"),
        (("ตอนนี้คู่บินเปิดจากที่ที่โหลดมา ถ้าเปิดแบบนี้ macOS จะลืมสิทธิ์ที่คุณให้ทุกครั้ง",
          "Khubin runs from where it was downloaded. Like this macOS forgets each time what you have allowed."),),
        (("ปิดคู่บิน", "Quit Khubin"), ("ลาก Khubin ไปใส่โฟลเดอร์แอปพลิเคชัน (Applications)", "Drag Khubin into the folder Applications"), ("เปิด Khubin จากโฟลเดอร์นั้น", "Open it from there")),
        main=("quit", ("ปิดคู่บิน", "Quit Khubin"))),
    "report": Words(
        ("แจ้งปัญหา", "Report a problem"),
        (("นี่คือทั้งหมดที่จะบอกเรา ไม่มีสิ่งที่คุณสั่ง ไม่มีชื่อไฟล์ และไม่มีภาพหน้าจอ ตอนนี้ยังไม่ได้ส่งอะไรออกไป",
          "This is all that would be told: nothing that you asked for, no names of files, no picture of your screen. Nothing has been sent yet."),),
        note=("หน้าของ GitHub จะเปิดขึ้นพร้อมข้อความนี้ เล่าว่าเกิดอะไรขึ้น อ่านอีกครั้ง แล้วกดส่งที่นั่น ต้องมีบัญชี GitHub และทุกคนอ่านได้",
              "A page of GitHub opens with this text in it. Say there what happened, read it once more, and send it. It needs a GitHub account, and everybody can read it."),
        main=("send", ("เปิดหน้าแจ้งปัญหา", "Open the page")), other=("close", ("ปิด", "Close"))),
    # ---- single sentences and names
    "paste": Words(("วางคีย์ที่นี่", "Paste the key here")),
    "copy_again": Words(("คัดลอกคีย์ทั้งหมดมาวางใหม่", "Copy all of the key once more and paste it here")),
    "connect": Words(("เชื่อมต่อ", "Connect")),
    "agree": Words(("ยอมรับและเชื่อมต่อ", "Agree and connect")),
    "privacy": Words(("ข้อมูลไปไหนบ้าง", "What leaves your computer")),
    "recipe": Words(("วิธีตั้งคอมพิวเตอร์ของคุณเอง", "How to set up a computer of your own")),
    "more_ways": Words(("วิธีอื่น", "More ways")),
    "some_ai": Words(("AI ที่คุณเลือก", "the AI that you choose")),
    "watch": Words(("ดูที่หน้าจอ", "Watch your screen")),
    "next": Words(("ไปต่อ", "Go on")),
    "not_worked": Words(("ครั้งนี้ไม่สำเร็จ ลองอีกครั้ง หรือข้ามไปก่อน", "It did not work this time. Try again, or skip this.")),
    "fetching_ai": Words(("กำลังเตรียม {ai}", "Getting {ai} ready")),
    "connected": Words(("เชื่อมต่อไว้แล้ว", "Connected already")),
    "choose_model": Words(("เลือกรุ่นที่จะใช้", "Choose one of its models")),
    "own_model": Words(("โหลดมาใหม่ ราว 3.4 GB", "Fetch one, about 3.4 GB")),
    "running": Words(("{model} ใน {program}", "{model} in {program}")),
    "running_here": Words(("เปิดอยู่ในเครื่องนี้แล้ว กดเพื่อใช้", "Running on this computer already: one click")),
    "trying_ears": Words(("กำลังให้ลองฟังประโยคทดสอบ", "It is listening to a test sentence")),
    "some_service": Words(("บริการที่คุณเลือก", "the service that you have chosen")),
    "goes_off": Words(("ถ้าเงียบไป {time} จะปิดเอง", "After {time} of silence it goes off by itself.")),
    "stays_on": Words(("ไม่อย่างนั้นจะฟังต่อไปเรื่อย ๆ", "Until then it stays on.")),
    "no_browser": Words(("เบราว์เซอร์ไม่เปิด?", "No browser?")),
    "no_browser_how": Words(("เปิดที่อยู่นี้ในเบราว์เซอร์เครื่องไหนก็ได้ ถ้าใช้เครื่องอื่น หน้าสุดท้ายจะโหลดไม่ขึ้น ให้คัดลอกที่อยู่ของหน้านั้นมาวางข้างล่าง",
                             "Open this address in a browser, on any device. On another one the last page will not load: copy its address and paste it below.")),
    "paste_address": Words(("วางที่อยู่ที่ขึ้นต้นด้วย http://127.0.0.1", "Paste the address that begins with http://127.0.0.1")),
    "start_over": Words(("เริ่มใหม่", "Start over")),
    "wrong_address": Words(("ที่อยู่นี้ไม่ใช่ของการเข้าสู่ระบบครั้งนี้ คัดลอกทั้งบรรทัดจากช่องที่อยู่ของเบราว์เซอร์", "This address does not belong to this sign-in. Copy the whole line from the address bar of the browser.")),
    "collecting": Words(("กำลังรวบรวม", "Collecting")),
    "copy": Words(("คัดลอก", "Copy")),
    "fetching_ears": Words(("กำลังโหลดระบบฟังเสียง ไปต่อได้เลย เสร็จแล้วจะบอก", "Fetching the speech recognition. Go on, Khubin tells you when it is there.")),
    "no_ears": Words(("โหลดระบบฟังเสียงไม่สำเร็จ คู่บินจะลองใหม่เอง ตอนนี้พิมพ์สั่งได้", "The speech recognition could not be fetched. Khubin tries again by itself; typing works.")),
    "no_ears_network": Words(("ต่ออินเทอร์เน็ตเพื่อโหลดระบบฟังเสียงไม่ได้ คู่บินจะลองใหม่เอง ตอนนี้พิมพ์สั่งได้", "No connection to fetch the speech recognition. Khubin tries again by itself; typing works.")),
    "no_ears_no_room": Words(("พื้นที่ดิสก์ไม่พอสำหรับระบบฟังเสียง ต้องว่างราว 1 GB ลบบางอย่าง แล้วคู่บินจะลองใหม่เอง", "The disk is too full for the speech recognition: it needs about 1 GB. Free some, and Khubin tries again by itself.")),
    "has_ai": Words(("เชื่อมต่อ AI แล้ว", "Connected to the AI")),
    "has_screen": Words(("เห็นหน้าจอ", "Sees the screen")),
    "has_control": Words(("คลิกและพิมพ์ได้", "Clicks and types")),
    "has_voice": Words(("ฟังเสียง", "Listens")),
    "has_no_ai": Words(("ยังไม่ได้เชื่อมต่อ AI ตอนนี้ทำได้แค่คำสั่งง่าย ๆ เช่น “เลื่อนลง”", "Not connected to an AI yet: for now only plain commands work, such as “scroll down”")),
    "has_no_screen": Words(("ยังไม่เห็นหน้าจอ", "Does not see the screen yet")),
    "has_no_control": Words(("ยังคลิกและพิมพ์ไม่ได้", "Does not click and type yet")),
    "has_no_voice": Words(("ยังไม่ฟังเสียง", "Does not listen yet")),
    "has_voice_soon": Words(("ฟังเสียงได้เมื่อโหลดเสร็จ", "Listens as soon as that has been fetched")),
    "pane_screen": Words(("การบันทึกหน้าจอและเสียงระบบ", "Screen & System Audio Recording")),
    "pane_273": Words(("การข้ามการป้องกันระบบและแอป", "System & App Protection Override")),
    "pane_27": Words(("การควบคุมอุปกรณ์และการเข้าถึงข้อมูล", "Device Control and Data Access")),
    "pane_26": Words(("การช่วยการเข้าถึง", "Accessibility")),
}

# The ways of the public version, in the order in which most people should try them. Prices, limits and what each company keeps are of
# 26 December 2026; PRIVACY.md says the same, with the sources. Whoever adds a way adds it there too.
WAYS: tuple[Way, ...] = (
    Way("chatgpt", ("เข้าสู่ระบบด้วย ChatGPT", "Sign in with ChatGPT"),
        ("สำหรับคนที่จ่าย Plus หรือ Pro อยู่แล้ว ไม่เสียเพิ่ม บัญชีฟรีใช้ไม่ได้ ภาพหน้าจอส่งไปที่ OpenAI",
         "Only with a paid Plus or Pro plan, at no extra cost. Pictures go to OpenAI."), best=True),
    Way("gemini", ("ลองฟรีด้วย Google Gemini", "Try it free with Google Gemini"),
        ("ใช้คีย์ฟรี ไม่ต้องใส่บัตร ช้ากว่า จำกัดต่อวัน และ Google นำภาพหน้าจอไปใช้ได้", "Free key, no card. Slower, limited, and Google may use your screen pictures."),
        who="Google Gemini", page="https://aistudio.google.com/apikey", agree=True,
        steps=(("เปิดหน้าสร้างคีย์ แล้วล็อกอินด้วยบัญชี Google ของคนอายุ 18 ปีขึ้นไป (ในยุโรปต้องใช้คีย์แบบจ่ายเงิน)",
                "Open the page for keys and sign in with the Google account of somebody who is 18 or older (in Europe, use a key that pays)"),
               ("กด “Create API key” แล้วคัดลอกคีย์ทั้งหมด", "Click “Create API key” and copy all of the key"),
               ("กลับมาวางในช่องข้างล่าง", "Come back and paste it below")),
        note=("คีย์ฟรี: Google นำภาพหน้าจอและคำสั่งของคุณไปพัฒนาบริการของ Google และพนักงานอาจเปิดดู ถ้ามีเรื่องส่วนตัวหรืองานลูกค้าบนจอ ให้ใช้คีย์แบบจ่ายเงิน",
              "Free key: Google uses the pictures of your screen and your words to improve its products, and people there may look at them. For "
              "anything private, or for work, use a key that pays.")),
    Way("claude", ("ใช้คีย์ของ Claude", "Use a Claude key"),
        ("ราว 1 ถึง 2 บาทต่องาน เติมเงินก่อน เริ่มที่ 5 ดอลลาร์ (ราว 170 บาท) ภาพส่งไปที่ Anthropic",
         "About 5 US cents a request, from 5 dollars in advance. Pictures go to Anthropic."),
        who="Claude", page="https://platform.claude.com/keys/api-keys",
        steps=(("เปิดหน้าสร้างคีย์ แล้วสมัครหรือล็อกอิน", "Open the page for keys, and sign up or sign in"),
               ("เติมเครดิตในหน้า Billing เริ่มที่ 5 ดอลลาร์ และไม่ต้องเปิดเติมเงินอัตโนมัติ แพ็กเกจ Claude Pro ใช้แทนไม่ได้ ส่วน Max, Ultra และ Team มีเครดิตให้ใน claude.ai > Settings > Billing",
                "Buy credit under Billing, from 5 dollars, and leave automatic refilling off. Claude Pro does not pay for a key. Max, Ultra and Team include credit: claude.ai > Settings > Billing"),
               ("กด “Create key” เลือก workspace “Default” ไม่ใช่ “Organization” แล้วคัดลอกคีย์ ซึ่งแสดงแค่ครั้งเดียว",
                "Click “Create key”, choose the workspace “Default”, not “Organization”, and copy the key: it is shown only once"),
               ("กลับมาวางในช่องข้างล่าง", "Come back and paste it below")),
        agree=True,
        note=("ราว 1 ถึง 2 บาทต่องาน จ่ายตรงกับ Anthropic ซึ่งเก็บภาพหน้าจอที่ส่งไปอย่างน้อย 30 วัน และไม่นำไปฝึก AI ถ้าคุณไม่อนุญาต",
              "About 4 to 5 US cents a request, paid to Anthropic. It keeps the pictures of your screen for at least 30 days, and does not train its AI with them unless you allow it.")),
    Way("openai", ("ใช้คีย์ของ OpenAI", "Use an OpenAI key"),
        ("ราว 1 บาทต่องาน เติมเงินก่อน เริ่มที่ 5 ดอลลาร์ (ราว 170 บาท) ภาพส่งไปที่ OpenAI",
         "About 1 to 3 US cents a request, from 5 dollars in advance. Pictures go to OpenAI."), more=True,
        who="OpenAI", page="https://platform.openai.com/api-keys",
        steps=(("เปิดหน้าสร้างคีย์ แล้วล็อกอิน ถ้าจ่าย ChatGPT Plus หรือ Pro อยู่แล้ว ไม่ต้องใช้คีย์ ย้อนกลับไปเลือก “เข้าสู่ระบบด้วย ChatGPT”", "Open the page for keys and sign in. If you pay for ChatGPT Plus or Pro, you need no key: go back and choose “Sign in with ChatGPT”"),
               ("เติมเครดิตในหน้า Billing เริ่มที่ 5 ดอลลาร์ และปิด “auto-reload”", "Buy credit under Billing, from 5 dollars, and switch “auto-reload” off"),
               ("กด “Create new secret key” แล้วคัดลอกคีย์ ซึ่งแสดงแค่ครั้งเดียว", "Click “Create new secret key” and copy the key: it is shown only once"),
               ("กลับมาวางในช่องข้างล่าง", "Come back and paste it below")),
        note=("OpenAI ไม่นำภาพไปฝึก AI แต่เก็บได้ถึง 30 วันเพื่อตรวจการใช้งานผิดกฎ", "OpenAI does not train its AI with them, but may keep them for up to 30 days to look for abuse.")),
    Way("local", ("ใช้ AI ในเครื่องนี้", "Use an AI on this computer"),
        ("แบบทดลอง ฟรี ไม่มีภาพออกจากเครื่อง แต่ต้องใช้เครื่องแรง และทำได้แค่งานสั้น ๆ", "An experiment. Free and private, but only short steps, on a strong computer."), more=True, asks=True),
    Way("other", ("บริการอื่น", "Another service"),
        ("สำหรับคนที่มีที่อยู่ คีย์ และชื่อรุ่นอยู่แล้ว เช่น OpenRouter", "For people who already have its address, a key and the name of a model, for example OpenRouter."), more=True,
        fields=(("address", ("ที่อยู่ เช่น https://openrouter.ai/api/v1", "Address, for example https://openrouter.ai/api/v1")),
                ("key", ("คีย์ (เว้นว่างได้ถ้าไม่ต้องใช้)", "Key (leave it empty if none is needed)")),
                ("model", ("ชื่อรุ่น (เว้นว่างเพื่อเลือกจากรายการ)", "Name of the model (leave it empty to choose from a list)")))),
)

# Who can turn speech into words, for the settings. Ours always listens too, and hears "stop" for itself. Prices and what each of them keeps are of 28 December
# 2026; PRIVACY.md says the same, with the sources. That MAI-Transcribe is better at Thai with English in it, and worse at Isan, is what
# https://thai-asr-leaderboard.visai.ai has measured; of OpenAI's gpt-transcribe nobody has published a figure for Thai.
OURS: Pair = ("ฟรี ไม่มีเสียงออกจากเครื่องนี้ และไม่ต้องใช้อินเทอร์เน็ต", "Free. No sound leaves this computer, and it needs no internet.")
HEARERS: tuple[Way, ...] = (
    Way(OWN, ("ของคู่บินเอง", "Khubin's own"), OURS, once=OURS, best=True),
    Way("openrouter", ("OpenRouter", "OpenRouter"),
        ("ฟังไทยปนอังกฤษแม่นกว่า แต่ฟังอีสานแย่กว่า ราว 4 ถึง 20 บาทต่อ 1,000 ประโยค เติมเงินก่อน เริ่มที่ 5 ดอลลาร์ (ราว 190 บาท) เสียงส่งไปที่ OpenRouter และ Microsoft",
         "Better at Thai mixed with English, worse at Isan. About 10 to 60 US cents for 1,000 sentences, from 5 dollars in advance. Your voice goes to OpenRouter and Microsoft."),
        once=("มีคีย์อยู่แล้ว กดเพื่อใช้ได้เลย ฟังไทยปนอังกฤษแม่นกว่า แต่ฟังอีสานแย่กว่า ราว 4 ถึง 20 บาทต่อ 1,000 ประโยค เสียงส่งไปที่ OpenRouter และ Microsoft",
              "The key is here already: one click. Better at Thai mixed with English, worse at Isan. About 10 to 60 US cents for 1,000 sentences. Your voice goes to OpenRouter and Microsoft."),
        who="OpenRouter", page="https://openrouter.ai/settings/keys",
        steps=(("เปิดหน้าสร้างคีย์ แล้วสมัครหรือล็อกอิน", "Open the page for keys, and sign up or sign in"),
               ("เติมเครดิตในหน้า Credits ด้วยปุ่ม “Add Credits” เริ่มที่ 5 ดอลลาร์ รวมค่าธรรมเนียมแล้วราว 190 บาท และไม่ต้องเปิดเติมเงินอัตโนมัติ",
                "Buy credit under Credits with “Add Credits”, from 5 dollars plus a fee of 80 cents, and leave automatic refilling off"),
               ("กด “Create API Key” ตั้งชื่อ แล้วคัดลอกคีย์ ซึ่งแสดงแค่ครั้งเดียว", "Click “Create API Key”, give it a name, and copy the key: it is shown only once"),
               ("กลับมาวางในช่องข้างล่าง", "Come back and paste it below")),
        note=("OpenRouter ไม่เก็บเสียง และส่งต่อเฉพาะบริษัทที่ไม่เก็บและไม่นำไปฝึก AI", "OpenRouter does not keep the sound, and passes it only to companies that neither keep it nor train AI with it.")),
    Way("openai", ("OpenAI", "OpenAI"),
        ("ราว 10 บาทต่อ 1,000 ประโยค เติมเงินก่อน เริ่มที่ 5 ดอลลาร์ (ราว 170 บาท) เสียงส่งไปที่ OpenAI ยังไม่มีใครวัดว่าฟังไทยดีแค่ไหน",
         "About 30 US cents for 1,000 sentences, from 5 dollars in advance. Your voice goes to OpenAI. Nobody has measured yet how well it hears Thai."),
        once=("มีคีย์อยู่แล้ว กดเพื่อใช้ได้เลย ราว 10 บาทต่อ 1,000 ประโยค เสียงส่งไปที่ OpenAI ยังไม่มีใครวัดว่าฟังไทยดีแค่ไหน",
              "The key is here already: one click. About 30 US cents for 1,000 sentences. Your voice goes to OpenAI. Nobody has measured yet how well it hears Thai."),
        who="OpenAI", page="https://platform.openai.com/api-keys",
        steps=(("เปิดหน้าสร้างคีย์ แล้วล็อกอิน แพ็กเกจ ChatGPT Plus หรือ Pro ใช้แทนไม่ได้", "Open the page for keys and sign in. ChatGPT Plus or Pro does not pay for this"),
               ("เติมเครดิตในหน้า Billing เริ่มที่ 5 ดอลลาร์ และปิด “auto-reload”", "Buy credit under Billing, from 5 dollars, and switch “auto-reload” off"),
               ("กด “Create new secret key” แล้วคัดลอกคีย์ ซึ่งแสดงแค่ครั้งเดียว", "Click “Create new secret key” and copy the key: it is shown only once"),
               ("กลับมาวางในช่องข้างล่าง", "Come back and paste it below")),
        note=("OpenAI ไม่เก็บเสียงที่ส่งไปแปลงเป็นข้อความ และไม่นำไปฝึก AI", "OpenAI does not keep sound that is sent to be turned into text, and does not train its AI with it.")),
    Way("other", ("บริการอื่น หรือคอมพิวเตอร์ในวงแลน", "Another service, or a computer in your network"),
        ("มีที่อยู่ก็ใช้ได้ เช่น คอมพิวเตอร์อีกเครื่องที่บ้านหรือที่ทำงาน", "All it needs is an address, for example of a computer at home or at work."),
        once=("มีที่อยู่ไว้แล้ว กดเพื่อใช้ได้เลย", "Its address is here already: one click."),
        fields=(("address", ("ที่อยู่ เช่น 192.168.1.20:8080 หรือ https://…/v1", "Address, like 192.168.1.20:8080 or https://…/v1")),
                ("key", ("คีย์ (เว้นว่างได้ถ้าไม่ต้องใช้ หรือ AI ใช้คีย์นี้อยู่แล้ว)", "Key (empty if none is needed, or your AI uses it already)")),
                ("model", ("ชื่อรุ่น (เว้นว่างเพื่อเลือกจากรายการ)", "Name of the model (leave it empty to choose from a list)")))),
)
