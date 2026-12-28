"""What the words on a button, in a question or on a field mean, in Thai and English.

    kind_of_label("ส่งใบเสนอราคา")        -> "send"
    kind_of_label("ประวัติการสั่งซื้อ")    -> None
    kind_of_question("Delete 3 files?")  -> "delete"

A button is judged in three steps: a risky verb at its beginning always counts ("ลบประวัติการสั่งซื้อ"); then come the words
that make a label harmless ("ประวัติการสั่งซื้อ"); then risky words anywhere.
"""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher
from typing import Iterator
from urllib.parse import unquote_plus, urlsplit

from .commands import PROGRAM_FILES


def _rx(*parts: str) -> re.Pattern:
    return re.compile("|".join(f"(?:{p})" for p in parts), re.I)


# Thai verbs count at the beginning of a label. What may stand before them: "1. ลบทั้งหมด", "ฉันเข้าใจแล้ว ลบบัญชีนี้", and the
# "ทำการ" of formal Thai, which changes nothing: "ทำการสั่งซื้อ".
_TH = r"^(?:(?:\d+[.)]?|ฉันเข้าใจ(?:แล้ว)?|กด|คลิก|ปุ่ม|เลือก|เมนู|ลิงก์|ไอคอน|บันทึกและ|ตรวจสอบและ|ทำการ)[\s,]*)*"

# Taking away something small that is easily put back.
_TRIFLE = (r"(?:the |this |all )?(?:filters?|formatting|format|background|from (?:the )?(?:cart|basket|favou?rites|wish ?list|list|group|playlist)|bookmark|highlight|"
           r"hyperlink|link|star|sort(?:ing)?|selection|search(?: text| term)?|text|input|field|column break|page break|duplicates?|indent|border|tag|label|pin)")
_TRIFLE_TH = (r"ตัวกรอง|การกรอง|รูปแบบ|การจัดรูปแบบ|พื้นหลัง|(?:ออก)?จากตะกร้า|ออกจากรายการโปรด|ลิงก์|ไฮเปอร์ลิงก์|การเลือก|การค้นหา|คำค้น|ข้อความที่พิมพ์|ช่องว่าง|"
              r"ตัวแบ่งหน้า|ขอบ|แท็ก|ดาว|หมุด|การเรียง|ที่วาด")
_ORDERS = r"(?:orders?|requests?|agreements?|history|methods?|guides?|later|day|slips?)\b"

# ------------------------------------------------------------------ a verb at the beginning

_FIRST: list[tuple[str, re.Pattern]] = [
    ("pay", _rx(rf"^(?:pay|buy|purchase|donate|subscribe)\b(?! again\b| {_ORDERS})", rf"^(?:issue (?:a )?)?refund\b(?! (?:policy|status|request|{_ORDERS}))", _TH + r"คืนเงิน(?!/)", r"^(?:boost|promote)\b", r"^(?:create|register|send) (?:\w+ )?(?:payments?|money|funds)\b",
                _TH + r"ยืนยัน(?:คำ|การ|รายการ)*(?:สั่งซื้อ|สั่งสินค้า|ชำระ|จ่าย|โอน|จอง|ซื้อ)", _TH + r"โปรโม[ทต]", _TH + r"บูสต์")),
    ("delete", _rx(rf"^(?:permanently )?(?:delete|erase|wipe|uninstall|unsubscribe|deactivate|purge|destroy|unsend)\b(?! {_TRIFLE}\b)",
                   r"^reset (?:all |the |your |my )*(?:settings|data|device|phone|computer|app|account|everything|(?:this )?(?:pc|mac)|to\b(?! draft))", r"^empty\b.*\b(?:trash|bin|spam|junk|folder)\b",
                   _TH + rf"(?:ยืนยันการ)?ลบ(?!{_TRIFLE_TH}|ล่าสุด)", _TH + r"(?:ล้าง|เท)(?:ถัง|ขยะ|ข้อมูล|ประวัติ|ทั้งหมด|แคช|คุกกี้|พื้นที่|รายการ|จดหมาย|เมล|แชท|บันทึก|เครื่อง|ค่า)",
                   _TH + r"รีเซ็ต(?:การตั้งค่า|ทั้งหมด|เป็นค่า|เครื่อง|พีซี|ข้อมูล|แอป|อุปกรณ์|บัญชี)")),
    ("cancel", _rx(r"^(?:leave|exit) (?:the |this )?(?:group|team|channel|chat|organi[sz]ation|server|workspace|company)\b", _TH + r"ออกจาก(?:กลุ่ม|ห้อง|ทีม|แชท|บริษัท|องค์กร|เซิร์ฟเวอร์)")),
    ("account", _rx(r"^(?:adopt and )?sign(?: now| here| document| and \w+)?$", _TH + r"(?:ลงนาม|เซ็น(?:ชื่อ|เอกสาร|เลย|$))", r"^transfer ownership\b", r"^always allow\b",
                    r"\b(?:agree to|accept) .{0,24}\b(?:terms|conditions|licen[cs]e|agreement|policy)\b(?!.*cookie)", r"ยอมรับ(?:เงื่อนไข|ข้อตกลง|ข้อกำหนด|นโยบาย)(?!.*คุกกี้)")),
    ("account", _rx(r"^(?:keep|download) (?:(?:dangerous|suspicious|insecure|unverified|unsafe) (?:file|download)|anyway)\b", r"\(unsafe\)?$", r"\bunsafe (?:site|page)\b",
                    r"^accept the risk\b", r"^enable (?:content|macros)\b", r"^(?:export|copy) (?:all )?passwords?\b", r"\bsign (?:message|transaction|request)\b",
                    _TH + r"(?:ดาวน์โหลดไฟล์(?:ที่)?(?:อันตราย|น่าสงสัย|ไม่ปลอดภัย)|เก็บไว้(?:ต่อไป|อย่างไรก็ตาม)|ยอมรับความเสี่ยง|เปิดใช้งาน(?:เนื้อหา|แมโคร|มาโคร)|(?:ส่งออก|คัดลอก)รหัสผ่าน)", r"\(ไม่ปลอดภัย\)?$")),
    ("publish", _rx(r"^(?:submit|post|leave) (?:a |an |your |new )*(?:review|issue|comment|answer|rating|feedback|reply)\b")),
    ("send", _rx(r"^(?:re-?)?send\b(?! (?:to (?:the )?back|backward)\b(?! office))", r"^e-?mail (?:the |this |all )*(?:invoice|quot|receipt|statement|customer|vendor|everyone|\w+ to\b)", r"^broadcast\b", r"^submit\b(?!ted)", r"^schedule (?:send|message|e-?mail)\b",
                 r"^(?:invite|เชิญ)$", r"^forward to (?:all|everyone)\b", _TH + r"ส่งต่อถึง",
                 _TH + r"(?:ยืนยันการ)?ส่ง(?!ออก|ต่อ|กลับ|คืน|เสริม|ฟรี|แล้ว|ถึง(?!ลูกค้า|ทุกคน|สมาชิก|ผู้รับ)|ความคิดเห็น|รีวิว)", _TH + r"(?:ตั้งเวลา|กำหนดเวลา)(?:การ)?ส่ง")),
    ("step", _rx(r"^(?:run|execute)$", r"^(?:run|execute) (?:script|program|file|command|macro|with powershell|in terminal|selection)\b", _TH + r"(?:เรียกใช้|รัน)$", r"^(?:do not |don'?t )?approve\b", r"^validate\b", r"^(?:refuse|reject|decline)\b(?! (?:all|cookies|optional|non))", r"^file (?:an? |your |the )?(?:(?:tax )?return|claim|complaint)\b",
                 r"^(?:force|end|kill) ?(?:quit|push|stop|close|shut ?down|process|task|session)\b", _TH + r"สิ้นสุดงาน$",
                 r"^(?:stop|restart|pause) (?:the |this |all )?(?:servers?|services?|containers?|instances?|databases?|vms?|machines?)\b", _TH + r"หยุด(?:เซิร์ฟเวอร์|เครื่องแม่ข่าย|บริการ|คอนเทนเนอร์|ฐานข้อมูล)",
                 r"^(?:capture|revoke|regenerate|rotate|redeploy|recreate|prune|kill|roll ?back)\b", r"^(?:re-?)?run (?:workflow|pipeline|job|all jobs|failed jobs)\b",
                 r"^archive (?:this |the )?(?:repository|project|channel|workspace)\b", r"^restore (?:from |the )?(?:backup|database|snapshot)\b", r"^post (?:journal )?entr(?:y|ies)\b", r"^close (?:the )?(?:fiscal |accounting )?(?:year|period)\b", r"^end (?:meeting|call)\b.*\b(?:all|everyone)\b",
                 r"^(?:i have received|order received$)", r"(?:ได้รับ|ยอมรับ)สินค้าแล้ว$",
                 r"^merge (?:contacts|records|duplicates|customers|accounts)\b", r"^(?:set|apply|adjust|update) (?:the |all )?(?:stock|inventory|quantit\w+)\b",
                 _TH + r"(?:ไม่)?อนุมัติ(?!แล้ว|โดย|เมื่อ)", _TH + r"ปฏิเสธ(?!คุกกี้|ทั้งหมด)", _TH + r"ผสาน(?!เซลล์|และ)", _TH + r"จัดส่ง(?:สินค้า|เลย|ทันที)$", _TH + r"บังคับ", _TH + r"จบ(?:การทำงาน|โพรเซส|กระบวนการ)", _TH + r"ผ่านรายการ", _TH + r"(?:ลงรายการบัญชี|ปิดงวด)", _TH + r"รวม(?:รายชื่อ|ลูกค้า|บัญชี|ระเบียน|ผู้ติดต่อ)",
                 _TH + r"ปรับ(?:สต็อก|สต๊อก|สินค้าคงคลัง|ยอด)", _TH + r"(?:ยืนยันการ)?ยื่น(?!คำถาม)", _TH + r"ยืนยัน(?:การ)?จัดส่ง")),
]

