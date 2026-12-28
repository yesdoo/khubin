"use strict";
// One button for the computer in front of you, and after the click the steps that come next: that is when people need them.

const RELEASE = "https://github.com/yesdoo/khubin/releases/latest/download/";
const WORDS = {
  title: ["บอก แล้วดูคู่บินทำให้", "Say it, and watch it done"],
  lead: ["พูดหรือพิมพ์สิ่งที่อยากให้ทำ คู่บินใช้เมาส์และคีย์บอร์ดทำให้บนหน้าจอของคุณเอง หยุดได้ทุกเมื่อ และจะถามก่อนส่ง จ่ายเงิน หรือลบถาวร",
    "Say or type what you want. Khubin uses the mouse and the keyboard on your own screen. Stop it at any time. It asks before it sends, pays or deletes for good."],
  film: ["โปรแกรมจริง ความเร็วจริง บนหน้าเว็บทดสอบ มีแค่คำตอบของ AI ที่เตรียมไว้สำหรับถ่ายคลิปนี้", "The real program in real time, on a test page. Only the AI's answers were prepared for this film."],
  get: ["ดาวน์โหลดสำหรับ {0}", "Download for {0}"],
  other: ["สำหรับ {0}", "for {0}"],
  others: ["เครื่องอื่น:", "Other computers:"],
  phone: ["เปิดหน้านี้บนคอมพิวเตอร์ Mac หรือ Windows เพื่อดาวน์โหลด", "Open this page on a Mac or Windows computer to download it."],
  share: ["ส่งลิงก์ไปที่คอมพิวเตอร์", "Send the link to your computer"],
  next: ["ขั้นต่อไป", "What to do next"],
  know: ["ควรรู้ก่อน", "Good to know"],
  know1: ["ระหว่างทำงานที่คุณสั่ง ภาพหน้าจอจะส่งไปที่บริษัท AI ที่คุณเลือก เสียงแปลงเป็นข้อความในเครื่องของคุณ เว้นแต่คุณเลือกใช้บริการอื่น", "While it works on something you asked for, pictures of your screen go to the AI company you chose. Your voice is turned into text on your computer, unless you choose a service for that."],
  know2: ["คู่บินใช้ฟรี แต่ต้องมี AI หนึ่งเจ้า ถ้าจ่าย ChatGPT Plus หรือ Pro อยู่แล้ว ไม่เสียเพิ่ม (บัญชีฟรีใช้ไม่ได้) ถ้าแค่อยากลอง ใช้คีย์ฟรีของ Google ได้ แต่ Google นำภาพหน้าจอไปใช้ได้",
    "Khubin is free. It needs an AI. If you pay for ChatGPT Plus or Pro already, it costs nothing more (free accounts do not work). To try it, there is a free key from Google, but Google may use the pictures of your screen."],
  know3: ["คีย์ของ Claude หรือ OpenAI ราว 2 บาทต่องานหรือน้อยกว่า เติมเงินก่อน เริ่มที่ 5 ดอลลาร์ (ราว 170 บาท) แยกจากแพ็กเกจรายเดือน ส่วน AI ในเครื่องของคุณเองใช้ฟรี แต่ยังเป็นแบบทดลอง",
    "A key from Claude or OpenAI costs about 1 to 5 US cents a request, paid in advance from 5 dollars, apart from any monthly plan. An AI on your own computer is free, but still an experiment."],
  know4: ["AI ทำผิดได้ อยู่ดูด้วย กด Esc สองครั้งเพื่อหยุดทันที", "The AI makes mistakes. Stay with it; Esc twice stops it at once."],
  code: ["โค้ด", "Code"], privacy: ["ข้อมูลไปไหนบ้าง", "Your data"], security: ["ความปลอดภัย", "Security"], help: ["ถามหรือแจ้งปัญหา", "Questions and problems"],
  alone: ["โครงการโอเพนซอร์สอิสระ Anthropic, OpenAI, Google, Apple และ Microsoft ไม่ได้ทำ สนับสนุน หรือรับรอง โหลดจากหน้านี้หรือ GitHub ของเราเท่านั้น",
    "An independent open source project, not made, supported or approved by Anthropic, OpenAI, Google, Apple or Microsoft. Download it only here or from our page on GitHub."],
};
// The steps are those for a Khubin that Apple and Microsoft do not know yet. With their certificates, `unknown` goes away.
const SYSTEMS = {
  mac: { name: "Mac", file: "Khubin-mac.dmg", needs: ["macOS 15 ขึ้นไป ชิป M1 หรือใหม่กว่า", "macOS 15 or later, M1 chip or newer"],
    steps: [["เปิดไฟล์ {0} แล้วลาก Khubin ไปใส่โฟลเดอร์แอปพลิเคชัน (Applications)", "Open {0} and drag Khubin into Applications"]],
    unknown: [["เปิด Khubin จากโฟลเดอร์แอปพลิเคชันหนึ่งครั้ง macOS จะไม่ยอมให้เปิด กด “เสร็จสิ้น” (Done) ไม่ใช่ “ย้ายไปยังถังขยะ”", "Open Khubin from Applications once. macOS stops it: click “Done”, not “Move to Trash”"],
      ["ไปที่ การตั้งค่าระบบ > ความเป็นส่วนตัวและความปลอดภัย เลื่อนลงไปที่ความปลอดภัย กด “ยืนยันจะเปิด” (Open Anyway) แล้วใส่รหัสผ่านของเครื่อง",
        "Go to System Settings > Privacy & Security, scroll down to Security, click “Open Anyway” and enter your password"]],
    last: ["คู่บินจะพาทำต่อเอง", "Khubin leads you through the rest"],
    otherwise: ["ขั้นที่ 2 และ 3 ทำแค่ครั้งแรก เพราะ Apple ยังไม่ได้ตรวจคู่บิน ถ้าขึ้นว่าไฟล์เสียหาย (damaged) ให้ลบทิ้งแล้วโหลดใหม่จากหน้านี้",
      "Steps 2 and 3 only the first time, because Apple has not checked Khubin. If it is called damaged, delete it and download it again from here."] },
  windows: { name: "Windows", file: "Khubin-Setup.exe", needs: ["Windows 10 (22H2) หรือ 11 ไม่ต้องใช้สิทธิ์ผู้ดูแลระบบ", "Windows 10 (22H2) or 11, no administrator needed"],
    steps: [],
    unknown: [["ถ้าเบราว์เซอร์ไม่ยอมเก็บไฟล์ กด … ข้างไฟล์ แล้วเลือก “เก็บ” (Keep) “แสดงเพิ่มเติม” (Show more) และ “เก็บไว้ต่อไป” (Keep anyway)", "If the browser holds the file back, click … beside it, then “Keep”, “Show more” and “Keep anyway”"]],
    steps2: [["เปิดไฟล์ {0}", "Open {0}"]],
    unknown2: [["ถ้าขึ้นหน้าต่างสีน้ำเงิน กด “ข้อมูลเพิ่มเติม” (More info) แล้วกด “ยืนยันการเรียกใช้” (Run anyway)", "If a blue window appears, click “More info”, then “Run anyway”"]],
    last: ["กดติดตั้ง แล้วคู่บินจะพาทำต่อเอง", "Click Install. Khubin leads you through the rest"],
    otherwise: ["Windows ถามเพราะยังไม่รู้จักคู่บิน ถ้าไม่มีปุ่ม “ยืนยันการเรียกใช้” แปลว่าเครื่องเปิด Smart App Control อยู่ หรือเป็นเครื่องแบบ S mode ซึ่งคู่บินยังใช้ไม่ได้ และเราไม่แนะนำให้ปิด Smart App Control",
      "Windows asks because it does not know Khubin yet. If there is no “Run anyway”, Smart App Control is on or the PC is in S mode: Khubin does not run there yet. We do not advise switching Smart App Control off."] },
  arm: { name: "Windows (ARM)", file: "Khubin-Setup-arm64.exe", like: "windows" },
  linux: { name: "Ubuntu", page: "https://github.com/yesdoo/khubin/blob/main/docs/linux.md", needs: ["Ubuntu 24.04 ที่เข้าเครื่องแบบ “Ubuntu on Xorg”", "Ubuntu 24.04, logged in with “Ubuntu on Xorg”"] },
};

