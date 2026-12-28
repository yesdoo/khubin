# Making a release

For the owner of the project. Everything is built, tried and signed by GitHub from the public code (`.github/workflows/release.yml`); what is left for a person
is the key, the decisions, and a last look.

## ก่อนปล่อยรุ่นแรก: สิ่งที่เจ้าของต้องทำเอง

ทำตามลำดับนี้ ข้อ 1–5 ทำครั้งเดียว วิธีทำแต่ละข้ออยู่ใต้หัวข้อ [Once](#once) และ [Each time](#each-time)

1. **ตัดสินใจเรื่องใบรับรองของ Mac** จะสร้างเอง (ฟรี ผู้ใช้ต้องกด "ยืนยันจะเปิด" หนึ่งครั้ง) หรือของ Apple (ปีละ 99 ดอลลาร์ ชื่อจริงของเจ้าของจะเปิดเผย) ต้องเลือกก่อนรุ่นแรก เพราะเปลี่ยนทีหลังทุกคนต้องอนุญาตสิทธิ์ใหม่ทั้งหมด
   ส่วนของ Windows ไม่มีก็ปล่อยได้ ค่อยเพิ่มทีหลังได้
2. **สร้างกุญแจสำหรับอัปเดต** บนเครื่องของคุณเอง แล้วเก็บสำเนาไว้สองที่ที่ไม่ได้ต่ออินเทอร์เน็ต ถ้าหาย จะไม่มีใครได้อัปเดตอีก ถ้าถูกขโมย คนอื่นส่งโปรแกรมเข้าเครื่องผู้ใช้ทุกคนได้
3. **ตั้งค่าใน GitHub** ห้องเก็บกุญแจ `release` และ `mac-signing` ที่ต้องรอคุณกดอนุมัติ, ให้คุณคนเดียวสร้างแท็ก `v*` ได้, เปิด Discussions และเปิดช่องทางแจ้งช่องโหว่แบบส่วนตัว
4. **ดูที่อยู่ติดต่อ** อีเมลใน `CODE_OF_CONDUCT.md`, `README.md` และ `README.th.md` ต้องเป็นอันที่คุณอ่านจริง และดูว่ารับปากได้ไหมว่าจะตอบเรื่องความปลอดภัยใน 7 วัน (`SECURITY.md`) ถ้าไม่ได้ให้แก้
5. **ลองกับบัญชีจริง** เชื่อมต่อ AI แต่ละแบบด้วยบัญชีหรือคีย์ของคุณเองสักครั้ง และอ่านกับยอมรับเงื่อนไข "Sign in with ChatGPT" ของ OpenAI ด้วยตัวเอง ที่ผ่านมาส่วนใหญ่ลองแต่กับ AI จำลอง
   แล้วไปที่การตั้งค่า > เสียง เลือก OpenRouter และ OpenAI อย่างละครั้ง ประโยคทดสอบต้องผ่าน เพราะไม่มีใครเคยลองว่า OpenAI ฟังไทยได้จริง ถ้าไม่ผ่าน ให้เอาเจ้านั้นออกจาก `HEARERS` (`first_words.py`), `WHO` (`hearers.py`) และตารางใน `PRIVACY.md` ก่อนปล่อย
6. **อ่านหน้าแรก** `README.md` และ `README.th.md` กับหน้าของรุ่นนี้ `packaging/notes.md` ย่อหน้าสีเทาใต้ชื่อโปรแกรม ("นี่คือรุ่นทดลองรุ่นแรก…") บอกว่าอะไรลองแล้วและอะไรยังไม่ได้ลอง ต้องเป็นความจริง
7. **สั่งปล่อย** ติดแท็ก กดอนุมัติเมื่อ GitHub ถาม โหลดไฟล์จากฉบับร่างมาลองบนเครื่องจริง แล้วกด **Publish** ก่อนกดปุ่มนี้ยังไม่มีใครเห็นอะไร

## Before the first release: what only the owner can do

In this order; 1 to 5 only once. How each is done stands under [Once](#once) and [Each time](#each-time).

1. **Decide about the certificate for the Mac**: one of your own (free, people click "Open Anyway" once) or one from Apple (99 USD a year, your legal name becomes public). Before the first
   release, because changing over later costs everybody all their permissions. For Windows there need not be one, and it can come later.
2. **Make the key for updates** on your own computer, and keep it in two places that are not on the internet.
3. **Set up GitHub**: the environments `release` and `mac-signing`, which wait for your yes, tags `v*` only by you, Discussions, and private vulnerability reporting.
4. **Look at where people reach you**: the address in `CODE_OF_CONDUCT.md`, `README.md` and `README.th.md` has to be one that you really read. And `SECURITY.md` promises an answer within 7 days: keep it or change it.
5. **Try it with real accounts**: connect each kind of AI once with an account or a key of yours, and read and accept OpenAI's terms for "Sign in with ChatGPT" yourself. So far most of
   them have only been tried with a pretended AI. Then choose OpenRouter and OpenAI once each in Settings > Voice: the test sentence has to succeed, because nobody has seen yet that OpenAI hears Thai. One that fails comes out of `HEARERS` (`first_words.py`),
   `WHO` (`hearers.py`) and the tables in `PRIVACY.md` before the release.
6. **Read the front pages**, `README.md` and `README.th.md`, and the page of this release, `packaging/notes.md`. The grey paragraph below the name ("This is a first preview…") says what has been tried
   and what has not: it has to be true.
7. **Release it**: the tag, your yes when GitHub asks, a try of the files from the draft on a real computer, and **Publish**. Nobody sees anything before that button.

## Once

The commands need [GitHub's program `gh`](https://cli.github.com), signed in as you (`gh auth login`), and are typed in the folder of the project.

1. **The key for updates.**

       python3 -m venv ~/khubin-tools && ~/khubin-tools/bin/pip install cryptography
       ~/khubin-tools/bin/python tools/release_key.py ~/khubin-release-key

   It writes the public half into `khubin/update.py` and `install.sh`: commit both. The file `~/khubin-release-key` never goes into the project. Whoever has it can
   send every Khubin a program; when it is lost, nobody gets an update any more.
2. **The environment `release`**: on GitHub, Settings > Environments > New environment. Yourself under *Required reviewers* (and *Prevent self-review* off, or you cannot agree to your own release), and under
   *Deployment branches and tags* > *Selected branches and tags* one rule: a tag, `v*`. Then the key:

       gh secret set UPDATE_KEY --env release -R yesdoo/khubin < ~/khubin-release-key

3. **The certificate for the Mac**: [packaging/mac/README.md](../packaging/mac/README.md), with the environment `mac-signing`, made like `release`. Without one, a Mac asks people for all permissions again after every update.
   **For Windows**, when you have one: [packaging/win/README.md](../packaging/win/README.md), environment `windows-signing`. Without one, Windows warns people.
   All secrets belong to these environments, none to the repository itself.
4. Settings > Rules > Rulesets > New tag ruleset for `v*`: restrict creations, updates and deletions, and only you on the bypass list.
5. Switch on Settings > General > *Discussions* and Settings > Advanced Security > *Private vulnerability reporting*. README, SECURITY.md and the site send people there, and both links lead
   nowhere as long as they are off.

## Each time

1. The new version in `khubin/__init__.py`, always in the form `1.2.3`: programs compare the numbers. The same number and one or two sentences about it in `packaging/news.json`, Thai and English: people read them in
   the settings before they press "Update". What it brings, and what has not been tried, in `packaging/notes.md`: that stands on the page of the release, above the list of changes that GitHub adds.
2. `python3 tools/check_release.py` says nothing. Commit, and bring it to `main`.
3. The rehearsal: `gh workflow run release.yml --ref main -R yesdoo/khubin`. It builds and tries everything, up to a quarter of an hour of a person's day with the finished program on two Macs and three PCs, and makes no draft.
   It takes one to two hours. When a job was only cancelled or has waited too long for a Mac: *Re-run failed jobs*.
4. `git tag v1.2.3 && git push origin v1.2.3`. The same runs again, now with the certificates. GitHub asks you to agree up to three times (a mail comes each time): soon after the start for `windows-signing` and `mac-signing`,
   if you have made them, and at the end for `release`. Before that last yes, look at the pictures of the walks (`walk-…` at the bottom of the page of the run).
   If anything has failed there is no draft.
5. A **draft** is on the page with the releases. Download the files from it, try the one for your computer, read the notes, press **Publish**. Leave "Set as the latest release" on, and "pre-release" off: programs and the links in
   the README ask for the *latest* release, and a pre-release never is. Every release has to have the files for all systems.
6. From then on every Khubin finds it within a day.

The tag was wrong, or the draft is no good? As long as nothing is published: delete the draft on the page, then `git push --delete origin v1.2.3 && git tag -d v1.2.3`, repair, and tag again.

Something is wrong with a published one? `gh release edit v1.2.3 --draft -R yesdoo/khubin` takes it off the page: GitHub then calls the one before it the latest again, and nobody else is offered the bad one.
Those who have it already do not go back by themselves: an older version is never installed. They need a new one with a higher number.

## What Khubin checks before it installs something

`latest.json` in the release names each file with its size and SHA-256, and carries an Ed25519 signature. Khubin takes the file only when the signature belongs to a key in `khubin/update.py`,
the version is higher than its own, and size and checksum fit. A Mac also compares the app with the one that runs: same identifier, same certificate. Whoever can write to the page with the
releases, but does not have the key, cannot get anything installed.