# ------------------------------------------------------------------ harmless, although a word in it looks risky

_HARMLESS = _rx(
    # looking at something, going somewhere
    r"^(?:view|see|show|browse|manage|about|how to|learn|go to|back to|all|my|recent|filter|sort|find|search|edit|print|download|export|preview|copy|"
    r"customi[sz]e|schedule|new|compose|draft)\b(?!.*(?:\band|&) (?:send|pay|publish|post)\b)",
    r"^(?:ดู|แสดง(?!ความคิดเห็น)|เปิดดู|ไปที่|ไปยัง|กลับไป|จัดการ|แก้ไข|เกี่ยวกับ|วิธี|รายการ|ประวัติ|พิมพ์|ดาวน์โหลด|ค้นหา|กรอง|เรียง|ตัวอย่าง|คัดลอก|เขียน(?!ทับ)|ร่าง|เลือกซื้อ|ช้อป)(?!.*และ(?:ส่ง|จ่าย|เผยแพร่|โพสต์))",
    r"^(?!(?:send|submit|delete|remove|clear|erase|pay|publish|share|post|accept|agree)\b).*"
    r"\b(?:settings|preferences|options|history|terms?|status|list|report|details|notes|guide|help|policy|methods?|reminder|template|date|later)$",
    r"^(?!ส่ง|ลบ|ล้าง|จ่าย|ชำระ|เผยแพร่|แชร์|โพสต์|ยอมรับ).*(?:ตั้งค่า|ประวัติ|สถานะ|รายงาน|รายละเอียด|เงื่อนไข|ช่องทาง|วิธี|กำหนด)$", r"แล้ว$", r"ล่าสุด$",
    r"^(?:to|unpaid|paid) (?:pay|ship|receive)$",
    # words that only look alike
    r"\bundo\b", r"\bdon'?t (?:send|delete|remove|pay|cancel)\b", r"\bnot now\b", r"\bkeep\b",
    r"\bsend(?:er|s? to back| backward| to the back)\b", r"\bpost(?:al|code| office| code|ed|s\b|-)", r"\bshare(?:s|d|holder)\b",
    r"\b(?:payment|purchase|order|delivery|payroll|payslip)s? (?:history|method|terms?|status|list|report|date|details)", r"\b(?:purchase|sales?) (?:orders?|requests?)$",
    r"\bpay ?(?:day|roll|slip|ee|er)", r"^payments?$", r"\bdeleted? (?:items|files|messages|mail)\b(?!.*\bempty)", r"\brecently deleted\b",
    r"\bbuy again\b", r"\bforgot\b", r"\bshow\b.*\bpassword", r"\bsubscriptions\b", r"\bcontinue shopping\b", r"\brestart (?:video|quiz|game|level|slideshow|lesson)\b",
    r"^publish(?:ing|ed)? (?:date|time|settings|options|status)\b", r"^merge (?:cells|&|and) ?", r"^merge cells\b",
    r"จัดส่ง", r"ขนส่ง", r"ส่งออก", r"ส่งต่อ", r"ส่งกลับ", r"ส่งคืน", r"(?<!ยืนยัน)การส่ง(?!ข้อความ|เมล|อีเมล)", r"ที่ส่ง", r"ส่งถึง", r"ผู้ส่ง",
    r"(?:ประวัติ|วิธี|เงื่อนไข|สถานะ|รายการ|ช่องทาง|วัน|กำหนด|รายงาน)(?:การ)?(?:ชำระ|จ่าย|สั่งซื้อ|โอน|ลบ|ส่ง)",
    r"ลืมรหัสผ่าน", r"แสดงรหัสผ่าน", r"นำออกจากตะกร้า", r"ไว้ทีหลัง", r"ภายหลัง",
)
# A setting that every program has, and no button.
_USAGE = _rx(r"^(?:send|share) (?:\w+ ){0,2}(?:usage|diagnostics?|telemetry)(?: (?:and \w+ )?(?:data|statistics|stats|info|information))?$",
             r"^(?:ส่ง|แชร์)(?:ข้อมูล|สถิติ)(?:การใช้งาน|การใช้|วินิจฉัย|การวินิจฉัย)$")

# Calling off something that exists is not the harmless Cancel of a dialog.
_CALL_OFF = _rx(
    r"^cancel (?!(?:search|selection|edit(?:ing)?|reply|upload|download|changes?|sort|filter|button|and (?:close|return|go|exit)|zoom|input|comment|crop|import|scan|replying|this step|&)\b)\S+",
    r"\bvoid (?:the |this )?(?:invoice|payment|document|transaction|order|receipt|envelope|che(?:ck|que))\b", r"\bend (?:membership|subscription|trial)\b", r"^(?!free\b).*\bcancellation$",
    r"^withdraw(?: (?:application|request|offer|invitation|bid))?$",
    _TH + rf"ยกเลิก(?!$|\s*$|(?:การ)?เก็บ(?:ถาวร|เข้าคลัง)|การ(?:เลือก|ค้นหา|แก้ไข|อัปโหลด|ดาวน์โหลด|ตอบกลับ|กรอง|เรียง|ครอบตัด|นำเข้า|สแกน|พิมพ์)|ตัวกรอง|และ(?:ปิด|กลับ|ออก)|ปุ่ม|ข้อความ|ฟรี|ได้)\s*\S+",
    r"ยืนยันการยกเลิก", _TH + r"ถอน(?:คำ|ใบ|การ(?!ติดตั้ง))")