const $ = (s) => document.querySelector(s);
let language = "en", here = "windows", clicked = "";
const say = (pair, ...args) => pair[language === "th" ? 0 : 1].replace(/\{(\d)\}/g, (_, i) => args[i]);
const about = (id) => ({ ...SYSTEMS[SYSTEMS[id].like ?? id], ...SYSTEMS[id] });

function system() {
  const ua = navigator.userAgent;
  if (/Android|iPhone|iPod/.test(ua) || (/Mac/.test(ua) && navigator.maxTouchPoints > 1)) return "phone";       // an iPad calls itself a Mac
  if (/Mac/.test(ua)) return "mac";
  return /Linux|X11/.test(ua) ? "linux" : "windows";
}

function link(id) {
  const s = about(id), a = document.createElement("a");
  a.href = s.page ?? RELEASE + s.file;
  a.textContent = s.name;
  if (s.file) a.addEventListener("click", () => { clicked = id; show(); });
  return a;
}

function show() {
  document.documentElement.lang = language;
  for (const e of document.querySelectorAll("[data-t]")) e.textContent = say(WORDS[e.dataset.t]);
  for (const b of document.querySelectorAll("[data-language]")) b.setAttribute("aria-pressed", String(b.dataset.language === language));
  $("#demo").src = language === "th" ? "demo.th.gif" : "demo.gif";
  const phone = here === "phone", button = $("#button");
  button.hidden = phone;
  $("#share").hidden = !(phone && navigator.share);
  if (!phone) {
    const s = about(here);
    button.href = s.page ?? RELEASE + s.file;
    button.textContent = say(WORDS.get, s.name);
  }
  $("#needs").textContent = phone ? say(WORDS.phone) : say(about(here).needs);
  $("#others").replaceChildren(say(WORDS.others), ...Object.keys(SYSTEMS).filter((id) => id !== here).flatMap((id) => [" ", link(id)]));
  $("#next").hidden = !clicked;
  if (!clicked) return;
  const s = about(clicked);
  $("#steps").replaceChildren(...[...s.steps, ...s.unknown, ...(s.steps2 ?? []), ...(s.unknown2 ?? []), s.last].map((x) => Object.assign(document.createElement("li"), { textContent: say(x, s.file) })));
  $("#else").textContent = say(s.otherwise);
}

$("#button").addEventListener("click", () => {
  if (!SYSTEMS[here]?.file) return;
  clicked = here;
  show();
  $("#next").scrollIntoView({ behavior: "smooth", block: "nearest" });
});
$("#share").addEventListener("click", () => navigator.share({ title: "Khubin", url: location.href }).catch(() => {}));
for (const b of document.querySelectorAll("[data-language]")) b.addEventListener("click", () => { language = b.dataset.language; show(); });

language = (navigator.languages ?? [navigator.language]).some((l) => /^th\b/i.test(l)) ? "th" : "en";
here = system();
show();
// Only some browsers tell which processor it is; the others offer the ARM version among the rest.
navigator.userAgentData?.getHighEntropyValues?.(["architecture"]).then(({ architecture }) => {
  if (here === "windows" && architecture === "arm") { here = "arm"; show(); }
}).catch(() => {});
