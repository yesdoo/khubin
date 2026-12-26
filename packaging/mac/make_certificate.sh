#!/bin/bash
# Once in the life of the project, on the owner's own computer (Linux or Mac): makes the certificate that every release for the Mac
# is signed with, until there is one from Apple.
#
#   ./make_certificate.sh ~/khubin-certificate
#
# macOS keeps the permissions people give to Khubin together with this certificate. So:
#   lost    every person has to give all permissions again with the next release
#   stolen  somebody else can make a program that macOS takes for Khubin, with its rights to see and control the Mac
# Keep the folder in two places that are not on the internet. Nothing in it but certificate.sha256 is meant for the repository.
set -euo pipefail
umask 077
DIR=${1:?which folder?}
[ ! -e "$DIR/khubin.p12" ] || { echo "There is a certificate already in $DIR. A new one would cost everybody their permissions." >&2; exit 1; }
mkdir -p "$DIR"
cd "$DIR"
cat > request.conf <<'CONF'
[req]
distinguished_name = name
prompt = no
x509_extensions = extensions
[name]
CN = Khubin Release Signing
[extensions]
basicConstraints = critical,CA:FALSE
keyUsage = critical,digitalSignature
extendedKeyUsage = critical,codeSigning
subjectKeyIdentifier = hash
CONF
# No O= in the name: with one, macOS would call the certificate "root" and not "leaf" in the rule it writes down.
openssl genrsa -out key.pem 3072 2>/dev/null
openssl req -x509 -new -key key.pem -sha256 -days 7300 -config request.conf -out certificate.pem
openssl rand -hex 24 > password.txt
# The Mac's keychain reads only the old kind of .p12; what OpenSSL 3 makes by itself is refused with "wrong password?".
openssl pkcs12 -export -inkey key.pem -in certificate.pem -name "Khubin Release Signing" -out khubin.p12 -passout file:password.txt \
  -keypbe PBE-SHA1-3DES -certpbe PBE-SHA1-3DES -macalg sha1
openssl pkcs12 -in khubin.p12 -passin file:password.txt -nokeys >/dev/null 2>&1 || { echo "the .p12 cannot be read back" >&2; exit 1; }
rm -f key.pem request.conf
print() { openssl x509 -in certificate.pem -outform DER | openssl dgst "-$1" | sed 's/.*= *//'; }
print sha256 > certificate.sha256
base64 < khubin.p12 | tr -d '\n' > khubin.p12.base64
cat <<TEXT
Made in $DIR. It is good until $(openssl x509 -in certificate.pem -noout -enddate | cut -d= -f2).

1. Repository > Settings > Environments > new environment "mac-signing":
     required reviewer: you         only tags v*
     secret MAC_CERT_P12            the text in khubin.p12.base64
     secret MAC_CERT_PASSWORD       the text in password.txt
2. Copy certificate.sha256 to packaging/mac/ in the repository: a release signed with any other certificate then fails.
3. macOS will know the app by this rule, in every version:
     identifier "<bundle id>" and certificate leaf = H"$(print sha1)"
4. Put the folder away safely, twice.
TEXT
