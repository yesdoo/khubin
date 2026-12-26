# คู่บินบน Ubuntu / on Ubuntu

**ต้องมี** Ubuntu 24.04 ที่เข้าเครื่องแบบ “Ubuntu on Xorg” (ในหน้าล็อกอิน กดชื่อของคุณ แล้วเลือกจากรูปเฟืองมุมขวาล่าง) Ubuntu 25.10 ขึ้นไปไม่มีแบบนี้แล้ว จึงยังใช้ไม่ได้

**You need** Ubuntu 24.04, logged in with "Ubuntu on Xorg" (click your name on the login screen, then the gear at the bottom right). Ubuntu 25.10 and later no longer has it, so Khubin does not run there yet.

```bash
git clone https://github.com/yesdoo/khubin && cd khubin && ./install.sh
```

ทุกอย่างลงในโฟลเดอร์บ้านของคุณ ราว 1.3 GB <!-- CHECK: less now, without Claude Code --> ไม่ต้องใช้สิทธิ์ผู้ดูแลระบบ อัปเดตด้วยคำสั่งเดิม ลบออกด้วย `./install.sh --uninstall` ถ้ามีอะไรใช้ไม่ได้ `khubin doctor` จะบอกว่าต้องแก้ตรงไหน

Everything goes into your home folder, about 1.3 GB, without administrator rights. The same command updates it, `./install.sh --uninstall` removes it, and `khubin doctor` says what is missing.

เปิด “Khubin” จากเมนูโปรแกรม หรือกด **Super+J** / Open "Khubin" from the menu, or press **Super+J**.
