#!/bin/bash
# Signs Khubin.app from the inside out. Runs Apple's tools only, and nothing that is in the app.
#
#   sign.sh Khubin.app -                          ad hoc: to try a build. Every build is then another program for macOS
#   sign.sh Khubin.app <SHA-1 of a certificate>   a certificate of our own
#   APPLE=1 sign.sh Khubin.app <SHA-1>            a "Developer ID Application" certificate, ready for notarising
#
# Not `codesign --deep`: it does not find what lies in Resources, and it gives every part the same rights.
set -euo pipefail
APP=${1:?which app?} ID=${2:?which certificate?}
HERE=$(cd "$(dirname "$0")" && pwd)
INFO=$APP/Contents/Info.plist
BUNDLE_ID=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$INFO")
MAIN=$APP/Contents/MacOS/$(/usr/libexec/PlistBuddy -c 'Print :CFBundleExecutable' "$INFO")

# The hardened runtime also without Apple: with it nobody can slip a library into Khubin through DYLD_INSERT_LIBRARIES and use the
# permissions that the person has given. It wants every library to come from the same team at Apple; a certificate of our own has
# no team, so there that rule is switched off in the entitlements.
SIGN=(--force --sign "$ID" --options runtime)
if [ "${APPLE:-0}" = 1 ]; then
  SIGN+=(--timestamp)                           # notarising asks for the time from Apple's server
  ENTITLEMENTS=$HERE/Khubin.entitlements
else
  SIGN+=(--timestamp=none)
  ENTITLEMENTS=$HERE/Khubin.selfsigned.entitlements
fi

xattr -cr "$APP"                                # "resource fork, Finder information, or similar detritus not allowed"
LIST=$(mktemp)
LOG=$(mktemp)
trap 'rm -f "$LIST" "$LOG"' EXIT
find "$APP/Contents" -type f ! -path "$MAIN" -print0 | xargs -0 file --no-dereference --mime-type --separator '::' |
  sed -n 's/:: *application\/x-mach-binary.*$//p' > "$LIST"
N=$(wc -l < "$LIST" | tr -d ' ')
[ "$N" -gt 0 ] || { echo "sign: found no program files in $APP" >&2; exit 1; }
echo "==> $N program files, then the app, as $BUNDLE_ID"
for n in 1 2 3; do                              # Apple's server for the time is asked once for each file, and now and then says nothing
  tr '\n' '\0' < "$LIST" | xargs -0 -n 25 codesign "${SIGN[@]}" 2> "$LOG" && break
  [ "$n" != 3 ] && [ "${APPLE:-0}" = 1 ] || { cat "$LOG" >&2; exit 1; }
  sleep 20
done
codesign "${SIGN[@]}" --entitlements "$ENTITLEMENTS" --identifier "$BUNDLE_ID" "$APP"
codesign --verify --deep --strict --verbose=2 "$APP"
codesign --display --requirements - "$APP" 2>/dev/null