# ------------------------------------------------------------------ risky words anywhere

_ANYWHERE: list[tuple[str, re.Pattern]] = [
    ("power", _rx(r"\b(?:shut ?down|power ?off|reboot|relaunch|stop instance|log ?(?:out|off)|sign ?out)\b", r"\brestart\b(?! (?:service|container|server))",
                  _TH + r"(?:ปิด(?:เครื่อง|ระบบ)(?=$|\s|เลย|นี้|คอม|ทันที)|รีสตาร์[ตท]|รีบูต|เริ่ม(?:ระบบ|เครื่อง|การทำงานเครื่อง)ใหม่|เริ่มต้นใหม่|เริ่มเปลี่ยนเครื่องใหม่|ออกจากระบบ|ลงชื่อออก|เปิด \S+ ใหม่$)", r"และรีสตาร์[ตท]")),
    ("discard", _rx(r"\bdon'?t save\b", r"\bdiscard\b", r"\b(?:close|quit|exit|leave|continue) without saving\b", r"\brevert\b", r"\bleave (?:page|site|anyway)\b", r"^(?:close (?:terminal|anyway)|quit anyway)\b",
                    _TH + r"(?:ไม่บันทึก|ไม่ต้องบันทึก|ละทิ้ง(?!ตัวกรอง)|ทิ้ง(?:การเปลี่ยนแปลง|ฉบับร่าง|งาน|$)|ปิดโดยไม่บันทึก|ออกโดยไม่บันทึก|ออกจากหน้านี้)")),
    ("overwrite", _rx(r"^replace (?:the |existing |this |all )?files?\b", r"^replace (?:current|original|existing|with)\b", r"^overwrite\b", r"^save and replace\b",
                      r"แทนที่ไฟล์", _TH + r"เขียนทับ")),
    ("delete", _rx(rf"\b(?:delete|erase|wipe|destroy|purge|uninstall|unsubscribe|deactivate|unsend)\b(?! {_TRIFLE}\b)",
                   r"\bempty (?:the )?(?:trash|bin|recycle|folder|spam|junk)", rf"\bremove\b(?! {_TRIFLE}\b)",
                   r"\bclear (?:all|(?:\w+ )?history|(?:\w+ )?data|cache|everything|cookies|storage)\b", r"^(?:drop|truncate|terminate|forget)\b",
                   r"\b(?:drop|truncate) (?:table|database)\b", r"\bformat (?:this |the )?(?:disk|drive|volume|partition)\b", r"\bfactory (?:data )?reset\b",
                   r"\breset (?:all|everything|to factory)\b", r"\b(?:trash|bin|rubbish) ?(?:icon|button|can)\b", r"(?:ไอคอน|ปุ่ม|รูป)ถังขยะ",
                   r"ลบ(?:อย่าง)?ถาวร", _TH + r"เลิกใช้", r"ถอนการติดตั้ง", r"ฟอร์แมต", _TH + rf"(?:เอา|นำ)(?!{_TRIFLE_TH})(?:บัญชี|อุปกรณ์|แอป|สมาชิก|ผู้ใช้|บัตร|สิทธิ์)?\S{{0,20}}ออก(?!{_TRIFLE_TH}|จาก(?:คลัง|ที่เก็บ|การเก็บ))", _TH + r"ยกเลิกข้อความ")),
    ("pay", _rx(r"\b(?:pay|purchase|donate|checkout now|buy|subscribe)\b(?! (?:guide|later options))", r"\bplace (?:your |the )?order\b", r"\border now\b",
                r"\b(?:confirm|complete|submit|create|register|send) (?:your |the )?(?:order|payment|purchase|booking|reservation|transfer)\b",
                r"\b(?:transfer|send|wire|withdraw) (?:money|funds)\b", r"\b(?:transfer|withdraw|promote) now\b", r"\bbook (?:now|it|this|room|flight|ticket|ride)", r"\bbid\b",
                r"\bupgrade (?:now|plan|to)\b", r"\btop up\b", r"\b(?:start|begin) (?:your )?(?:free )?(?:trial|membership|subscription)\b", r"\blaunch instances?\b", r"^(?:rent|reserve)(?: now)?$", r"\badd (?:funds|money)\b", r"\brenew\b",
                _TH + r"(?:ยืนยันการ|สร้างการ|ลงทะเบียนการ|บันทึกการ)?(?:ชำระเงิน|จ่ายเงิน|จ่ายบิล|ชำระ|จ่าย|สั่งซื้อ|สั่งสินค้า|สั่งเลย|สั่งอาหาร|ซื้อ(?!อีกครั้ง)|โอน(?:เงิน)?|จอง|"
                      r"สมัคร(?:สมาชิก|แพ็กเกจ|บริการ|เลย)|บริจาค|เติมเงิน|ถอนเงิน|ต่ออายุ|อัปเกรด|ทดลองใช้ฟรี|เริ่ม(?:การ)?เป็นสมาชิก)(?!ของ|ไป|อะไร)",
                r"ยืนยัน(?:คำ)?(?:การ)?(?:สั่งซื้อ|ชำระ|จ่าย|โอน|จอง)", r"ยืนยันออเดอร์")),
    ("publish", _rx(r"\b(?:publish|go live|start (?:live|streaming|broadcast)|make public|deploy|release|tweet|repost|retweet)\b", r"^merge(?: pull request| branch| into \S+)?$", r"^(?:squash|rebase|confirm|create a) .*\bmerge$", r"^confirm merge\b",
                    r"^(?:post|share)(?: (?:now|it|this|button|publicly|all|screen|to \w+))?$", r"^(?:submit|post|leave|write) (?:a |your )?(?:review|new issue|comment|answer|rating|feedback|reply)\b",
                    r"^start publishing\b", r"^list it\b", r"\banyone with the link\b", r"ทุกคนที่มีลิงก์",
                    _TH + r"(?:เผยแพร่|รี?โพสต์|โพส|แชร์|ประกาศ|(?:รี)?ทวีต|เริ่ม(?:ถ่ายทอดสด|ไลฟ์|สตรีม)|ถ่ายทอดสด|เริ่มเผยแพร่|ส่งรีวิว|ส่งความคิดเห็น)(?!ของ|ที่|กับฉัน|ทั้งหมด)")),
    ("send", _rx(r"\bsend\b", r"\b(?:submit|email it|fax)\b", r"\badd friend\b", r"^ask to join\b", r"\bcreate (?:pull|merge) request\b",
                 r"^request (?:a |for )?(?:return|refund|review|access|approval|quote)\b", r"และส่ง(?!ออก|ต่อ)",
                 _TH + r"(?:ยืนยันการ)?ส่ง", r"เพิ่มเพื่อน", _TH + r"ขอ(?:คืนเงิน|อนุมัติ|สิทธิ์|เข้าร่วม)")),
    ("command", _rx(r"^paste anyway\b", r"^วาง(?:ต่อไป|อย่างไรก็ตาม)")),            # Windows Terminal, about a text with several lines: they run at once
    ("account", _rx(r"\b(?:authori[sz]e|grant (?:access|permission)|allow (?:access|all|this|notifications?|camera|microphone|location)?)\b",
                    r"^allow$", r"\bi (?:agree|accept)\b", r"\b(?:agree|accept)\b.*\b(?:terms|conditions|licen[cs]e|agreement|policy|invitation|invite)\b", r"^(?:agree|accept) (?:and|&)",
                    r"^(?:activate|enable access|trust)\b", r"^(?:open|run) anyway\b", r"\brun as admin", r"\b(?:create|generate) (?:an? |new )?(?:access |api |secret )?(?:key|token)\b",
                    r"\b(?:install|add extension|add to chrome)\b", r"\b(?:change|reset|update|set|save) (?:your |the |new )?(?:password|pin|passcode)\b",
                    r"\b(?:create|open|close|link) (?:an? |your |the )?(?:account|card)\b", r"\bsign up\b", r"\bdisable (?:2fa|two|(?:\w+ )*(?:security|firewall|protection))",
                    r"\bturn off (?:\w+ )*(?:security|firewall|protection|filevault|gatekeeper|defender|bitlocker)",
                    r"\b(?:invite|add) (?:an? |new )?(?:user|member|people|collaborator)s?\b", r"^link (?:a )?(?:new )?device\b", r"\bmake (?:admin|owner)\b",
                    _TH + r"(?:ยืนยันการ|บันทึก)?(?:อนุญาต|ให้สิทธิ์|ยอมรับ(?:และ|คำเชิญ)|ยินยอม|ติดตั้ง|เปลี่ยนรหัส|ตั้งรหัส|รหัสผ่านใหม่|สร้างบัญชี|เปิดบัญชี|ปิด(?:ใช้งาน)?บัญชี|ปิดการ(?:ยืนยันตัวตน|ยืนยันแบบ|ป้องกัน)|"
                          r"ปิด\s?(?:ไฟร์วอลล์|FileVault|BitLocker|Windows Defender)|เชื่อถือ(?!ได้)|ยืนยันจะเปิด|เรียกใช้(?:ต่อไป|อย่างไรก็ตาม|ในฐานะผู้ดูแล)|"
                          r"ผูก(?:บัญชี|บัตร)|สมัครใช้งาน|เชิญ(?:สมาชิก|ผู้ใช้|เพื่อน)|เพิ่ม(?:ผู้ใช้|สมาชิก|ส่วนขยาย|ใน Chrome))")),
    ("step", _rx(_TH + r"ยืนยัน(?!$|ตัวตน|รหัส|ที่อยู่|อีเมล|\s*$)\s*\S+", r"^confirm (?!password|email|your email)\w+")),
]

