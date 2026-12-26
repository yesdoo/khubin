# Making a release

For the owner of the project. Everything is built, tried and signed by GitHub from the public code (`.github/workflows/release.yml`); what is left for a person
is the key, the decision, and a last look.

## Once

1. **The key for updates.** On your own computer:

       python3 -m venv ~/khubin-tools && ~/khubin-tools/bin/pip install cryptography
       ~/khubin-tools/bin/python tools/release_key.py ~/khubin-release-key

   It writes the public half into `khubin/update.py` and `install.sh`: commit both. Keep the file in two places that are not on the internet. Whoever has it can
   send every Khubin a program; when it is lost, nobody gets an update any more.
2. **GitHub**, Settings > Environments > New environment `release`: yourself under *Required reviewers*, and under *Deployment branches and tags* only tags `v*`. Then

       gh secret set UPDATE_KEY --env release < ~/khubin-release-key

3. The certificates for [Mac](../packaging/mac/README.md) and Windows (the top of `.github/workflows/windows.yml`), if there are any. Without them both systems warn people, and a Mac asks
   for all permissions again after every update.
4. Settings > Rules: only you may make tags `v*`.
5. Switch on Settings > General > *Discussions* and Settings > Advanced Security > *Private vulnerability reporting*. README, SECURITY.md and the site send people there, and both links lead
   nowhere as long as they are off.

## Each time

1. The new version in `khubin/__init__.py`, always in the form `1.2.3`: programs compare the numbers. One or two sentences about it in `packaging/news.json`, Thai and English: people read them in
   the settings before they press "Update".
2. `python tools/check_release.py` says nothing, and [the tests](../.github/workflows/tests.yml) are green on `main`.
3. `git tag v1.2.3 && git push origin v1.2.3`. After about an hour GitHub asks you to agree to `release`, and then a **draft** is on the page with the releases.
4. Download the files from the draft, try the one for your computer, read the notes, press **Publish**. Leave "Set as the latest release" on, and "pre-release" off: programs and the links in
   the README ask for the *latest* release, and a pre-release never is. Every release has to have the files for all systems.
5. From then on every Khubin finds it within a day.

Something is wrong with it? `gh release edit v1.2.3 --draft` takes it off the page: GitHub then calls the one before it the latest again, and nobody else is offered the bad one.
Those who have it already do not go back by themselves: an older version is never installed. They need a new one with a higher number.

## What Khubin checks before it installs something

`latest.json` in the release names each file with its size and SHA-256, and carries an Ed25519 signature. Khubin takes the file only when the signature belongs to a key in `khubin/update.py`,
the version is higher than its own, and size and checksum fit. A Mac also compares the app with the one that runs: same identifier, same certificate. Whoever can write to the page with the
releases, but does not have the key, cannot get anything installed.
