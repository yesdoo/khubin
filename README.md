# Khubin

**Say or type what you want, and watch it done on your own screen.** For Mac, Windows and Ubuntu, in Thai and English. *Khubin* (คู่บิน) is Thai for the one who flies beside you.

> **This is a first preview.** Stay beside it while it works, and tell us what goes wrong.
> Tried so far on test computers with Ubuntu 24.04, macOS 15, 26 and 27.0, Windows 11 and Windows Server. Not tried yet: Windows 10 itself, macOS 27.3, several monitors on a Mac or on Windows, and with a real
> account most of the AI services and all of the speech services.

[ภาษาไทย](README.th.md) · [Website](https://khubin.catisdancing.uk/en/) · [Download](#download) · [What leaves your computer](PRIVACY.md) · [Security](SECURITY.md)

<!-- Made with: python -m bench.demo docs/images/demo.gif -->
![Somebody asks Khubin to find a coffee shop. It opens the browser, searches, and marks the one that is open now.](docs/images/demo.gif)

*The real program in real time, on a test page. Only the AI's answers were prepared for this film; a real AI may take longer.*

Khubin looks at the screen, moves the mouse and types, while you watch. Change your mind halfway through, take the mouse yourself, or press **Esc twice** to stop it at once.
It asks before it sends, pays or deletes something for good. It can miss one, so stay and watch.

## Download

| | | You need |
|---|---|---|
| **[Mac](https://github.com/yesdoo/khubin/releases/latest/download/Khubin-mac.dmg)** | open it and drag Khubin into Applications | macOS 15 or later, M1 chip or newer |
| **[Windows](https://github.com/yesdoo/khubin/releases/latest/download/Khubin-Setup.exe)** | open it; no administrator needed ([for ARM](https://github.com/yesdoo/khubin/releases/latest/download/Khubin-Setup-arm64.exe)) | Windows 10 (22H2) or 11 |
| **[Ubuntu](docs/linux.md)** | one command | Ubuntu 24.04, logged in with "Ubuntu on Xorg" |

Download Khubin only from here or from our website, [khubin.catisdancing.uk](https://khubin.catisdancing.uk/en/) ([why](SECURITY.md#download-it-only-here)).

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

## Which AI?

Khubin is free. The AI that thinks for it is not ours, so you choose one at the first start. You can change it at any time.

| If you ... | take | It costs | Good to know |
|---|---|---|---|
| pay for ChatGPT Plus or Pro already | **Sign in with ChatGPT** | nothing more | You sign in in the browser. A free ChatGPT account does not work |
| only want to try it | **a free key from Google Gemini** | nothing, no card needed | Slower and limited per day. Google may use the pictures of your screen, and people there may look at them |
| want to use it every day | **a key from Claude or OpenAI** | about 1 to 5 US cents a request, paid in advance from 5 dollars | Leave automatic refilling (*auto-reload*) off, then what you paid in is about the most you can lose |
| want nothing to leave your computer | **an AI on your computer** | nothing | An experiment: for short, single steps, and it often misses. Needs a graphics card with 6 GB or a Mac with 16 GB, and will be slow on most Macs |

Whoever has an account at another service, such as OpenRouter, can use that too.

**A key is not a subscription.** It is a long code that you make on the site of the AI company and paste into Khubin once. What you use with it is paid there, apart from any monthly plan: ChatGPT Plus or Claude Pro do
not pay for a key. The prices are our estimates of 26 December 2026. Khubin shows what has been spent, and you can set a budget for the month.

## The first five minutes

1. **Try it.** Type "scroll down". Plain commands like this work at once, without an account.
2. **Connect an AI** and see who will get the pictures of your screen.
3. **Ask where something is:** "Where do I change the volume?" Khubin circles it. On a Mac you first allow it to see the screen.
4. **Let it do something:** "Open the calculator and work out 15% of 1,290." On a Mac you first allow it to click and type. From macOS 27.3 on that takes about nine clicks, five red warnings and
   the password of an administrator. The warnings say what a program with this permission could do, and they are true: allow it only if you trust Khubin. It tells you what to press.
5. **Talk instead of typing.** Speech becomes text on your computer. The first time this needs a download of 680 MB, which runs in the background.
   In Settings > Voice you set how much silence turns the microphone off, and how sensitive it is, for instance while a television is on. You can also choose another speech recognition there, a service or [a computer in your own network](docs/speech-at-home.md); then the sound [goes to it](PRIVACY.md#if-you-choose-another-speech-recognition).

**From your phone, or another Mac:** Settings > Use from a phone or Mac. You see this screen there and talk into that device, through [Tailscale](https://tailscale.com). While Khubin listens to a phone, the bar on your computer shows a telephone.

## What you can say

| | |
|---|---|
| Do it | "Put the pictures I downloaded into a new folder" · "Answer this mail: yes, see you at two" |
| Show me | "Where do I change the wallpaper?" · "Teach me to add a table in Word" |
| Explain | "What is this page about?" · "How much is that altogether?" |
| At once, without an AI | "scroll down" · "close the tab" · "go back" · "stop" |

You can go on talking while it works: "no, the other one".

## What it cannot do yet

- It thinks before each step: one or two seconds with a quick AI, five or more with a free key or an AI on your computer. It is no good for games that need quick hands.
- It uses your own mouse. While it works, you watch. Moving the mouse pauses it.
- With several monitors it sees and uses one at a time: the one with the window you work in.
- It does not type passwords, card numbers or one-time codes.
- It makes mistakes. Stay with it, and do not use it where a wrong click hurts somebody.

## If something does not work

In the menu **⋮** of the bar: **Report a problem**. You see everything that would be sent, and it never holds pictures or your words. Sending it needs a GitHub account, and everybody can read it. Without one, write to dancingcatttt@gmail.com. Or [ask](https://github.com/yesdoo/khubin/discussions), in any language.

## Changing it

Khubin is written in Python. [CONTRIBUTING.md](CONTRIBUTING.md) gets you from a copy to a first change, [docs/DESIGN.md](docs/DESIGN.md) explains how it works.
[MIT License](LICENSE): use it, change it, sell it. The name Khubin and its mark, the two arrowheads, are not part of the licence: give a changed version its own.

Speech recognition: powered by [Pruksa Thai ASR](https://huggingface.co/geniustree/pruksa) by Genius-Tree Co., Ltd., built on work by NECTEC and NVIDIA. [Everything that Khubin is made of](THIRD_PARTY.md).
Khubin is an independent project. It is not made, supported or approved by Anthropic, OpenAI, Google, Apple or Microsoft.