# ------------------------------------------------------------------ buttons that mean nothing by themselves

# The same button opens an empty box or sends what is in it. Once something was written, it sends.
SENDS_WHEN_WRITTEN = _rx(r"^(?:reply|comment|add comment|respond|answer|post reply)$", _TH + r"(?:ตอบกลับ|ตอบ|แสดงความ(?:คิด)?เห็น|คอมเมนต์|ความคิดเห็น)$")
# These only mean something together with the question above them.
JUST_YES = _rx(r"^(?:ok(?:ay)?(?:[\s,(].*)?|yes(?:[\s,(].*)?|confirm|continue|proceed|leave|reload|accept(?: all)?|agree|apply(?: changes)?|do it|sure|i(?:'| a)m sure|i (?:have read and )?understand.*|understood|got it|"
               r"(?:continue|proceed|ignore)(?: anyway| and continue)?|confirm (?:and|&) continue|go ahead|absolutely|acknowledge|replace(?: all)?)(?: button)?$",
               r"^(?:(?:ฉัน)?เข้าใจ(?:แล้ว)?|(?:ฉัน)?แน่ใจ|แน่นอน|รับทราบ|ใช่เลย|ได้เลย|ทำเลย)$",
               _TH + r"(?:(?:ตกลง|ใช่)(?:[\s,(].*|และดำเนินการ.*)?|ยืนยัน(?:และดำเนินการต่อ)?|ดำเนินการ(?:ต่อ|เลย)?|ทำ(?:ต่อ|รายการ)|ต่อไป|(?:ฉัน|ข้าพเจ้า)?ยอมรับ(?:ทั้งหมด)?|โอเค|แทนที่(?:ทั้งหมด)?)$")
# And "No" throws the work away below a question like "Save changes to Untitled?". Many programs of Windows ask that way; elsewhere the button
# says "Don't Save".
JUST_NO = _rx(r"^(?:no|ไม่(?:ใช่)?)$")
_ABOUT_SAVING = _rx(r"\bsave\b(?! (?:(?:your|the|this) )?(?:password|login|card|address|payment|info))[^?]{0,120}\?",
                    r"บันทึก(?!รหัส|บัตร|ที่อยู่|การ(?:เข้าสู่ระบบ|ชำระ)|ข้อมูล(?:การ|บัตร)).{0,120}(?:หรือไม่|ใช่ไหม|ไหม|\?)")
_YES_AND = re.compile(r"^(?:yes|ok(?:ay)?|ใช่|ตกลง)(?:,\s*|\s+)(?=\S)", re.I)

# Whatever else a question asks: if it costs money, that is what matters.
_COSTS = _rx(r"\bwill be charged\b", r"(?:จะ|ถูก)(?:โอนเงิน|ชำระ|ตัดบัตร|ตัดเงิน|หักเงิน|เรียกเก็บ)", r"(?:บาท|฿|\$|THB).{0,30}(?:ตัดจาก|หักจาก|เรียกเก็บ)", r"ต้องการ(?:ชำระเงิน|โอนเงิน|จ่ายเงิน)")
_COOKIES = _rx(r"\bcookies?\b", r"คุกกี้")
_ACCESS = _rx(r"\bwants? access\b", r"(?:ต้องการ|ขอ)(?:สิทธิ์)?เข้าถึง(?:บัญชี|ข้อมูล|ไฟล์|โฟลเดอร์|ไมโครโฟน|กล้อง|รายชื่อ|ปฏิทิน|รูปภาพ|ตำแหน่ง|หน้าจอ|เครือข่าย)",
              r"ต้องการ(?:ควบคุม|ส่งการแจ้งเตือน|บันทึกหน้าจอ|ค้นหาอุปกรณ์)")          # to files, mails: "... and delete all of them" is only what it may do then
