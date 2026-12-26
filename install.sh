#!/bin/bash
# Installs Khubin on Ubuntu for the person who runs it. No administrator rights, nothing outside your home folder.
#   wget -qO- https://github.com/yesdoo/khubin/releases/latest/download/install.sh | bash
# ./install.sh              install or update: from the folder it lies in, or, when it is alone, the newest release
# ./install.sh --uninstall  remove it again (your settings stay unless you add --all)
# It may be run again at any time. A new version gets a folder of its own, and the older one stays in use until all of it is there.
#
# Khubin itself updates in two steps (khubin/host/installer_linux.py): --prepare makes that folder and says where it is, --switch FOLDER PID
# waits for the process to end, puts the folder in its place and starts Khubin again.
set -euo pipefail

SITE=https://github.com/yesdoo/khubin/releases
KEYS=""                 # the same as KEYS in khubin/update.py; tools/release_key.py writes both
DATA=${XDG_DATA_HOME:-$HOME/.local/share}
CONFIG=${XDG_CONFIG_HOME:-$HOME/.config}
APP=$DATA/khubin
BIN=$HOME/.local/bin
PY=/usr/bin/python3        # always with -I: this is run in the folder of the downloads, and a json.py that lies there would be taken for Python's own
AGAIN="wget -qO- $SITE/latest/download/install.sh | bash"
TEMP= NEW=

say() { printf '\033[1m%s\033[0m\n' "$*"; }

check() {
  $PY -I - <<'PY' || { echo "Khubin needs Ubuntu 24.04 with its usual desktop. Missing packages can be installed with: / แพ็กเกจที่ขาด ติดตั้งได้ด้วย:"; echo "  sudo apt install python3-gi python3-dbus python3-pil gir1.2-gtk-3.0 gir1.2-webkit2-4.1 gir1.2-atspi-2.0"; exit 1; }
import sys
assert sys.version_info >= (3, 12), "Python 3.12 or newer is needed"
import dbus, PIL, gi
for name, version in (("Gtk", "3.0"), ("WebKit2", "4.1"), ("Atspi", "2.0")):
    gi.require_version(name, version)
PY
}

# The newest release, unpacked in a folder for a moment. What does not carry our signature is not unpacked.
download() {
  TEMP=$(mktemp -d)
  local have
  have=$(sed -n 's/^__version__ = "\([0-9.]*\)"$/\1/p' "$APP/current/app/khubin/__init__.py" 2>/dev/null || true)
  $PY -I - "$SITE" "$KEYS" "$TEMP" "$have" <<'PY' || { echo "Nothing was installed. / ยังไม่ได้ติดตั้งอะไร"; exit 1; }
import base64, hashlib, json, subprocess, sys, tarfile, urllib.request
from pathlib import Path
site, keys, folder, have = sys.argv[1], sys.argv[2].split(), Path(sys.argv[3]), sys.argv[4]
try:
    with urllib.request.urlopen(f"{site}/latest/download/latest.json", timeout=30) as answer:
        outer = json.load(answer)
    text = outer["release"].encode()
    (folder / "text").write_bytes(text)
    for key in keys:
        (folder / "key").write_text("-----BEGIN PUBLIC KEY-----\n" + base64.b64encode(bytes.fromhex("302a300506032b6570032100" + key)).decode() + "\n-----END PUBLIC KEY-----\n")
        for signature in outer["signatures"]:
            (folder / "signature").write_bytes(bytes.fromhex(signature))
            if subprocess.run(["openssl", "pkeyutl", "-verify", "-pubin", "-inkey", folder / "key", "-rawin", "-in", folder / "text", "-sigfile", folder / "signature"],
                              capture_output=True).returncode == 0:
                break
        else:
            continue
        break
    else:
        sys.exit("The release does not carry our signature. / ไฟล์นี้ไม่มีลายเซ็นของเรา")
    release = json.loads(text)
    number = lambda version: [int(n) for n in version.split(".")]
    if have and number(release["version"]) < number(have):
        sys.exit(f"You have version {have} already, which is newer than {release['version']}. / คุณมีรุ่น {have} ซึ่งใหม่กว่าอยู่แล้ว")
    file = release["files"]["linux"]
    print(f"  Khubin {release['version']}, {file['size'] / 1e6:.1f} MB")
    with urllib.request.urlopen(f"{site}/download/v{release['version']}/{file['name']}", timeout=30) as answer:
        data = answer.read(file["size"] + 1)
    if len(data) != file["size"] or hashlib.sha256(data).hexdigest() != file["sha256"]:
        sys.exit("The download is damaged. Try again. / ไฟล์ที่โหลดมาไม่ครบ ลองใหม่")
    (folder / "file").write_bytes(data)
    with tarfile.open(folder / "file") as tar:
        tar.extractall(folder, filter="data")
except OSError as e:
    sys.exit(f"No connection to GitHub: {e} / ต่อ GitHub ไม่ได้")
PY
  FROM=$TEMP/khubin
}

