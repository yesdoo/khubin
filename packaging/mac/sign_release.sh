#!/bin/bash
# Signs Khubin.app with the certificate for releases, and has Apple check it when the certificate is from Apple. For the job "sign"
# of .github/workflows/mac.yml, the only one that sees these variables:
#
#   MAC_CERT_P12, MAC_CERT_PASSWORD                             the certificate with its key: base64 of a .p12, and its password
#   MAC_NOTARY_KEY, MAC_NOTARY_KEY_ID, MAC_NOTARY_ISSUER        only with a certificate from Apple: base64 of the .p8 of an App Store
#                                                               Connect API key, its ID, and the ID of who issued it
#
# certificate.sha256 beside this file says which certificate it has to be: macOS keeps people's permissions for this one only. As long as
# that file is not there the project has no certificate, and without these variables the app is signed ad hoc.
set -euo pipefail
APP=${1:?which app?}
HERE=$(cd "$(dirname "$0")" && pwd)
WANT=
[ ! -f "$HERE/certificate.sha256" ] || WANT=$(tr -d '[:space:]' < "$HERE/certificate.sha256" | tr 'a-f' 'A-F')
if [ -z "${MAC_CERT_P12:-}" ] || [ -z "${MAC_CERT_PASSWORD:-}" ]; then
  [ -z "$WANT" ] || { echo "::error::sign: the secrets with the certificate are missing" >&2; exit 1; }
  echo "::warning::no certificate: signed ad hoc. With the next version people have to give all permissions again"
  exec "$HERE/sign.sh" "$APP" -
fi

WORK=$(mktemp -d "${RUNNER_TEMP:-/tmp}/sign.XXXXXX")
CHAIN=$WORK/khubin.keychain-db
OLD=()
while IFS= read -r k; do OLD+=("$(sed -e 's/^ *"//' -e 's/"$//' <<< "$k")"); done < <(security list-keychains -d user)
cleanup() {
  security list-keychains -d user -s ${OLD[@]+"${OLD[@]}"} 2>/dev/null || true
  security delete-keychain "$CHAIN" 2>/dev/null || true
  rm -rf "$WORK"
}
trap cleanup EXIT

PASS=$(openssl rand -hex 24)
security create-keychain -p "$PASS" "$CHAIN"
security set-keychain-settings -lut 3600 "$CHAIN"                       # otherwise it locks itself after a few minutes
security unlock-keychain -p "$PASS" "$CHAIN"
base64 --decode <<< "$MAC_CERT_P12" > "$WORK/cert.p12"
security import "$WORK/cert.p12" -k "$CHAIN" -f pkcs12 -P "$MAC_CERT_PASSWORD" -T /usr/bin/codesign > /dev/null
rm -f "$WORK/cert.p12"
security set-key-partition-list -S apple-tool:,apple:,codesign: -s -k "$PASS" "$CHAIN" > /dev/null     # no dialog when it is used
security list-keychains -d user -s "$CHAIN" ${OLD[@]+"${OLD[@]}"}       # codesign looks for the key nowhere else

# The one certificate whose SHA-256 we expect, by its SHA-1, which is what codesign wants to hear. Apple's comes with others in its .p12, so
# as long as nobody has said which one, it is the one that has a key.
if [ -z "$WANT" ]; then
  FIRST=$(security find-identity -p codesigning "$CHAIN" | awk '$1 == "1)" { print $2; exit }')
  WANT=$(security find-certificate -a -Z "$CHAIN" | awk -v first="$FIRST" '
    /^SHA-256 hash:/ { sha256 = $3 }  /^SHA-1 hash:/ { if ($3 == first) { print sha256; exit } }')
  echo "::warning::packaging/mac/certificate.sha256 is missing. For this certificate it says $WANT"
fi
SHA1=$(security find-certificate -a -Z "$CHAIN" | awk -v want="$WANT" '
  /^SHA-256 hash:/ { sha256 = $3 }  /^SHA-1 hash:/ { if (sha256 == want) { print $3; exit } }')
[ -n "$SHA1" ] || { echo "sign: this is not the certificate in certificate.sha256 ($WANT). Whoever signs with another one takes away everybody's permissions." >&2; exit 1; }
APPLE=0
[ "$(security find-certificate -a -c "Developer ID Application" "$CHAIN" 2>/dev/null | grep -c '"labl"')" = 0 ] || APPLE=1

cp /usr/bin/true "$WORK/probe"                  # one small file first, so that trouble with the key shows itself with its own words
codesign --force --sign "$SHA1" "$WORK/probe" || { security find-identity -p codesigning "$CHAIN" >&2; exit 1; }
APPLE=$APPLE "$HERE/sign.sh" "$APP" "$SHA1"

BUNDLE_ID=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$APP/Contents/Info.plist")
if [ "$APPLE" = 0 ]; then
  RULE=$(codesign --display --requirements - "$APP" 2>/dev/null | sed -n 's/^designated => //p')
  LOWER=$(tr 'A-F' 'a-f' <<< "$SHA1")
  [ "$RULE" = "identifier \"$BUNDLE_ID\" and certificate leaf = H\"$LOWER\"" ] || { echo "sign: macOS would know the app by: $RULE" >&2; exit 1; }
  echo "==> signed with our own certificate; people have to click Open Anyway once"
  exit 0
fi

echo "==> Apple checks the app (minutes, sometimes longer)"
base64 --decode <<< "${MAC_NOTARY_KEY:?}" > "$WORK/key.p8"
ditto -c -k --keepParent "$APP" "$WORK/app.zip"
LOGIN=(--key "$WORK/key.p8" --key-id "${MAC_NOTARY_KEY_ID:?}" --issuer "${MAC_NOTARY_ISSUER:?}")
xcrun notarytool submit "$WORK/app.zip" "${LOGIN[@]}" --wait --timeout 90m --output-format json | tee "$WORK/answer.json"
STATUS=$(plutil -extract status raw -o - "$WORK/answer.json")
if [ "$STATUS" != Accepted ]; then
  xcrun notarytool log "$(plutil -extract id raw -o - "$WORK/answer.json")" "${LOGIN[@]}" >&2
  exit 1
fi
for n in 1 2 3 4 5; do                          # the ticket is not always there at once
  xcrun stapler staple "$APP" && break
  [ "$n" != 5 ] || exit 1
  sleep 20
done
spctl --assess --type execute --verbose=2 "$APP"