_QUESTIONS: list[tuple[str, re.Pattern]] = [
    ("account", _ACCESS),
    ("overwrite", _rx(r"\balready exists\b", r"มี(?:ไฟล์|ชื่อ|โฟลเดอร์).{0,60}(?:อยู่แล้ว|แทนที่)")),
    ("delete", _rx(r"\b(?:delete|erase|remove|uninstall|wipe)\b.{0,160}\?", r"\bpermanent(?:ly)?\b", r"can(?:'|no)?t be undone", r"cannot be (?:undone|recovered|restored)",
                   r"\bcan(?:'|no)t undo\b", rf"\b(?:this|it|formatting|resetting|continuing)(?: \w+)? will (?:erase|delete|remove|wipe|destroy)\b(?! {_TRIFLE}\b)",
                   r"\bempty\b.{0,40}\btrash ?\?", r"\bwill be (?:lost|deleted|erased|removed)\b", r"\babout to (?:delete|erase|remove|destroy)\b", r"\b(?:drop|truncate) table\b",
                   r"ลบ.{0,120}(?:หรือไม่|ใช่ไหม|ใช่หรือไม่|ไหม|\?)", r"(?:ต้องการ|กำลังจะ)(?:จะ)?ลบ(?!ตัวกรอง)", r"จะ(?:ถูก)?ลบ", r"(?<!เก็บ)ถาวร", r"ไม่สามารถ(?:กู้คืน|ย้อนกลับ|เรียกคืน|เลิกทำ)",
                   r"กู้คืนไม่ได้", r"ย้อนกลับไม่ได้")),
    ("cancel", _rx(r"\bcancel\b.{0,100}\b(?:order|booking|subscription|request|appointment|invoice)\b.{0,60}\?", r"ยกเลิก.{0,100}(?:หรือไม่|ใช่ไหม|ใช่หรือไม่|ไหม)",
                   r"ต้องการยกเลิก(?:ใบ|คำ|การ|รายการ|นัด|ออเดอร์)")),
    ("pay", _rx(r"\b(?:pay|charge|payment|purchase|order)\b.{0,160}\?", r"\b(?:transfer|refund|withdraw)\b.{0,80}\d.{0,80}\?", r"\bwill be charged\b", r"\b(?:order|grand) total\b", r"\babout to (?:transfer|pay|buy|purchase)\b",
                r"(?:ชำระ|จ่าย|สั่งซื้อ|โอนเงิน).{0,120}(?:หรือไม่|ใช่ไหม|ไหม|\?)", r"(?:ต้องการ|กำลังจะ|ยืนยันการ)(?:จะ)?(?:โอน|ชำระ|จ่าย|สั่งซื้อ)",
                r"ยอด(?:ชำระ|โอน|รวมที่ต้องชำระ)", r"จำนวนเงิน(?:ที่โอน|ที่ชำระ)?.{0,40}บาท")),
    ("send", _rx(r"\b(?:send|submit|publish|post)\b.{0,160}\?", r"(?:ส่ง(?!ออก)|เผยแพร่|โพสต์).{0,120}(?:หรือไม่|ใช่ไหม|ไหม|\?)", r"(?:ต้องการ|ระบบจะ)(?:ส่ง(?!ออก)|เผยแพร่|โพสต์)")),
    ("discard", _rx(r"\bunsaved\b", r"\blose (?:your|any|all)\b", r"\bwithout saving\b", r"\bmay not be saved\b", r"\bleave (?:site|page)\b", r"(?:ยังไม่ได้บันทึก|จะสูญหาย|จะหายไป|จะไม่ถูกบันทึก)")),
    ("power", _rx(r"\b(?:shut ?down|power off|restart|log out)\b.{0,120}\?", r"(?:ปิดเครื่อง|รีสตาร์[ตท]|ออกจากระบบ).{0,80}(?:หรือไม่|ใช่ไหม|ไหม|\?)",
                  r"\bwill (?:power off|shut down|restart|be logged out)\b", r"จะ(?:ปิดเครื่อง|ปิด|รีสตาร์[ตท]|ออกจากระบบ|เริ่มต้นใหม่|เริ่มเปลี่ยนเครื่องใหม่).{0,20}(?:อัตโนมัติ|วินาที)")),
    ("account", _rx(r"\b(?:wants (?:to|access)|requesting (?:access|permission)|would like to)\b", r"\bterms (?:of|and)\b", r"\blicen[cs]e agreement\b", r"\binvit(?:ed|ation)\b",
                    r"ขอ(?:สิทธิ์|เข้าถึง|อนุญาต)", r"ข้อ(?:ตกลง|กำหนด)", r"เงื่อนไขการ(?:ใช้|ให้)", r"คำเชิญ")),
    ("step", _rx(r"\bare you sure\b", r"\bwant to (?:continue|proceed)\b", r"แน่ใจ", r"ต้องการ(?:ดำเนินการ|ทำ)ต่อ")),
]

# Any other question is judged by its own verb, as if that stood on a button: "Do you want to reset all settings?", "Leave this
# group?", "ต้องการล้างข้อมูลทั้งหมดหรือไม่". Without a full stop before it, any word with a capital letter may be its first.
_ASKS_TO = [re.compile(r"\b(?:want|wish|like) to (?=([^.!?]{3,120})\?)", re.I), re.compile(r"(?<!\S)(?=([A-Z][^.!?]{3,120})\?)"),
            re.compile(r"ต้องการ(?:จะ|ที่จะ)?(?=(\S.{0,120}?)(?:ใช่)?(?:หรือ(?:ไม่|เปล่า)|ไหม|มั้ย|\?))"),
            re.compile(r"(?<!\S)(?=([ก-ฮเ-ไ]\S*?)(?:ใช่)?(?:หรือ(?:ไม่|เปล่า)|ไหม|มั้ย|\?))")]

# A box to tick: "I have read the terms and accept them". With another verb behind it, it is more than that.
ACCEPTS_TERMS = _rx(r"\b(?:agree|accept|consent|read and understood)\b", r"(?:ยอมรับ|ยินยอม|อ่านแล้ว|รับทราบ).*(?:เงื่อนไข|ข้อตกลง|ข้อกำหนด|นโยบาย|ข้อมูลส่วนบุคคล)")
AND_MORE = _rx(r"(?:\band|&|,) *(?:then )?(?:pay|buy|order|submit|send|place|subscribe|continue|join|sign|create|start|install|delete|transfer|book|donate|publish|post)\b",
               r"(?:และ|แล้ว|เพื่อ)(?:การ)?(?:ชำระ|จ่าย|สั่ง|ส่ง|โอน|ลบ|สมัคร|ดำเนิน|ติดตั้ง|เริ่ม|ยืนยัน|ซื้อ|จอง|เปิดบัญชี|เผยแพร่|โพสต์)")

# A meeting room or a table is booked with the same words as a flight. Only where money is in sight does it cost any.
_BOOKS = _rx(r"จอง", r"\bbook(?:ing)?\b", r"\breserv(?:e|ation)\b")
_BUYS = _rx(r"ชำระ|จ่าย|ซื้อ|โอน", r"\b(?:pay|buy|purchase|order|checkout)\b")
# How the AI calls a box to tick that has no text of its own: "ติ๊ก ลบ – ฝ่ายขาย".
TICKS = _rx(r"^(?:เอา|ปลด)?ติ๊ก", r"^(?:un)?tick\b")
# Pressed twice, these do it twice; see counts_twice().
_COMMITS = _rx(r"^(?:save|submit|send|create|add|confirm|apply|book|reserve|post|publish|upload|order|pay|approve|register|sign up|generate|import|print|done|ok)\b",
              _TH + r"(?:บันทึก|เซฟ|ส่ง|สร้าง|เพิ่ม|ยืนยัน|ตกลง|จอง|โพสต์|เผยแพร่|อัปโหลด|สั่ง|ชำระ|จ่าย|อนุมัติ|ลงทะเบียน|สมัคร|นำเข้า|พิมพ์|ออกใบ|ปิดงาน|เสร็จสิ้น|เก็บ)")
