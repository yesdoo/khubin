# The downloads for Windows

`Khubin-Setup.exe` and `Khubin-Setup-arm64.exe` are made by `.github/workflows/windows.yml`: `build.py` puts the folder together, `khubin.iss` makes the
installer, `tests/real/win_setup.py` installs, updates and removes it on Windows Server 2022, 2025 and Windows 11, and before a release
`tests/real/win_use.py` works with it as a person does. A pull request that changes any of this runs it, without the certificate and without the last part.

## The certificate

Without one everything works, and that is how the first releases go out. People then see "Windows protected your PC" and have to click *More info* and
*Run anyway*, again with every version, and a PC with *Smart App Control* switched on does not start Khubin at all.

With one, GitHub signs every program file and both installers. Nothing in the project has to be changed for that, only the secrets have to be there:

1. GitHub, Settings > Environments > New environment `windows-signing`. (If a release has run before, it is there already: GitHub makes it by itself, empty and
   without any protection.) Yourself under *Required reviewers*, and only tags `v*` under *Deployment branches and tags*. Every release then waits for your yes
   before it builds for Windows.
2. One of these two pairs, as secrets **of this environment**, never of the repository: those can be read by every workflow on every branch.

   *Certum, "Open Source Code Signing in the Cloud"* (about 50 EUR a year; the real name of its owner is shown to everybody who installs Khubin). When you switch on
   their app SimplySign it shows a QR code: the text in it, `otpauth://…`, is shown only then, so keep it. It is as good as the key itself.

       gh secret set CERTUM_EMAIL --env windows-signing -R yesdoo/khubin
       gh secret set CERTUM_OTP --env windows-signing -R yesdoo/khubin

   *A certificate in a file `.pfx`*, for those who have one:

       base64 -w0 certificate.pfx | gh secret set WINDOWS_CERTIFICATE --env windows-signing -R yesdoo/khubin
       gh secret set WINDOWS_CERTIFICATE_PASSWORD --env windows-signing -R yesdoo/khubin

`build.py` ends with an error when a file is left without a signature, so a release is never half signed. Signing with Certum has not been tried yet, because nobody has such
a certificate: do it for the first time with a release that you can wait for.
