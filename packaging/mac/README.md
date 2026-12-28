# The download for the Mac

`Khubin-mac.dmg` is made by `.github/workflows/mac.yml`, in four jobs: `build.py` puts the app together, `sign_release.sh` signs it,
`make_dmg.py` makes the disk image, and `tests/real/mac_app.py` meets it as a person's Mac does, on macOS 15, 26 and 27. A pull request that
changes any of this runs all of it, without the certificate. The job with the certificate runs no code of others.
Before a release `tests/real/mac_use.py` also works with it as a person does, on macOS 15 and 26.

    python3 packaging/mac/build.py && packaging/mac/sign.sh dist/Khubin.app -       # on a Mac with Xcode 26 and uv

## What is in the app

    Khubin.app/Contents/
        MacOS/Khubin                      launcher.c: Python itself in a program file of ours, and the only one there is
        Frameworks/libpython3.12.dylib
        Resources/app/khubin              our own code
        Resources/python                  the standard library and the packages of requirements.txt
        Resources/licences                made by packaging/licences.py, which stops the build when something may not be passed on

`sys.executable` is `MacOS/Khubin`, so `[host.python(), "-m", "khubin.driver"]` starts the same program again, and the person allows one
program once. It runs `khubin` and `-m khubin.…`, and nothing else: no `-c`, no script, no `multiprocessing`. Nothing may be written into the app,
or its signature is broken. A new package goes into `requirements.in` and, when it is loaded at run time, into `PACKAGES` in `khubin/host/mac_check.py`.

    /Applications/Khubin.app/Contents/MacOS/Khubin -m khubin.host.mac_check        # is this one whole, and what may it do?

## The certificate

macOS writes down what a person allows together with the identifier `io.github.yesdoo.khubin` and the certificate. **Both have to stay the same for
ever.** Signed ad hoc, or with another certificate, every update takes away the right to see the screen and to use the mouse, and the switches in
System Settings still stand on.

**One of our own** costs nothing. People have to click "Open Anyway" in System Settings once.

1. On the owner's computer: `packaging/mac/make_certificate.sh ~/khubin-certificate`. Keep that folder in two places that are not on the internet.
2. GitHub, Settings > Environments > New environment `mac-signing`: the owner as reviewer, only tags `v*`. The secrets go into this environment, never into those
   of the repository, which every workflow on every branch can read:

       gh secret set MAC_CERT_P12 --env mac-signing -R yesdoo/khubin < ~/khubin-certificate/khubin.p12.base64
       gh secret set MAC_CERT_PASSWORD --env mac-signing -R yesdoo/khubin < ~/khubin-certificate/password.txt

3. Copy `certificate.sha256` into this folder. From then on nothing can be released with another certificate, or without one.

**One from Apple** (Developer Program, 99 USD a year; the legal name of its owner becomes public) takes that click away. Changing over later costs
everybody their permissions once, so decide before the first release. No Mac is needed:

    openssl req -new -newkey rsa:2048 -nodes -keyout devid.key -out devid.csr -subj "/CN=Khubin"
    # developer.apple.com > Certificates > + > Developer ID Application > G2 Sub-CA: upload devid.csr, fetch the .cer, and Apple's DeveloperIDG2CA.cer
    openssl x509 -inform DER -in developerID_application.cer -out devid.pem; openssl x509 -inform DER -in DeveloperIDG2CA.cer -out g2.pem
    openssl pkcs12 -export -inkey devid.key -in devid.pem -certfile g2.pem -out devid.p12 -keypbe PBE-SHA1-3DES -certpbe PBE-SHA1-3DES -macalg sha1

`MAC_CERT_P12` is the base64 text of `devid.p12`, and `certificate.sha256` the output of `openssl x509 -in devid.pem -outform DER | shasum -a 256`. For
notarising, App Store Connect > Users and Access > Integrations > Team Keys (role Developer) gives `MAC_NOTARY_KEY` (base64 of the .p8),
`MAC_NOTARY_KEY_ID` and `MAC_NOTARY_ISSUER`. `sign_release.sh` sees by itself which kind of certificate it has. Apple's certificates end after some years;
a new one of the same team keeps the permissions, because the rule then names the team. `certificate.sha256` changes with it.

Without any of this the app is signed ad hoc, with a warning. That is for trying it out.