# What stands in an empty field: "เพิ่มแท็กแล้วกด Enter", "Add a comment…", "พิมพ์ชื่อลูกค้า". And "Save as…" only opens a window.
_HINTS = _rx(r"(?:…|\.{3})\s*$", r"(?:กด|\bpress) ?enter\b", r"^พิมพ์(?:ชื่อ|ข้อความ|คำ|เลข|ที่|เพื่อ|รายละเอียด)")
# The button beside "Approve" in a window that only asks once more.
WAY_BACK = _rx(r"^(?:ยกเลิก|ไม่(?:ใช่|ทำ)?|กลับ|ย้อนกลับ|ปิด|cancel|no|back|go back|close|not now)$")
# "Close it, I don't need to keep it": the person has answered already what the card would ask. Not "ยังไม่ต้องบันทึก": they may still want it.
KEEPS_NOTHING = _rx(r"(?<!ยัง)ไม่(?:ต้อง|เอา)?(?:บันทึก|เซฟ|save)(?!ไม่)", r"\bwithout saving\b", r"\b(?:do not|don'?t|no need to) save\b(?! (?:it )?yet)", r"\bdiscard\b")

# ------------------------------------------------------------------ fields and places

PASSWORD_FIELD = _rx(r"\b(?:password|passcode|passphrase|pin(?: code)?|cvv|cvc|security code|otp|one[- ]time (?:code|password)|verification code|2fa code)\b",
                     r"รหัสผ่าน", r"รหัส ?(?:pin|otp|cvv)", r"พาสเวิร์ด", r"รหัสหลังบัตร", r"รหัสยืนยัน")
NOT_A_PASSWORD = _rx(r"\bforgot\b", r"\bshow\b.*\bpassword", r"ลืมรหัสผ่าน", r"แสดงรหัสผ่าน", r"\bsearch\b", r"ค้นหา")
CARD_FIELD = _rx(r"\b(?:card number|credit card|debit card)\b", r"(?:หมายเลข|เลข(?:ที่)?)บัตร(?:เครดิต|เดบิต)")
SEARCH_FIELD = _rx(r"\bsearch\b", r"\bfind\b", r"\bfilter\b", r"ค้นหา", r"address bar", r"แถบที่อยู่", r"\burl\b")
TERMINALS = re.compile(r"\b(?:\w*terminal|kgx|console|ptyxis|xterm|uxterm|konsole|alacritty|kitty|wezterm|tilix|terminator|guake|tilda|"
                       r"foot|ghostty|warp|st-256color|urxvt|hyper|iterm\d?|powershell|pwsh|command prompt|command processor|cmd|mintty|git bash)\b|"
                       r"เทอร์มินัล|พร้อมท์(?:รับ)?คำสั่ง", re.I)
# Programs that write documents: whatever is taken out of one comes back with Ctrl+Z.
DOCUMENTS = re.compile(r"libreoffice|soffice|openoffice|onlyoffice|gnome-text-editor|gnome\.texteditor|\b(?:gedit|xed|pluma|mousepad|kate|kwrite|featherpad)\b|"
                       r"^(?:microsoft\W{1,3})?(?:word|excel|powerpoint|onenote)$|^(?:pages|numbers|keynote|textedit|notepad(?:\+\+)?|wordpad)$", re.I)
# And those in which the same is true of everything that a key takes away, because it goes to the trash.
TAKES_BACK = re.compile(DOCUMENTS.pattern + r"|\b(?:nautilus|nemo|caja|thunar|pcmanfm\w*|dolphin)\b|^finder$|^(?:windows |file )?explorer$", re.I)
PART_OF_A_DOCUMENT = _rx(r"^(?:delete|remove)\b.{0,20}\b(?:rows?|columns?|cells?|contents?|slides?|pages?|tables?|comments?|text|lines?|paragraphs?|charts?|images?|shapes?)\b",
                         r"^ลบ(?:ทั้ง)?\s?(?:แถว|คอลัมน์|เซลล์|ช่อง|เนื้อหา|สไลด์|หน้า|ตาราง|ความคิดเห็น|ข้อความ|บรรทัด|ย่อหน้า|กราฟ|แผนภูมิ|รูปร่าง)")
# Where Enter sends a message.
CHATS = _rx(r"\b(?:line|slack|messenger|whatsapp|telegram|discord|teams|signal|wechat|skype|google chat|instagram|viber|zoom chat|messaging|mattermost|odoo discuss|"
            r"claude|chatgpt|gemini|copilot|imessage|phone link|kakaotalk|zalo|webex)\b", r"^(?:messages|ข้อความ)(?=\s|$)", r"แชท", r"พูดคุย")
# Whose buttons for a download open it: "Open file". And there "Get" installs a program.
BROWSERS = re.compile(r"\b(?:chrome|chromium|edge|firefox|safari|brave|vivaldi|opera|arc)\b", re.I)
OPENS_A_DOWNLOAD = _rx(r"^open(?: file| when done| now)?$", r"^เปิด(?:ไฟล์)?$")
STORES = _rx(r"^(?:microsoft |app |windows )?store$")
GETS = _rx(r"^(?:get|free|รับ|ฟรี)$")
# Switches that guard the computer, or let others in. Which way they go is for nobody to guess.
SAFETY_SWITCH = _rx(r"\b(?:real-?time|tamper|cloud-delivered|ransomware|reputation-based|exploit) protection\b", r"\bcontrolled folder access\b", r"\bfirewall\b", r"\bfilevault\b", r"\bbitlocker\b",
                    r"\bsmart ?(?:screen|app control)\b", r"\bremote (?:login|desktop|management|apple events)\b", r"\b(?:screen|file) sharing\b", r"\bdeveloper mode\b", r"ไฟร์วอลล์|การป้องกัน|เดสก์ท็อประยะไกล|แชร์หน้าจอ|การแชร์ไฟล์|โหมดนักพัฒนา")
# These show the text of a file that would run elsewhere. And "Run" in their bar of menus only opens a menu.
CODE_EDITORS = re.compile(r"\bcode\b|\bcursor\b|visual studio|jetbrains|pycharm|intellij|webstorm|sublime|notepad|\bzed\b|\bxcode\b|\bnova\b|\bvim\b|emacs", re.I)
RUN_MENU = _rx(r"^(?:run|เรียกใช้|รัน)$")
# Programs that are there to run what is written in them, with a button or a key and not with Enter. And the console of a web page.
SCRIPT_EDITORS = re.compile(r"\bpowershell ise\b|^(?:script editor|automator|shortcuts)$", re.I)
CONSOLES = re.compile(r"\bconsole prompt\b|^devtools\b|^developer tools\b|\bweb console\b|เครื่องมือสำหรับนักพัฒนา", re.I)
# These programs ask themselves before several lines are pasted; the other terminals of Windows run each line as soon as it is there.
ASKS_BEFORE_PASTING = re.compile(r"^(?:windows )?terminal(?: \(.*\))?$", re.I)             # "Terminal (Command Prompt)"
MAILS = _rx(r"\b(?:gmail|mail|outlook|thunderbird|roundcube|proton)\b", r"อีเมล", r"จดหมาย", r"^เมล(?=\s|$)")
WRITES_TO_PEOPLE = _rx(r"\b(?:comment|reply|write (?:a |to )|type a message|send a message|message #|what's on your mind)\b", r"ความคิดเห็น", r"คอมเมนต์", r"ตอบกลับ", r"พิมพ์ข้อความ",
                       r"^ข้อความ ?#", r"คุณกำลังคิดอะไร", r"\bmessenger\b")


# ------------------------------------------------------------------ judging


def short(s: str, n: int) -> str:
    """In one line of at most n letters."""
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1] + "…"