# A folder with the new version and a Python environment of its own. Nothing that is in use is touched.
prepare() {
  mkdir -p "$APP/versions"
  local version pip
  version=$(sed -n 's/^__version__ = "\([0-9.]*\)"$/\1/p' "$FROM/khubin/__init__.py")
  NEW=$(mktemp -d "$APP/versions/$version-XXXXXX")
  mkdir "$NEW/app"
  cp -r "$FROM/khubin" "$FROM/tools" "$FROM/install.sh" "$NEW/app/"
  # In a release there is a list with every package and its checksum, and pip itself, which Ubuntu only has in python3-venv.
  cp "$FROM/packaging/linux/requirements.txt" "$NEW/app/requirements.txt"
  find "$NEW" -name __pycache__ -type d -prune -exec rm -rf {} +
  pip=$(find "$FROM" -maxdepth 1 -name 'pip-*.whl' | head -1)
  if [ -n "$pip" ]; then
    cp "$pip" "$NEW/app/"
    $PY -I -m venv --without-pip --system-site-packages "$NEW/venv"
    pip=$NEW/app/${pip##*/}/pip
  else
    $PY -I -m venv --system-site-packages "$NEW/venv" || { echo "  sudo apt install python3-venv"; return 1; }
    pip=$(echo "$NEW"/venv/lib/python3*/site-packages/pip)
  fi
  # Also what Ubuntu happens to have in the right version: its next update may bring another one.
  "$NEW/venv/bin/python" "$pip" install --quiet --disable-pip-version-check --ignore-installed --only-binary :all: --require-hashes -r "$NEW/app/requirements.txt"
}

running() { "$BIN/khubin" status 2>/dev/null | sed -n 's/^pid  *//p' || true; }

# Asks a running Khubin to end and waits until it has, with all its helpers. $1: its process, when that has begun to end already and answers nobody any more
leave() {
  local pid=${1:-}
  [ -x "$BIN/khubin" ] || return 0
  [ -n "$pid" ] || pid=$(running)
  [ -n "$pid" ] || return 0
  "$BIN/khubin" quit >/dev/null 2>&1 || true
  for _ in $(seq 75); do kill -0 "$pid" 2>/dev/null || return 0; sleep 0.2; done
  kill -KILL "$pid" 2>/dev/null || true         # it hangs
}

put_in_place() {
  mkdir -p "$BIN" "$DATA/applications" "$DATA/icons/hicolor/scalable/apps"
  leave "${1:-}"
  ln -sfn "versions/${NEW##*/}" "$APP/current.new"
  mv -T "$APP/current.new" "$APP/current"       # in one moment: there is always a version that is whole
  cat > "$BIN/khubin.new" <<EOF
#!/bin/sh
cd /                    # Python would load what lies in the folder one happens to be in: another version, or somebody else's json.py
V=\$(readlink -f "$APP/current")
export PYTHONPATH="\$V/app" KHUBIN_LAUNCHER="$BIN/khubin"
exec "\$V/venv/bin/python" -m khubin "\$@"
EOF
  chmod 755 "$BIN/khubin.new"
  mv "$BIN/khubin.new" "$BIN/khubin"
  cp "$NEW/app/khubin/ui/icons/khubin.svg" "$DATA/icons/hicolor/scalable/apps/khubin.svg"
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
  for old in "$APP"/versions/*; do
    [ "$old" -ef "$APP/current" ] || rm -rf "$old" || true          # what a process that is still ending writes there now goes the next time
  done
}

uninstall() {
  leave
  rm -f "$BIN/khubin" "$DATA/applications/khubin.desktop" "$CONFIG/autostart/khubin.desktop" "$DATA/icons/hicolor/scalable/apps/khubin.svg"
  rm -rf "$APP" "${XDG_CACHE_HOME:-$HOME/.cache}/khubin"
  if [ "${1:-}" = "--all" ]; then rm -rf "$CONFIG/khubin" "${XDG_STATE_HOME:-$HOME/.local/state}/khubin"; fi
  say "Khubin is removed. / ลบคู่บินออกแล้ว"
}

only_one() {            # at a time. Closed again for what goes on running afterwards
  mkdir -p "$APP"
  exec 9> "$APP/lock"
  flock -n 9 || { echo "Khubin is being installed already. / กำลังติดตั้งคู่บินอยู่แล้ว" >&2; trap - EXIT; exit 1; }
}

finish() {
  local code=$?
  [ -z "$TEMP" ] || rm -rf "$TEMP"
  if [ $code != 0 ]; then
    [ -z "$NEW" ] || [ "$NEW" -ef "$APP/current" ] || rm -rf "$NEW"
    say "Not finished, see above. Run it again when that is put right. / ยังไม่เสร็จ ดูข้อความด้านบน แก้แล้วรันอีกครั้ง" >&2
  fi
}

main() {
  local here=${BASH_SOURCE[0]:-} missing= t
  FROM=
  if [ -n "$here" ] && [ -f "$here" ]; then here=$(dirname "$(readlink -f "$here")"); [ ! -f "$here/khubin/__init__.py" ] || FROM=$here; fi
  case "${1:-}" in
    --uninstall) uninstall "${2:-}"; return ;;
    --prepare) trap finish EXIT; only_one; check >&2; prepare >&2; echo "$NEW"; return ;;
    --switch)
      only_one
      NEW=$2
      trap 'setsid "$BIN/khubin" > /dev/null 2>&1 < /dev/null 9>&- &' EXIT       # whatever happens: the old version, if the new one could not be put in place
      put_in_place "$3"
      return ;;
    "") ;;
    *) printf '%s\n' "install.sh              install or update" "install.sh --uninstall  remove it again (your settings stay unless you add --all)"; exit 2 ;;
  esac
  trap finish EXIT
  only_one
  say "1/4  Checking this computer / ตรวจเครื่อง"
  check
  say "2/4  Installing / ติดตั้ง"
  [ -n "$FROM" ] || download
  prepare
  say "3/4  Fetching the speech and button-reading models / โหลดโมเดลฟังเสียงและอ่านปุ่ม"
  for t in "$NEW"/app/tools/fetch_*.py; do
    "$NEW/venv/bin/python" "$t" || { [ $? != 130 ] || exit 130; missing=yes; }          # 130: Ctrl+C
  done
  say "4/4  Adding the program to your menu / เพิ่มเข้าเมนูโปรแกรม"
  put_in_place
  echo
  if [ -n "${DISPLAY:-}" ]; then "$BIN/khubin" doctor || true; fi
  echo
  case ":$PATH:" in
    *":$BIN:"*) ;;
    *) echo "The command “khubin” works in terminals after you have logged in again. / คำสั่ง khubin ใช้ในเทอร์มินัลได้หลังล็อกอินเครื่องใหม่" ;;
  esac
  if [ -n "$missing" ]; then
    trap - EXIT
    [ -z "$TEMP" ] || rm -rf "$TEMP"
    say "Installed, but a model is still missing, see above. Run this again later: / ติดตั้งแล้ว แต่ยังขาดโมเดล ดูข้อความด้านบน แล้วรันอีกครั้งภายหลัง:"
    echo "  $AGAIN"
    exit 1
  fi
  say "Done. Open “Khubin” from the menu, or press Super+J once it runs. / เสร็จแล้ว เปิด “Khubin” จากเมนู หรือกด Super+J"
}

main "$@"; exit         # one line at the end: a download that broke off does nothing at all
