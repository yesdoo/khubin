// Every sentence of the page that does not come from the core, in Thai and English. The core sends its own (what the AI
// is doing, its questions) in the language of the app; the page follows that language.

import { lay } from "./dom.js";

const WORDS = {
  // the connection
  live: ["เชื่อมต่อแล้ว", "Connected"],
  weak: ["สัญญาณอ่อน", "Weak signal"],
  connecting: ["กำลังเชื่อมต่อ", "Connecting"],
  retrying: ["กำลังต่อใหม่", "Reconnecting"],
  retrying_text: ["การเชื่อมต่อขาดไป งานบนคอมพิวเตอร์ยังทำต่ออยู่", "The connection was lost. Work on the computer goes on"],
  offline: ["เครื่องนี้ไม่ได้ต่ออินเทอร์เน็ต", "This device is offline"],
  offline_text: ["จะต่อให้เองเมื่อสัญญาณกลับมา", "This page continues when the signal is back"],
  asleep: ["คอมพิวเตอร์ไม่ตอบ", "The computer does not answer"],
  asleep_text: ["คอมพิวเตอร์อาจหลับหรือปิดอยู่ หรือเครื่องที่คุณใช้อยู่ยังไม่ได้เปิด Tailscale กำลังลองต่อให้เรื่อย\u00a0ๆ",
    "It may be asleep or off, or Tailscale is off on this device. Still trying"],
  closed: ["Tandem ปิดอยู่", "Tandem is closed"],
  closed_text: ["คอมพิวเตอร์เปิดอยู่ แต่ Tandem ไม่ได้ทำงาน เปิดที่นั่นแล้วหน้านี้จะต่อให้เอง",
    "The computer is on, but Tandem is not running. Open it there and this page continues by itself"],
  locked: ["ล็อกไว้แล้ว", "Locked"],
  locked_text: ["ไม่มีใครใช้หน้านี้มา {0} นาที งานที่สั่งไว้ยังทำต่อ", "Nobody has used this page for {0} minutes. Work on the computer goes on"],
  taken: ["กำลังใช้จากอีกเครื่อง", "In use on another device"],
  taken_text: ["{0} กำลังควบคุมอยู่ ใช้ได้ทีละเครื่อง", "{0} is in control. Only one device can be in control at a time"],
  taken_here: ["เปิดอยู่ในอีกแท็บ", "Open in another tab"],
  taken_here_text: ["หน้านี้เปิดอยู่อีกแท็บหนึ่งในเครื่องนี้ ใช้ได้ทีละแท็บ", "Another tab on this device is in control. Only one can be in control at a time"],
  stranger: ["บัญชี Tailscale นี้ไม่ใช่เจ้าของเครื่อง", "This Tailscale account does not own the computer"],
  stranger_text: ["สลับเป็นบัญชีของเจ้าของในแอป Tailscale แล้วลองใหม่", "Switch to the owner's account in the Tailscale app and try again"],
  blocked: ["ลองผิดหลายครั้งเกินไป", "Too many wrong attempts"],
  blocked_text: ["รอ 15 นาที แล้วลองใหม่", "Wait 15 minutes, then try again"],
  insecure: ["เปิดหน้านี้ด้วยที่อยู่ที่ขึ้นต้นด้วย https", "Open this page at its https address"],
  insecure_text: ["ที่อยู่แบบนี้เบราว์เซอร์ไม่ให้จับคู่และไม่ให้ใช้ไมโครโฟน",
    "At this address the browser allows neither pairing nor the microphone"],
  retry: ["ลองเดี๋ยวนี้", "Try now"],
  unlock: ["ใช้ต่อ", "Continue"],
  take_over: ["ย้ายมาใช้ที่นี่", "Use it here instead"],

  // pairing
  pair_title: ["จับคู่กับคอมพิวเตอร์ของคุณ", "Pair with your computer"],
  pair_where: ["ที่คอมพิวเตอร์ เปิดการตั้งค่าของ Tandem แล้วเลือก “สั่งจากมือถือหรือ Mac”", "On the computer, open Tandem's settings and choose “Use from a phone or Mac”"],
  pair_how: ["สแกน QR ที่ขึ้นมาด้วยกล้อง หรือพิมพ์รหัสตรงนี้", "Scan the QR code with your camera, or type the code here"],
  pair_how_app: ["พิมพ์รหัสที่ขึ้นมาตรงนี้ ถ้าสแกน QR จะไปเปิดในเบราว์เซอร์แทนแอปนี้",
    "Type the code you see there. Scanning the QR code would open the browser instead of this app"],
  pair_code: ["รหัส 8 ตัว", "8-character code"],
  pair: ["จับคู่", "Pair"],
  pairing: ["กำลังจับคู่", "Pairing"],
  pair_letters: ["รหัสมีแต่ตัวอักษรอังกฤษกับเลข 2–9 เปลี่ยนแป้นพิมพ์เป็นภาษาอังกฤษก่อน", "The code has only English letters and the digits 2 to 9"],
  pair_once: ["ทำครั้งเดียว ครั้งต่อไปเปิดแล้วใช้ได้เลย", "Only once. After that the page opens ready to use"],
  pair_wrong: ["รหัสไม่ถูกต้องหรือหมดอายุแล้ว ขอรหัสใหม่ที่คอมพิวเตอร์", "The code is wrong or has expired. Get a new one on the computer"],
  pair_full: ["จับคู่ไว้ครบ 5 เครื่องแล้ว เอาเครื่องที่ไม่ใช้ออกในการตั้งค่าของ Tandem ก่อน", "Five devices are paired already. Remove one in Tandem's settings first"],
  pair_removed: ["เครื่องนี้ถูกเอาออกจากรายการแล้ว ถ้าจะใช้ต่อให้จับคู่ใหม่", "This device was removed. Pair it again to go on"],
  pair_unknown: ["คอมพิวเตอร์จำเครื่องนี้ไม่ได้แล้ว จับคู่ใหม่อีกครั้ง", "The computer no longer knows this device. Please pair it again"],
  pair_private: ["เบราว์เซอร์นี้จำการจับคู่ไว้ไม่ได้ ครั้งหน้าต้องจับคู่ใหม่ ถ้าเปิดแบบส่วนตัวอยู่ ให้เปลี่ยนไปใช้หน้าต่างปกติ",
    "This browser cannot remember the pairing, so next time you have to pair again. In a private window? Use a normal one"],

  // what is going on now
  ready: ["พร้อมทำงาน", "Ready"],
  step: ["ขั้นที่ {0}", "Step {0}"],
  waiting: ["รอคำตอบจากคุณ", "Waiting for your answer"],
  go_on: ["ทำต่อ", "Continue"],
  again: ["ลองใหม่", "Try again"],
  working: ["กำลังทำ", "Working"],
  picture: ["ภาพหน้าจอคอมพิวเตอร์", "The computer's screen"],
  picture_waiting: ["รอภาพจากคอมพิวเตอร์", "Waiting for the picture"],

  // the conversation
  examples: ["ลองสั่งดู", "Try saying"],
  example_1: ["เปิด Chrome แล้วดูสภาพอากาศพรุ่งนี้", "Open Chrome and look up tomorrow's weather"],
  example_2: ["สรุปอีเมลที่ยังไม่ได้อ่านให้หน่อย", "Sum up my unread mail"],
  example_3: ["เปิดไฟล์ล่าสุดในโฟลเดอร์ดาวน์โหลด", "Open the newest file in Downloads"],
  conversation: ["บทสนทนา", "Conversation"],
  you: ["คุณ", "You"],
  steps: ["{0} ขั้น", "{0} steps"],
  done: ["เสร็จแล้ว", "Done"],
  stopped: ["หยุดแล้ว", "Stopped"],
  failed: ["ทำไม่สำเร็จ", "Not done"],
  seconds: ["{0} วินาที", "{0} s"],
  minutes: ["{0} นาที", "{0} min"],
  latest: ["ล่าสุด", "Latest"],

  // hands
  talk: ["แตะเพื่อพูด", "Tap to talk"],
  talk_answer: ["แตะเพื่อตอบ", "Tap to answer"],
  talk_hold: ["หรือกดค้างไว้ขณะพูด", "or hold while you speak"],
  talk_opening: ["กำลังเปิดไมโครโฟน", "Opening the microphone"],
  talk_on: ["ฟังอยู่", "Listening"],
  talk_end: ["แตะเมื่อพูดจบ", "Tap when finished"],
  talk_let_go: ["ปล่อยเมื่อพูดจบ", "Let go when finished"],
  speak_now: ["พูดได้เลย", "Speak now"],
  stop: ["หยุด", "Stop"],
  write: ["พิมพ์สั่งงาน", "Type a request"],
  write_more: ["บอกเพิ่มได้เลย", "Add something"],
  write_answer: ["พิมพ์คำตอบ", "Type your answer"],
  send: ["ส่ง", "Send"],
  keyboard: ["พิมพ์แทน", "Type instead"],

  // questions
  yes: ["ทำเลย", "Go ahead"],
  no: ["ไม่ทำ", "Don't"],
  yes_all: ["งานนี้ไม่ต้องถามเรื่องแบบนี้อีก", "Don't ask again about this kind of step in this request"],
  answer_within: ["ไม่ตอบใน {0} วินาที ถือว่าไม่ทำ", "No answer within {0} s means don't"],
  goes_ahead: ["จะส่งให้เองใน {0} วินาที", "Sending in {0} seconds"],
  read_on: ["อ่านต่อ", "Read on"],
  answer_hint: ["พูดหรือพิมพ์คำตอบได้เลย", "Say or type your answer"],
  guide_text: ["คลิกจุดที่วงไว้บนจอคอมพิวเตอร์เอง หรือให้ AI คลิกให้", "Click the marked spot on the computer yourself, or let the AI do it"],
  guide_do: ["คลิกให้เลย", "Click it for me"],
  guide_done: ["คลิกแล้ว ไปต่อ", "Done, go on"],

  // short notes
  too_late: ["ไม่มีคำตอบใน 60 วินาที จึงไม่ได้ทำ", "No answer within 60 seconds, so it was not done"],
  refused: ["ยืนยันไม่ได้ว่าคำตอบนี้มาจากคุณ จึงไม่ได้ทำ", "It could not be verified that this answer came from you, so it was not done"],
  use_button: ["แตะปุ่ม “ทำเลย” เพื่อยืนยัน", "Tap “Go ahead” to confirm"],
  trouble: ["คอมพิวเตอร์รับคำขอนี้ไม่ได้ ลองอีกครั้ง", "The computer could not take this. Try again"],
  not_sent: ["ยังไม่ได้ส่ง เพราะยังต่อกับคอมพิวเตอร์ไม่ได้", "Not sent: there is no connection to the computer"],
  answer_lost: ["คำตอบเมื่อกี้ไปไม่ถึงคอมพิวเตอร์ ตอบอีกครั้ง", "Your answer did not reach the computer. Please answer again"],
  stop_waits: ["จะหยุดทันทีที่ต่อได้", "It stops as soon as the connection is back"],
  close: ["ปิด", "Close"],

  // microphone
  mic_no_sound: ["ไม่มีเสียงมาจากไมโครโฟน หยุดฟังแล้ว แตะเพื่อพูดอีกครั้ง", "No sound came from the microphone. Stopped listening; tap to talk again"],
  mic_silenced: ["ระบบปิดเสียงไมโครโฟน เช่น มีสายเข้า หยุดฟังแล้ว แตะเพื่อพูดอีกครั้ง", "The system silenced the microphone, for example for a call. Stopped listening; tap to talk again"],
  mic_ended: ["ไมโครโฟนหลุดไป แตะเพื่อเปิดใหม่", "The microphone was disconnected. Tap to open it again"],
  mic_left: ["หยุดฟังแล้ว เพราะออกจากหน้านี้", "Stopped listening because you left this page"],
  mic_line: ["การเชื่อมต่อขาดตอนที่พูดอยู่ พูดใหม่อีกครั้ง", "The connection was lost while you spoke. Please say it again"],
  mic_weak: ["สัญญาณอ่อนเกินไป เสียงไปไม่ทัน ลองพิมพ์แทน", "The signal is too weak for your voice. Try typing instead"],
  mic_silence: ["ได้ยินแต่ความเงียบ ตรวจว่าไมโครโฟนไม่ได้ถูกปิดเสียง", "Only silence is coming in. Check that the microphone is not muted"],
  mic_none: ["เครื่องนี้ไม่มีไมโครโฟน พิมพ์สั่งได้", "This device has no microphone. You can type"],
  mic_busy: ["แอปอื่นใช้ไมโครโฟนอยู่ ปิดแอปนั้นแล้วลองใหม่", "Another app is using the microphone. Close it and try again"],
  mic_failed: ["เปิดไมโครโฟนไม่สำเร็จ แตะเพื่อลองอีกครั้ง", "The microphone could not be opened. Tap to try again"],
  mic_refused: ["เบราว์เซอร์ยังไม่อนุญาตไมโครโฟน", "The browser does not allow the microphone"],
  mic_ios_1: ["แตะปุ่มเมนูของหน้าเว็บ ที่ปลายซ้ายของช่องที่อยู่", "Tap the page menu at the left end of the address bar"],
  mic_ios_2: ["เลือก การตั้งค่าเว็บไซต์ > ไมโครโฟน > อนุญาต (บางรุ่นต้องแตะปุ่ม ⋯ ก่อน)", "Choose Website Settings > Microphone > Allow (on some versions tap ⋯ first)"],
  mic_ios_3: ["ถ้าไม่มีให้เลือก ไปที่แอปการตั้งค่า > แอป > Safari > ไมโครโฟน > อนุญาต", "Not there? Settings app > Apps > Safari > Microphone > Allow"],
  mic_home_1: ["ปิดแอปนี้ แล้วเปิดใหม่จากหน้าจอโฮม", "Close this app and open it again from the Home Screen"],
  mic_home_2: ["แตะปุ่มพูด แล้วเลือก อนุญาต", "Tap the talk button and choose Allow"],
  mic_ios_other_1: ["เปิดแอปการตั้งค่า แล้วเลือกเบราว์เซอร์นี้", "Open the Settings app and choose this browser"],
  mic_ios_other_2: ["เปิดสวิตช์ไมโครโฟน", "Turn on Microphone"],
  mic_mac_chrome_1: ["คลิกไอคอนการตั้งค่า ทางซ้ายของช่องที่อยู่", "Click the settings icon to the left of the address"],
  mic_mac_chrome_2: ["เปิดสวิตช์ไมโครโฟน", "Turn on Microphone"],
  mic_mac_chrome_3: ["ถ้ายังไม่ได้ ไปที่การตั้งค่าระบบ > ความเป็นส่วนตัวและความปลอดภัย > ไมโครโฟน แล้วเปิด Google Chrome", "Still not? System Settings > Privacy & Security > Microphone, then turn on Google Chrome"],
  mic_mac_safari_1: ["ที่แถบเมนู เลือก Safari > การตั้งค่าสำหรับเว็บไซต์นี้", "In the menu bar choose Safari > Settings for this website"],
  mic_mac_safari_2: ["ที่ไมโครโฟน เลือก อนุญาต", "Next to Microphone choose Allow"],
  mic_other_1: ["เปิดการตั้งค่าเว็บไซต์ข้างช่องที่อยู่", "Open the site settings next to the address"],
  mic_other_2: ["อนุญาตไมโครโฟน", "Allow the microphone"],
  mic_last: ["แล้วกลับมาแตะปุ่มพูดอีกครั้ง", "Then come back and tap the talk button again"],

  // the menu
  menu: ["เมนู", "Menu"],
  speak: ["อ่านคำตอบออกเสียง", "Read answers aloud"],
  speak_sample: ["จะอ่านคำตอบให้ฟังแบบนี้", "Answers will sound like this"],
  speak_no_thai: ["เครื่องนี้ยังไม่มีเสียงภาษาไทย ใน iPhone เพิ่มได้ที่ การตั้งค่า > การช่วยการเข้าถึง > อ่านและพูด > เสียง",
    "This device has no Thai voice yet. On an iPhone, add one in Settings > Accessibility > Read & Speak > Voices"],
  follow: ["เลื่อนภาพตาม AI", "Follow the AI on screen"],
  follow_text: ["ขยายภาพไปยังจุดที่ AI กำลังทำ", "Zooms in to where the AI is working"],
  large: ["ภาพเต็มหน้า", "Large picture"],
  small: ["ย่อภาพกลับ", "Smaller picture"],
  turn: ["หมุนเป็นแนวนอน", "Turn to landscape"],
  turn_back: ["หมุนกลับ", "Turn back"],
  fit: ["ดูทั้งจอ", "Show the whole screen"],
  home_tip: ["ให้เปิดได้เหมือนแอป", "Open it like an app"],
  home_tip_text: ["แตะแชร์ > เพิ่มไปยังหน้าจอโฮม แล้วจับคู่ในนั้นอีกครั้ง", "Share > Add to Home Screen, then pair once more there"],
  usage: ["ใช้โควตา Claude ไปแล้ว {0}%", "{0}% of your Claude limit used"],
  usage_resets: ["เริ่มนับใหม่ {0}", "Starts again {0}"],
  forget: ["เลิกจับคู่เครื่องนี้", "Unpair this device"],
  forget_sure: ["แตะอีกครั้งเพื่อเลิกจับคู่", "Tap again to unpair"],
  forget_text: ["ครั้งหน้าต้องใช้รหัสใหม่จากคอมพิวเตอร์", "Next time you need a new code from the computer"],
  line_quality: ["{0} · ตอบกลับใน {1} มิลลิวินาที", "{0} · answers in {1} ms"],
  keys: ["กด Space ค้างไว้เพื่อพูด · กด Esc สองครั้งเพื่อหยุด", "Hold Space to talk · Esc twice to stop"],
};

let column = 0;

export const language = () => (column ? "en" : "th");

export function t(key, ...args) {
  const words = WORDS[key];
  if (!words) throw new Error(`no words for ${key}`);
  return words[column].replace(/\{(\d)\}/g, (_, i) => args[i] ?? "");
}

/** Switch the whole page: every element that names its words with data-t (text), data-label or data-hint (placeholder). */
export function setLanguage(code) {
  column = code === "en" ? 1 : 0;
  document.documentElement.lang = language();
  for (const e of document.querySelectorAll("[data-t]")) lay(e, t(e.dataset.t));
  for (const e of document.querySelectorAll("[data-label]")) {
    e.setAttribute("aria-label", t(e.dataset.label));
    e.title = t(e.dataset.label);
  }
  for (const e of document.querySelectorAll("[data-hint]")) e.placeholder = t(e.dataset.hint);
}
