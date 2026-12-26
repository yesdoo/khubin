# Khubin

**Say or type what you want, and watch it done on your own screen.** For Mac, Windows and Ubuntu, in Thai and English. *Khubin* (คู่บิน) is Thai for the one who flies beside you.

> **Work in progress: there is nothing to download yet.** The links below work once the first preview is out.

[ภาษาไทย](README.th.md) · [Download](#download) · [What leaves your computer](PRIVACY.md) · [Security](SECURITY.md)

<!-- One short clip, 15 to 30 s, a real request in real time with the clock visible. Not sped up: people check. -->
![Somebody asks Khubin to find a coffee shop. It opens the browser, searches, and circles the one that is open now.](docs/images/demo.gif)

Khubin looks at the screen, moves the mouse and types, while you watch. Change your mind halfway through, take the mouse yourself, or press **Esc twice** to stop it at once.
It asks before it sends, pays or deletes something for good.

## Download

| | | You need |
|---|---|---|
| **[Mac](https://github.com/yesdoo/khubin/releases/latest/download/Khubin-mac.dmg)** | open it and drag Khubin into Applications | macOS 15 or later, M1 chip or newer |
| **[Windows](https://github.com/yesdoo/khubin/releases/latest/download/Khubin-Setup.exe)** | open it; no administrator needed ([for ARM](https://github.com/yesdoo/khubin/releases/latest/download/Khubin-Setup-arm64.exe)) | Windows 10 (22H2) or 11 |
| **[Ubuntu](docs/linux.md)** | one command | Ubuntu 24.04, logged in with "Ubuntu on Xorg" |

Khubin is free. The AI that thinks for it is not ours, so you choose one at the first start:

| | Costs | Good to know |
|---|---|---|
| **Your ChatGPT account** | nothing more, with Plus or Pro | sign in in the browser, done |
| **A key from Google Gemini** | free, or by use | the free one is slower, has a daily limit, and Google may look at your screen |
| **A key from Claude or OpenAI** | about 1 to 4 US cents a request, from 5 dollars | the account and the key take a few minutes |
| **An AI on your own computer** | nothing | for single steps only; tasks with several steps mostly fail. Needs a graphics card with 6 GB, or a Mac with 16 GB <!-- CHECK: both sizes and the sentence before them, against the dossier on local models --> |

Download Khubin only from here ([why](SECURITY.md#download-it-only-here)).

<details>
<summary><b>Your Mac says "Khubin" Not Opened</b></summary>

Khubin is new, and Apple has not checked it. You only do this once:

1. Click **Done** (not Move to Trash).
2. Open **System Settings > Privacy & Security** and scroll down to **Security**.
3. Click **Open Anyway** beside Khubin, and enter your password. The button is there for about an hour after you tried to open Khubin.

If it says that Khubin is *damaged*, the download is broken or not ours: delete it and download it again from here.
</details>

<details>
<summary><b>Windows says it protected your PC, or Edge keeps the file back</b></summary>

Khubin is new, so Windows does not know it yet.

- In Edge: **…** beside the file, then **Keep**, **Show more**, **Keep anyway**.
- In the blue window: **More info**, then **Run anyway**.
- No **Run anyway**? Then Smart App Control is on, or your PC is in S mode, and Windows lets only known programs run. Khubin does not work on this PC yet. We do not advise switching Smart App Control off.
</details>

## The first five minutes

1. **Try it.** Type "scroll down". Plain commands work at once, without an account.
2. **Connect an AI** and see who will get the pictures of your screen.
3. **Ask where something is:** "Where do I change the volume?" Khubin circles it. On a Mac you first allow it to see the screen.
4. **Let it do something:** "Open the calculator and work out 15% of 1,290." On a Mac you first allow it to click and type. From macOS 27.3 on that takes nine clicks, five red warnings and
   the password of an administrator; they are the same for every program that works in other programs, and Khubin shows you each one.
5. **Talk instead of typing.** Speech becomes text on your computer. The first time this needs a download of 680 MB, which runs in the background.

## What you can say

| | |
|---|---|
| Do it | "Put the pictures I downloaded into a new folder" · "Answer this mail: yes, see you at two" |
| Show me | "Where do I change the wallpaper?" · "Teach me to add a table in Word" |
| Explain | "What is this page about?" · "How much is that altogether?" |
| At once, without an AI | "scroll down" · "close the tab" · "go back" · "stop" |

You can go on talking while it works: "no, the other one".

## What it cannot do yet

- It takes one or two seconds to think before each round, with some AIs longer. It is no good for games that need quick hands.
- It uses your own mouse. While it works, you watch. Moving the mouse pauses it.
- With several monitors it sees and uses one at a time: the one with the window you work in.
- It does not type passwords, card numbers or one-time codes.
- It makes mistakes. Stay with it, and do not use it where a wrong click hurts somebody.

## If something does not work

In the menu **⋮** of the bar: **Report a problem**. You see everything that would be sent, and it never holds pictures or your words. Or [ask](https://github.com/yesdoo/khubin/discussions), in any language.

## Changing it

Khubin is written in Python. [CONTRIBUTING.md](CONTRIBUTING.md) gets you from a copy to a first change, [docs/DESIGN.md](docs/DESIGN.md) explains how it works.
[MIT License](LICENSE): use it, change it, sell it. The name Khubin and its mark, the two arrowheads, are not part of the licence: give a changed version its own.

Speech recognition: powered by [Pruksa Thai ASR](https://huggingface.co/geniustree/pruksa) by Genius-Tree Co., Ltd., built on work by NECTEC and NVIDIA. [Everything that Khubin is made of](THIRD_PARTY.md).
Khubin is an independent project. It is not made, supported or approved by Anthropic, OpenAI, Google, Apple or Microsoft.