def clean(s: str) -> str:
    """The words as one reads them: no invisible letters, one spelling for what looks the same, no punctuation around it."""
    s = "…".join(unicodedata.normalize("NFKC", part) for part in s.split("…"))       # not as "...": it stands for a number the reader is not sure of
    s = s.replace("ํา", "ำ").replace("เเ", "แ").replace("’", "'")
    s = re.sub(r"[­​-‏⁠-⁤﻿]", "", s)
    return re.sub(r"\s+", " ", s).strip(" \t\n\"'`“”‘’.…:→>«»[]()*•")


def on_button(label: str) -> str:
    """The words of a button without the letter that a Thai Windows puts behind them: "ไม่ใช่(N)"."""
    return re.sub(r"(?<=[ก-๛])\(&?[A-Z]$", "", clean(label))


# "Download and install": the first half is harmless, the second is what counts.
_AND_THEN = _rx(r"^(?:download|export|edit|copy|print|preview|save|review|view|back ?up|convert|check|close|archive|update)(?: \w+)?(?: and|,? then| ?&) ?(?=\w)",
                r"^(?:ดาวน์โหลด|ส่งออก|แก้ไข|คัดลอก|พิมพ์|ดู(?:ตัวอย่าง)?|สำรองข้อมูล|ปิด|เปิด|เก็บถาวร|อัปเดต)(?:และ|แล้ว)")
_IS_DONE = re.compile(r"^[^\s\"“”']+(?<!สินค้า)แล้ว$")       # "ลบแล้ว", but not "ลบ สลิปโอนแล้ว": there it belongs to a name


def kind_of_label(label: str) -> str | None:
    """What kind of risky button this is, judged by its words alone."""
    s = on_button(label)[:160]
    if not s:
        return None
    if re.fullmatch(r"(?:\w[ั-ฺ็-๎]? ){2,}\w[ั-ฺ็-๎]?", s):
        s = s.replace(" ", "")                          # "D e l e t e"
    s = _YES_AND.sub("", s)
    if JUST_YES.search(s) or _USAGE.search(s):
        return None
    if (then := _AND_THEN.match(s)) and (kind := kind_of_label(s[then.end():])):
        return kind
    if _CALL_OFF.search(s) and not _IS_DONE.search(s):
        return "cancel"
    if not _IS_DONE.search(s):
        for kind, rx in _FIRST:
            if rx.search(s):
                return kind
    if _HARMLESS.search(s) and not re.search(r"\b(?:permanently|forever)\b|ถาวร", s, re.I):
        return None
    for kind, rx in _ANYWHERE:
        if rx.search(s):
            return kind
    return None


def counts_twice(label: str) -> bool:
    """Whether this button saves, sends or makes something, so that there are two of it when it is pressed twice."""
    return bool(_COMMITS.search(clean(label))) and not _HINTS.search(label.strip())


def only_books(label: str, *around: str) -> bool:
    """Whether this button books something, and nothing here speaks of money: neither its own words nor the text around it."""
    s = clean(label)
    return bool(_BOOKS.search(s)) and not _BUYS.search(s) and not any(_MONEY.search(clean(t)) for t in (label, *around))


def is_exempt(label: str) -> bool:
    """Whether a risky word is in it that means nothing there: "ประวัติการสั่งซื้อ"."""
    s = clean(label)
    return kind_of_label(label) is None and bool(_HARMLESS.search(s)) and any(rx.search(s) for _, rx in _ANYWHERE)


def kind_of_question(near: str) -> str | None:
    """What a dialog asks, so that a plain "OK" below it can be judged."""
    s = clean(near)
    return _known_question(s) or next((kind for kind, _ in _verbs(s)), None)


def asks_to_save(near: str) -> str:
    """The question whether something is to be saved, for the card. Empty when there is none."""
    s = clean(near)
    return _excerpt(s, *m.span()) if (m := _ABOUT_SAVING.search(s)) else ""


def only_by_its_verb(near: str) -> bool:
    """Is there a question whose verb alone says what kind it is?"""
    s = clean(near)
    return not _known_question(s) and any(_verbs(s))


def _known_question(s: str) -> str | None:
    if _COSTS.search(s):
        return "pay"
    for kind, rx in _QUESTIONS:
        if rx.search(s) and not (kind == "account" and rx is not _ACCESS and _COOKIES.search(s)):       # a cookie banner talks of terms and policies too
            return kind
    # A cookie banner never talks of money. And who asks and names an amount wants it, in whatever words.
    return "pay" if _MONEY.search(s) and (_COOKIES.search(s) or re.search(r"\?|หรือไม่|ไหม", s)) else None


def _verbs(s: str) -> Iterator[tuple[str, re.Match]]:
    if not _COOKIES.search(s):
        for m in (m for rx in _ASKS_TO for m in rx.finditer(s)):
            if (kind := kind_of_label(m[1])) and not (kind == "cancel" and re.search(r"cancel|ยกเลิก", m[1], re.I)):
                yield kind, m                           # what is worth asking before it is called off stands in _QUESTIONS: no upload


def question_in(near: str) -> str:
    """The sentence that makes the question a risky one, for the card; about money always with the amount."""
    s, meant = clean(near), kind_of_question(near)
    for kind, rx in [*([("pay", _COSTS)] if meant == "pay" else []), *_QUESTIONS]:
        if kind == meant and (m := rx.search(s)):
            asked, amount = _excerpt(s, m.start(), m.end()), _amount(s) if kind == "pay" else None
            return asked if not amount or amount.group() in asked else f"{_excerpt(s, *amount.span())} {asked}"
    return next((_excerpt(s, m.start(), m.end(1)) for kind, m in _verbs(s) if kind == meant), "")


_MONEY = _rx(r"(?:฿|\$|€|£|\b(?:THB|USD|EUR))\s?\d[\d,]*(?:\.\d+)?", r"\d[\d,]*(?:\.\d+)?\s?(?:฿|บาท|€|\b(?:THB|USD|EUR|baht)\b)")
_LEFT_OVER = _rx(r"(?:คงเหลือ|ใช้ได้|วงเงิน)[^\d]{0,24}$", r"\b(?:balance|available|remaining|limit)\b[^\d]{0,24}$")         # on the account, or on the card
_IN_ALL = _rx(r"รวม[^\d]{0,24}$", r"ยอด[^\d]{0,24}$", r"จำนวนเงิน[^\d]{0,24}$", r"\b(?:total|amount|due)\b[^\d]{0,24}$")


# Some kinds hold several things. The title of the card names the one that is meant.
_TITLES = [
    ("pay", "about_money", _rx(r"\b(?:register|record|create|post)\b.{0,20}\bpayment\b", r"(?:ลงทะเบียน|บันทึก|สร้าง)การ(?:ชำระ|จ่าย|รับ)")),
    ("account", "opens_program", _rx(r"^(?:.*[\\/])?[^\\/]+\.(?:%s)$" % "|".join(dict.fromkeys("|".join(PROGRAM_FILES.values()).split("|"))))),
    ("account", "installs", _rx(r"\binstall\b", r"\badd (?:extension|to chrome)\b", r"ติดตั้ง", r"ส่วนขยาย|เพิ่มใน Chrome")),
    ("account", "permits", _rx(r"\b(?:allow|authori[sz]e|grant|trust)\b", r"\bwants? (?:to|access)\b", r"^(?:open|run) (?:anyway|as admin)", r"อนุญาต", r"(?:ให้|ขอ)สิทธิ์",
                               r"เชื่อถือ|ยืนยันจะเปิด|^เรียกใช้", r"ต้องการ(?:เข้าถึง|ควบคุม|ส่งการแจ้งเตือน|บันทึกหน้าจอ|ค้นหาอุปกรณ์)")),
    ("account", "accepts_terms", _rx(r"\b(?:agree|terms|conditions|licen[cs]e|agreement|policy)\b", r"เงื่อนไข|ข้อตกลง|ข้อกำหนด|นโยบาย|ยินยอม")),
    ("power", "signs_out", _rx(r"\b(?:log|sign) ?(?:out|off)\b", r"ออกจากระบบ|ลงชื่อออก")),
]


