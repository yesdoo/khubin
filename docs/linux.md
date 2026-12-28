# คู่บินบน Ubuntu / on Ubuntu

[English below](#on-ubuntu)

**ต้องมี** Ubuntu 24.04 ที่เข้าเครื่องแบบ “Ubuntu on Xorg” (ในหน้าล็อกอิน กดชื่อของคุณ แล้วเลือกจากรูปเฟืองมุมขวาล่าง) Ubuntu 25.10 ขึ้นไปไม่มีแบบนี้แล้ว จึงยังใช้ไม่ได้

เปิดเทอร์มินัล (Ctrl+Alt+T) แล้ววางบรรทัดนี้

```bash
wget -qO- https://github.com/yesdoo/khubin/releases/latest/download/install.sh | bash
```

ไม่ต้องใช้สิทธิ์ผู้ดูแลระบบ ทุกอย่างอยู่ในโฟลเดอร์ส่วนตัวของคุณ (home) ราว 190 MB ไม่กี่นาทีก็เสร็จ แล้วเปิด “Khubin” จากเมนูโปรแกรม หรือกด **Super+J** เมื่อคู่บินเปิดอยู่

ระบบฟังเสียง (680 MB) คู่บินจะโหลดเองครั้งเดียวหลังคุณกด “เริ่มเลย” ระหว่างนั้นพิมพ์สั่งได้เลย หรือจะไว้โหลดทีหลังก็ได้

- **อัปเดต** ในคู่บิน: เมนู **⋮** > **อัปเดตเป็นรุ่น …** หรือรันบรรทัดเดิมอีกครั้ง ถ้ามีอะไรไม่สำเร็จระหว่างทาง รุ่นเดิมยังใช้ได้
- **มีอะไรใช้ไม่ได้** รัน `khubin doctor` จะบอกว่าต้องแก้ตรงไหน
- **ลบออก** กด **เลิกเชื่อมต่อ** ทั้งในการตั้งค่า > AI และในการตั้งค่า > เสียง > เปลี่ยน ก่อน ไม่อย่างนั้นคีย์จะยังอยู่ในพวงกุญแจของเครื่อง แล้วรันบรรทัดข้างล่าง เติม ` --all` ต่อท้ายถ้าต้องการลบการตั้งค่าด้วย

```bash
bash ~/.local/share/khubin/current/app/install.sh --uninstall
```

---

# On Ubuntu

**You need** Ubuntu 24.04, logged in with "Ubuntu on Xorg" (click your name on the login screen, then the gear at the bottom right). Ubuntu 25.10 and later no longer has it, so Khubin does not run there yet.

Open a terminal (Ctrl+Alt+T) and paste this line:

```bash
wget -qO- https://github.com/yesdoo/khubin/releases/latest/download/install.sh | bash
```

It needs no administrator rights. Everything goes into your home folder, about 190 MB, in a few minutes at most. Then open "Khubin" from the menu with your programs,
or press **Super+J** while Khubin runs.

Khubin fetches its speech recognition (680 MB) by itself, once, after you have pressed "Start". Meanwhile you can type, and you can put it off.

- **Update** inside Khubin: the menu **⋮** > **Update to version …**, or run the same line again. If something goes wrong on the way, the old version still works.
- **Something does not work?** `khubin doctor` says what to do.
- **Remove it**: first press **Disconnect** in Settings > AI and in Settings > Voice > Change, or the keyring keeps your keys. Then run the line below. Add ` --all` if your settings should go too.

```bash
bash ~/.local/share/khubin/current/app/install.sh --uninstall
```

What goes where: the program and the models in `~/.local/share/khubin`, the command in `~/.local/bin`, settings in `~/.config/khubin`, the log in `~/.local/state/khubin`.
The script checks that what it fetches carries [our signature](RELEASE.md#what-khubin-checks-before-it-installs-something) before it unpacks anything.
