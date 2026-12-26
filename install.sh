#!/bin/bash
# Installs Khubin for the person who runs it. No administrator rights, nothing outside your home folder.
# ./install.sh              install or update
# ./install.sh --uninstall  remove it again (your settings stay unless you add --all)
# It may be run again at any time. When something fails on the way, an older version stays as it was.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
HERE=$PWD
DATA=${XDG_DATA_HOME:-$HOME/.local/share}
APP=$DATA/khubin
BIN=$HOME/.local/bin
say() { printf '\033[1m%s\033[0m\n' "$*"; }

if [ "${1:-}" = "--uninstall" ]; then
  [ -x "$BIN/khubin" ] && "$BIN/khubin" quit 2>/dev/null || true
  rm -f "$BIN/khubin" "$DATA/applications/khubin.desktop" "${XDG_CONFIG_HOME:-$HOME/.config}/autostart/khubin.desktop"
  rm -f "$DATA"/icons/hicolor/scalable/apps/khubin.svg
  rm -rf "$APP" "${XDG_CACHE_HOME:-$HOME/.cache}/khubin"
  [ "${2:-}" = "--all" ] && rm -rf "${XDG_CONFIG_HOME:-$HOME/.config}/khubin" "${XDG_STATE_HOME:-$HOME/.local/state}/khubin"
  say "Khubin is removed. / ลบคู่บินออกแล้ว"
  exit 0
elif [ $# -gt 0 ]; then
  sed -n '3,4s/^# //p' "$HERE/install.sh"
  exit 2
fi

say "1/4  Checking this computer / ตรวจเครื่อง"
PY=/usr/bin/python3
$PY - <<'PY' || { echo "Khubin needs Ubuntu 24.04 or newer with GNOME. Missing packages can be installed with: / แพ็กเกจที่ขาด ติดตั้งได้ด้วย:"; echo "  sudo apt install python3-venv python3-gi python3-dbus python3-pil gir1.2-gtk-3.0 gir1.2-webkit2-4.1 gir1.2-atspi-2.0"; exit 1; }
import sys
assert sys.version_info >= (3, 12), "Python 3.12 or newer is needed"
import dbus, ensurepip, PIL, gi         # ensurepip comes with python3-venv; the module venv is always there, but of no use without it
for name, version in (("Gtk", "3.0"), ("WebKit2", "4.1"), ("Atspi", "2.0")):
    gi.require_version(name, version)
PY

say "2/4  Installing / ติดตั้ง"
trap 'say "Not finished, see above. Run ./install.sh again when that is put right. / ยังไม่เสร็จ ดูข้อความด้านบน แก้แล้วรัน ./install.sh อีกครั้ง"' ERR
NEW=$APP/app.new
mkdir -p "$APP" "$BIN" "$DATA/applications" "$DATA/icons/hicolor/scalable/apps"
rm -rf "$NEW"
mkdir "$NEW"
cp -r "$HERE/khubin" "$HERE/requirements.txt" "$HERE/tools" "$NEW/"
find "$NEW" -name __pycache__ -type d -prune -exec rm -rf {} +
# An environment without pip is of no use: python3-venv was missing when it was made, or Ubuntu has a newer Python by now.
"$APP/venv/bin/python" -m pip --version >/dev/null 2>&1 || $PY -m venv --clear --system-site-packages "$APP/venv"
"$APP/venv/bin/python" -m pip install --quiet --disable-pip-version-check -r "$NEW/requirements.txt"

say "3/4  Fetching the speech and button-reading models / โหลดโมเดลฟังเสียงและอ่านปุ่ม"
MISSING=
for t in "$NEW"/tools/fetch_*.py; do
  "$APP/venv/bin/python" "$t" || { [ $? != 130 ] || exit 130; MISSING=yes; }        # 130: Ctrl+C
done

say "4/4  Adding the program to your menu / เพิ่มเข้าเมนูโปรแกรม"
"$BIN/khubin" quit >/dev/null 2>&1 || true              # the older version, if it is running
rm -rf "$APP/app"
mv "$NEW" "$APP/app"
cat > "$BIN/khubin" <<EOF
#!/bin/sh
cd /                    # Python would load what lies in the folder one happens to be in: another version, or somebody else's json.py
export PYTHONPATH="$APP/app" KHUBIN_LAUNCHER="$BIN/khubin"
exec "$APP/venv/bin/python" -m khubin "\$@"
EOF
chmod 755 "$BIN/khubin"
cp "$HERE/khubin/ui/icons/khubin.svg" "$DATA/icons/hicolor/scalable/apps/khubin.svg"
cat > "$DATA/applications/khubin.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Khubin
GenericName=Voice and text control
GenericName[th]=สั่งคอมด้วยเสียงหรือพิมพ์
Comment=Run your desktop by talking or typing
Comment[th]=บอกสิ่งที่อยากให้ทำ แล้วดูคู่บินทำให้
Exec="$BIN/khubin"
Icon=khubin
Terminal=false
Categories=Utility;Accessibility;
Keywords=voice;ai;assistant;control;สั่งงาน;เสียง;ผู้ช่วย;
StartupNotify=false
EOF
update-desktop-database "$DATA/applications" 2>/dev/null || true
gtk-update-icon-cache -q "$DATA/icons/hicolor" 2>/dev/null || true
echo
if [ -n "${DISPLAY:-}" ]; then "$BIN/khubin" doctor || true; fi
echo
case ":$PATH:" in
  *":$BIN:"*) ;;
  *) echo "The command “khubin” works in terminals after you have logged in again. / คำสั่ง khubin ใช้ในเทอร์มินัลได้หลังล็อกอินเครื่องใหม่" ;;
esac
if [ -n "$MISSING" ]; then
  say "Installed, but a model is still missing, see above. Run ./install.sh again later. / ติดตั้งแล้ว แต่ยังขาดโมเดล ดูข้อความด้านบน แล้วรัน ./install.sh อีกครั้งภายหลัง"
  exit 1
fi
say "Done. Open “คู่บิน” from the menu, or press Super+J once it runs. / เสร็จแล้ว เปิด “คู่บิน” จากเมนู หรือกด Super+J"