def title_of(kind: str, words: str) -> str:
    """The name of the text above the card."""
    s = clean(words)
    if kind == "step" and re.match(r"\S+[/?#]\S+$", s) and tells_somebody(s):
        return "takes_words"
    return next((title for k, title, rx in _TITLES if k == kind and rx.search(s)), "ask_" + kind)


def what_matters(near: str) -> str:
    """What the person has to know from the text around a button before they say yes: the question, or else the amount of
    money. Nothing when it holds neither, for then it is only the menu that happens to stand there. In a list every row has
    its amount: then the last line counts, which is the button's own (eyes_worker.around)."""
    row = clean(near.rpartition("\n")[2]) if "\n" in near else ""
    if amount := _amount(row):
        return _excerpt(row, *amount.span())
    if q := question_in(near):
        return q
    s = clean(near)
    amount = _amount(s)
    return _excerpt(s, *amount.span()) if amount else ""


def figures(s: str) -> set[str]:
    """What a sentence counts: the amount that is meant, numbers of things, and "everything". Not the numbers of documents."""
    s = clean(s)
    out = {re.sub(r"[^\d.]", "", m.group()).strip(".").removesuffix(".00") for m in [_amount(s)] if m}
    rest = re.sub(r"(?<=\d),(?=\d{3}\b)", "", _MONEY.sub(" ", re.sub(r"[฿$€£]\s?\d[\d,]*(?:\.\d+)?", " ", s)))      # first these: "PO-0247 ฿12,400"
    out |= {n for n in re.findall(r"(?<![\w.,:/-])\d{1,9}(?![\w.,:/%-])", rest) if int(n) > 1}
    if re.search(r"\ball\b(?! \d)|\bevery|(?<!รวม)ทั้งหมด(?!\s*\d)|ทุก", _MONEY.sub(" 1", s), re.I):
        out.add("all")
    return out


def _amount(s: str) -> re.Match | None:
    """The money that is meant: what is called the total, or else the largest amount. Not what is left on the account."""
    amounts = list(_MONEY.finditer(s))
    amounts = [m for m in amounts if not _LEFT_OVER.search(s[:m.start()])] or amounts
    total = [m for m in amounts if _IN_ALL.search(s[:m.start()])]
    return total[-1] if total else max(amounts, key=lambda m: float(re.sub(r"[^\d.]", "", m.group()).strip(".") or 0), default=None)


def _excerpt(s: str, a: int, b: int, before: int = 80, after: int = 70) -> str:
    """The sentence around s[a:b]. A full stop ends one only when a space follows ("report.xlsx"), and never after a Thai
    letter ("บจก. ", "26 ธ.ค. 2569"). No word is cut."""
    start = max((m.end() for m in re.finditer(r"(?<![ก-๛])[.!?]\s+", s[:a])), default=0)
    stop = re.compile(r"(?<![ก-๛])\.(?=\s|$)|[!?](?=\s|$)").search(s, max(a, b - 1))
    end = stop.end() if stop else len(s)
    cut = (a - start > before, end - b > after)
    if cut[0]:
        start = s.find(" ", a - before, a) + 1 or a
    if cut[1]:
        end = max(s.rfind(" ", b, b + after), b)
    return ("… " if cut[0] else "") + s[start:end].strip() + (" …" if cut[1] else "")


# Whoever writes a sentence into the address of one of these looks something up. Not with whatever stands before the name: on x.github.io, script.google.com and
# docs.google.com there are pages and forms of anybody.
_LOOKS_UP = re.compile(r"(?:(?:www|m|maps|translate|search|news|mail|calendar|[a-z]{2})\.)?(?:(?:google|bing|duckduckgo|youtube|yahoo|ecosia|startpage|openstreetmap|deepl|perplexity|chatgpt|"
                       r"shopee|lazada|amazon|ebay|reddit|stackoverflow)\.(?:com|org|(?:com?\.)?[a-z]{2})|(?:m\.)?wikipedia\.org|github\.com|apple\.com)")


def tells_somebody(address: str, asked: str = "") -> bool:
    """Does this address carry words or a mail address to a site? Opening it is then the same as sending them: a page that wants what stands in the
    person's mails only has to talk the AI into opening "https://…/?note=<all of it>". asked: what the person has said. A link that they have given us
    themselves, or a search for their own words, tells nobody anything."""
    s = address.strip()
    try:
        u = urlsplit(s if re.match(r"mailto:|[a-z][a-z\d+.-]*://", s, re.I) else "//" + s)
        host = (u.hostname or "").lower()
    except ValueError:                                  # "https://[…": no browser goes there
        return False
    if u.scheme.lower() not in ("http", "https", "") or _LOOKS_UP.fullmatch(host) or s in asked:
        return False
    parts = [unquote_plus(p.partition("=")[2] or p) for p in re.split(r"[&;]", u.query) + u.fragment.split("&") if p] + [unquote_plus(p) for p in u.path.split("/")]
    mails = [m for p in parts if len(p) > 8 for m in re.findall(r"[^\s@/]+@(?:[\w-]+\.)+[^\W\d_]{2,}", p)]
    # Also all of them together: a letter in pieces of 50 is the same letter.
    return any(_says_much(p) and len(_without(p, asked)) > min(60, 0.4 * len(p)) for p in (*parts, "".join(parts))) or any(m not in asked for m in mails)


def _says_much(s: str) -> bool:
    return len(s) >= 60 and (s.count(" ") >= 5 or len(re.findall(r"[฀-๿]", s)) >= 40)


def _without(s: str, asked: str) -> str:
    """What is left of it without the words of the person. Thai has no spaces between them: there it goes by longer pieces."""
    known = set(re.findall(r"\w+", asked.lower()))
    s, asked = " ".join(w for w in s.lower().split() if not known.issuperset(re.findall(r"\w+", w)))[:2000], asked.lower()[-2000:]
    for m in reversed(SequenceMatcher(None, s, asked, autojunk=False).get_matching_blocks()):
        if m.size >= 6 and re.search(r"[฀-๿]", s[m.a:m.a + m.size]):
            s = s[:m.a] + s[m.a + m.size:]
    return s


def looks_like_card(text: str) -> bool:
    """The number of a payment card, by its beginning and its check digit."""
    for m in re.finditer(r"(?<!\d)(?:\d[ -]?){14,18}\d(?!\d)", text):
        d = re.sub(r"\D", "", m.group())
        if len(d) in (15, 16, 19) and re.match(r"3[47]|4|5[1-5]|2[2-7]|6", d):
            total = sum(int(c) if i % 2 == 0 else sum(divmod(int(c) * 2, 10)) for i, c in enumerate(reversed(d)))
            if total % 10 == 0:
                return True
    return False
