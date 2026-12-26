"""The words that brain_api.py brings along: "code.reason" as in ApiError; "_sub" says what to do about it. Where a reason has no
sentence of its own, the one of its code in texts.py is right."""
from __future__ import annotations

WORDS: dict[str, tuple[str, str]] = {
    "bad_key.key": ("คีย์ Claude นี้ใช้ไม่ได้", "This Claude key does not work"),
    "bad_key.key_sub": ("คีย์อาจหมดอายุหรือถูกลบไปแล้ว สร้างคีย์ใหม่แล้ววางในการตั้งค่า", "It may have expired or been deleted. Create a new one and paste it in Settings"),
    "bad_key.not_allowed": ("คีย์นี้ไม่มีสิทธิ์ใช้ Claude", "This key is not allowed to talk to Claude"),
    "bad_key.not_allowed_sub": ("ใน Claude Console ให้สร้างคีย์ที่ผูกกับชื่อของคุณเอง", "In the Claude Console, create a key that is linked to yourself"),
    "bad_key.workspace": ("คีย์นี้ไม่ได้ผูกกับ workspace", "This key belongs to no workspace"),
    "bad_key.workspace_sub": ("สร้างคีย์ใหม่ แล้วเลือก Scope เป็น workspace ไม่ใช่ Organization", "Create a new one, and choose a workspace as its scope instead of “Organization”"),
    "bad_key.on_hold": ("Anthropic ระงับบัญชีนี้อยู่", "Anthropic has put this account on hold"),
    "bad_key.on_hold_sub": ("ดูรายละเอียดใน Claude Console", "The Claude Console tells you more"),
    "limit.credit": ("เครดิต Claude หมดแล้ว", "Your Claude credit is used up"),
    "limit.credit_sub": ("เติมเครดิตที่ platform.claude.com › Billing แล้วกด “ลองใหม่”", "Buy some at platform.claude.com › Billing, then press “Try again”"),
    "limit.budget": ("ใช้ครบงบเดือนนี้ที่คุณตั้งไว้แล้ว", "The budget you have set for this month is used up"),
    "limit.budget_sub": ("เพิ่มงบได้ในการตั้งค่า › Claude", "You can raise it in Settings › Claude"),
    "limit.budget_near": ("ใกล้ครบงบเดือนนี้ที่คุณตั้งไว้แล้ว", "Close to the budget you have set for this month"),
    "limit.own_limit": ("ใช้ครบวงเงินที่ตั้งไว้ใน Claude Console แล้ว", "The spend limit set in the Claude Console is reached"),
    "limit.spend_cap": ("บัญชีนี้ใช้ครบวงเงินของเดือนนี้แล้ว", "This account has reached its limit for this month"),
    "limit.rate": ("ถามถี่เกินที่บัญชีนี้ทำได้", "That was faster than this account may ask"),
    "network.blocked": ("มีบางอย่างกั้นระหว่างเครื่องนี้กับ Claude", "Something blocks the way from this computer to Claude"),
    "network.blocked_sub": ("อาจเป็นเครือข่ายบริษัท โปรแกรมป้องกันไวรัส หรือประเทศที่ Claude ยังไม่เปิดให้ใช้ ลองเครือข่ายอื่น", "A company network, an antivirus program, or a country where Claude is not offered. Try another network"),
    "network.certificate": ("เชื่อมต่อ Claude แบบปลอดภัยไม่ได้", "No secure connection to Claude"),
    "network.certificate_sub": ("ดูว่าวันที่และเวลาของเครื่องถูกต้อง และลงชื่อเข้าใช้ Wi-Fi แล้ว", "Check this computer's date and time, and whether the Wi-Fi wants you to sign in first"),
    "network.silent": ("Claude ยังไม่ตอบ ลองใหม่อีกครั้ง", "Claude does not answer. Please try again"),
    "network.broken_off": ("การเชื่อมต่อหลุด ลองใหม่อีกครั้ง", "The connection was lost. Please try again"),
    "unknown.cut_off": ("คำตอบยาวเกินไปจนถูกตัด ลองใหม่อีกครั้ง", "The answer was too long and was cut off. Please try again"),
    "unknown.model": ("บัญชีนี้ใช้โมเดลที่เลือกไม่ได้", "This account cannot use the chosen model"),
    "unknown.model_sub": ("เลือกโหมด AI อื่นในการตั้งค่า", "Choose another AI mode in Settings"),
    "unknown.retention": ("บัญชีนี้ใช้ Opus 5.6 ไม่ได้ เพราะตั้งไว้ไม่ให้เก็บข้อมูล", "This account cannot use Opus 5.6, because it is set to keep no data"),
    "unknown.retention_sub": ("เลือกโหมดประหยัดในการตั้งค่า", "Choose the light mode in Settings"),
    # while a key is being pasted
    "key.admin": ("นี่คือ Admin key ซึ่งคุยกับ Claude ไม่ได้ ใช้ API key ธรรมดา", "This is an Admin key, which cannot talk to Claude. An ordinary API key is needed"),
    "key.subscription": ("นี่คือรหัสล็อกอินของ Claude Code โปรแกรมอื่นนำมาใช้ไม่ได้ ต้องใช้ API key", "This is a sign-in of Claude Code, which other programs must not use. An API key is needed"),
    "key.no_key": ("ข้อความนี้ไม่ใช่คีย์ Claude คีย์จะขึ้นต้นด้วย sk-ant-", "This is no Claude key. One begins with sk-ant-"),
    "key.short": ("คีย์นี้ไม่ครบ Claude Console แสดงคีย์เต็มเพียงครั้งเดียว ให้สร้างใหม่", "A part of this key is missing. The Console shows it in full only once: create a new one"),
    "key.not_saved": ("ใช้ได้แล้ว แต่บันทึกคีย์ไม่ได้ ดูว่าดิสก์เต็มหรือไม่", "It works, but could not be saved. Is the disk full?"),
    "key.good": ("ใช้ได้แล้ว", "It works"),
    "key.slow_account": ("บัญชีใหม่ยังใช้ได้ราว {0} ภาพต่อนาที Anthropic จะเพิ่มให้เองเมื่อใช้ไปสักพัก", "A new account may look at the screen about {0} times a minute. Anthropic raises that by itself after a while"),
    # money
    "spent": ("ค่า Claude โดยประมาณ: วันนี้ ${0:.2f} · เดือนนี้ ${1:.2f}", "Claude has cost about: today ${0:.2f} · this month ${1:.2f}"),
    "spent_note": ("ยอดจริงดูได้ที่ platform.claude.com › Cost", "The exact sum stands at platform.claude.com › Cost"),
    "spent_unknown": ("คู่บินรุ่นนี้ไม่รู้ราคาของโมเดลที่ใช้อยู่ ตัวเลขนี้เป็นการเดา ดูยอดจริงที่ platform.claude.com › Cost",
                      "This version of Khubin does not know what the present model costs, so this is a guess. See platform.claude.com › Cost"),
}

