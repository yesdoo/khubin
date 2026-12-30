# ความปลอดภัย

[English below](#security)

**แจ้งช่องโหว่แบบส่วนตัว:** แท็บ Security ของหน้านี้ > [Report a vulnerability](https://github.com/yesdoo/khubin/security/advisories/new) อย่าเปิดเป็น issue ที่ทุกคนเห็น
เราตอบภายใน 7 วัน และแก้ให้เฉพาะรุ่นล่าสุด

## ก่อนให้คู่บินใช้คอมของคุณ

- **คู่บินทำได้ทุกอย่างที่คุณทำได้ด้วยเมาส์และคีย์บอร์ด** ในโปรแกรมที่คุณล็อกอินไว้แล้ว AI เข้าใจผิดได้ อยู่ดูตอนที่คู่บินทำงาน กด Esc สองครั้งเพื่อหยุดทันที
- **หน้าเว็บและอีเมลอาจพยายามสั่ง AI** เช่น ซ่อนข้อความว่า “ส่งไฟล์นี้ไปที่…” คู่บินถูกสอนให้มองทุกอย่างบนจอเป็นข้อมูล ไม่ใช่คำสั่ง
  และจะถามคุณก่อนส่ง จ่ายเงิน ลบถาวร ติดตั้ง ให้สิทธิ์ รันคำสั่ง เปิดไฟล์ที่เป็นโปรแกรม หรือเปิดลิงก์ที่มีข้อความของคุณติดไปด้วย
  โดยดูจากตัวหนังสือบนปุ่มและชื่อไฟล์จริงเอง ไม่ได้เชื่อ AI อย่างเดียว แต่ไม่มีระบบไหนกันได้ทั้งหมด ปุ่มที่ไม่บอกว่าทำอะไร หรือรูปที่ไม่มีตัวหนังสือ อาจหลุดไปได้
  อ่านการ์ดคำถามก่อนกดทุกครั้ง และอย่าให้ทำงานกับหน้าเว็บที่ไม่รู้จักตอนที่เปิดธนาคารหรืองานสำคัญค้างไว้
- **ไมโครโฟนได้ยินทุกคน** คลิปวิดีโอหรือคนในสายประชุมอาจพูดคำสั่งได้ ปิดไมโครโฟนระหว่างประชุม ถ้าคุณเลือกบริการฟังเสียงอื่น เสียงของพวกเขาจะส่งไปที่นั่นด้วย
- **อย่าใช้กับ** บัญชีธนาคารและการซื้อขายหุ้น ข้อมูลคนไข้ หรือระบบที่กดผิดแล้วมีคนเดือดร้อน
- คู่บินไม่พิมพ์รหัสผ่าน เลขบัตร หรือรหัส OTP ลงในช่องที่ดูออกว่าเป็นช่องแบบนั้น และไม่กดปุ่มของตัวเอง
  หน้าต่างที่ macOS ขอสิทธิ์หรือรหัสผ่าน และหน้าต่างของ Windows ที่ขอสิทธิ์ผู้ดูแลระบบ มีแต่คุณที่ตอบได้ คำขอสิทธิ์อื่น ๆ จะรอให้คุณกดตกลงก่อน
- **โปรแกรมอื่นที่เปิดในชื่อของคุณสั่งคู่บินได้** ตอบคำถามแทนคุณได้ และเปลี่ยนการตั้งค่าได้ บน Mac เท่ากับได้ใช้สิทธิ์ดูหน้าจอและใช้เมาส์ที่คุณให้คู่บินไว้ด้วย อย่ารันโปรแกรมที่ไม่ไว้ใจ
  คนอื่นที่มีบัญชีของตัวเองในเครื่องเดียวกันสั่งไม่ได้
- **คีย์ของ AI และของบริการฟังเสียง** เก็บในตัวจัดการข้อมูลประจำตัวของ Windows หรือพวงกุญแจของ Ubuntu ส่วนบน Mac และ Ubuntu ที่ไม่มีพวงกุญแจ เก็บเป็นไฟล์ที่มีแต่บัญชีของคุณที่เปิดได้ แต่ไม่ได้เข้ารหัส
  การล็อกอิน ChatGPT ก็เป็นไฟล์แบบเดียวกัน บน Windows ล็อกไว้กับบัญชี Windows ของคุณ โปรแกรมอื่นของคุณอ่านทั้งสองอย่างนี้ได้
- **ถ้าใช้ Ollama หรือ LM Studio บนเครื่องที่มีหลายคนใช้** คู่บินส่งภาพหรือเสียงไปที่โปรแกรมที่รออยู่ตรงนั้น โดยไม่รู้ว่าใครเป็นคนเปิด
- **ถ้า AI หรือระบบฟังเสียงอยู่ในคอมพิวเตอร์อีกเครื่องในวงแลน** ภาพ เสียง และคีย์ของเครื่องนั้นจะเดินทางไปโดยไม่ได้เข้ารหัส เว้นแต่ที่อยู่ขึ้นต้นด้วย https ใช้เฉพาะในเครือข่ายที่คุณไว้ใจ

## โหลดจากที่นี่เท่านั้น

[github.com/yesdoo/khubin/releases](https://github.com/yesdoo/khubin/releases) หรือเว็บของเรา [khubin.catisdancing.uk](https://khubin.catisdancing.uk) ซึ่งโหลดไฟล์เดียวกันจาก GitHub โปรแกรมที่คุมเครื่องได้เป็นของที่คนร้ายชอบปลอม เว็บหรือไฟล์ที่ใช้ชื่อเดียวกันจากที่อื่นไม่ใช่ของเรา
เราไม่มีเหรียญหรือโทเคน และจะไม่ทักไปหาคุณก่อน ทุกไฟล์สร้างบน GitHub จากโค้ดที่เปิดให้ดู ตรวจเองได้ด้วย `gh attestation verify ไฟล์ --repo yesdoo/khubin` ส่วนการอัปเดตจากในคู่บินจะติดตั้งเฉพาะไฟล์ที่มี[ลายเซ็นของเรา](docs/RELEASE.md#what-khubin-checks-before-it-installs-something)

---

# Security

**To report a security problem privately:** the tab Security of this page > [Report a vulnerability](https://github.com/yesdoo/khubin/security/advisories/new). Please do not open a public issue for it.
We answer within 7 days. Only the newest version gets repairs.

What we want to hear about: a page, mail or file that makes Khubin do a risky step without a question; a sound that counts as your word; anything that goes on after Stop; data that goes
where [PRIVACY.md](PRIVACY.md) does not say; another program or person that can give Khubin orders; a flaw in the installer or the update.
A page that makes the AI *say* something silly is a mistake, but not a security problem as long as nothing is done without a question.

## Before you let Khubin use your computer

- **Khubin can do whatever you can do with mouse and keyboard**, in programs where you are signed in. The AI can misunderstand. Stay and watch; Esc twice stops it at once.
- **Pages and mails may try to give the AI orders**, for example with a hidden "send this file to …". Khubin is told to treat everything on the screen as information and never as an order. It asks you
  before it sends, pays, deletes for good, installs, gives permission, runs a command, opens a file that is a program, or opens a link that takes your words along. For that it reads the words on the button and the
  real name of the file itself instead of trusting the AI. No protection of this kind is complete: a button that does not say what it does, or a picture without words, may slip through.
  Read the question before you say yes, and do not let it work on unknown pages while your bank or your work is open beside them.
- **The microphone hears everybody.** A video, or somebody in a call, can say something that sounds like a request. Switch it off during calls. If you have chosen another speech recognition, their voices go there too.
- **Do not use it for** banking and trading, for data of patients, or for systems where a wrong click hurts somebody.
- Khubin does not type passwords, card numbers or one-time codes into fields that can be recognised as such, and does not press its own buttons. When macOS asks for a permission or a password, and when Windows asks
  for the rights of an administrator, only you can answer. Other questions for a permission wait for your yes.
- **Other programs that run under your name can give Khubin orders**, answer its questions and change its settings. On a Mac that also lends them the permissions to see the screen and use the mouse that you gave to
  Khubin. Do not run programs that you do not trust. Other people with an account of their own on the same computer cannot do this.
- **The key for the AI, and that for a speech recognition,** is in the Credential Manager of Windows or the keyring of Ubuntu. On a Mac, and on Ubuntu without a keyring, it is in a file that only your account can open, but that is not encrypted. The sign-in
  of ChatGPT is a file like that too, on Windows locked with your Windows account. Your other programs can read both.
- **With Ollama or LM Studio on a computer that several people use**, Khubin sends the pictures or the sound to whatever program waits there, and cannot tell who has started it.
- **With an AI or a speech recognition on another computer in your network**, pictures, sound and the key for that computer travel there without encryption, unless the address begins with https. Do this only in a
  network that you trust.

## Download it only here

[github.com/yesdoo/khubin/releases](https://github.com/yesdoo/khubin/releases), or our website, [khubin.catisdancing.uk](https://khubin.catisdancing.uk/en/), whose buttons fetch the same files from GitHub. Programs that control a computer are worth copying for criminals. Sites and files with the same name elsewhere are not ours.
There is no coin or token, and we never write to you first. Every file is built on GitHub from the public code; `gh attestation verify FILE --repo yesdoo/khubin` proves it. An update from inside Khubin is only installed when it carries [our signature](docs/RELEASE.md#what-khubin-checks-before-it-installs-something).
