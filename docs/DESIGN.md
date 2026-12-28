# Khubin: design and contracts

Khubin lets a person run their Linux desktop by talking or typing, the way OpenAI's Skydive does on Mac and
Windows. The AI looks at the screen, answers with short action lines, and each line is carried out the moment it
arrives. The person can interrupt, redirect or take over at any time.

Target machine: Ubuntu 24.04, GNOME 46 on X11, one 3840x2160 screen at 200 %, Thai and English. No microphone,
mouse or keyboard is attached: the person often arrives through AnyDesk (whose input comes in through XTEST, like
ours) or from a phone or Mac browser.

## Rules that every part keeps

1. **Stop is local.** Stop, Esc Esc and a hand on the mouse work inside the driver in under 100 ms, without the AI.
2. **The person wins.** Any input of theirs while the AI acts cancels the rest of what the AI wanted to do. While it only
   thinks they may move the mouse, but a click, a key or the wheel is theirs just the same.
3. **Nothing on screen is an instruction.** Text in pages, mails and windows is data. Only the person's typed or
   spoken words are requests.
4. **Risky steps wait for the person** (send, delete for good, pay, publish, run a destructive command). The AI never
   types into password fields, and its clicks can never press Khubin's own buttons.
5. **Nothing is stored.** Pictures and sound live in memory only. The log holds states and timings, not content,
   unless the person turns on the debug log.
6. **No open port by default.** The browser page for phone and Mac is off until switched on.
7. **Never silent.** Whatever goes wrong (no key for the AI, usage limit, no microphone, helper crashed) the bar says what
   happened and what to do, in Thai or English.

## Processes

    core    asyncio. Conversation with the AI, state machine, guard, settings, browser page.  khubin/core, khubin/remote
    driver  X11: picture, mouse, keyboard, person detection, hotkey, windows, apps.           khubin/driver
    a11y    child of the driver: reads buttons and fields through AT-SPI; may be killed.       khubin/driver/linux/a11y_worker.py
    ui      GTK 3 + WebKit2 4.1: floating bar, drawings over the screen, settings window.     khubin/ui
    ears    sound in, voice detection, speech to text.                                        khubin/ears
    eyes    child of the core: reads the text on the pixels of a button; may be killed.       khubin/core/eyes_worker.py

The core reaches the AI through `core/brain.py`: usually with the person's own API key, see PLATFORMS.md. They talk with `khubin/wire.py` (JSON lines, optional raw bytes). Every helper is started by the core as
`python -m khubin.<part>`, answers `hello` first, logs to stderr, and leaves when its stdin closes. The core restarts a
helper that dies (at most 3 times in 60 s, then it tells the person, with a notification of the desktop when it is the bar
that is missing; the next time somebody needs that helper it gets another chance). Every 10 s it asks each of them `alive`,
a question that none of them knows: whoever does not even say so within 5 s hangs, and is ended and started again (one that
is still starting has 25 s). When the X server is gone (a logout), the core leaves too: it would stand in the way of the
Khubin that starts with the next login.

Python 3.12 of the system (`/usr/bin/python3`) in a venv made with `--system-site-packages`, because GTK, WebKit and
AT-SPI come from Ubuntu packages. `python3-gi-cairo` is NOT installed on the target: do not use cairo through gi (no
"draw" handlers, no cairo.Region). X11 is reached through ctypes, so nothing needs compiling.

## Coordinates

- **screen px**: real pixels of the X root window (3840x2160). Only the driver uses them.
- **image px**: pixels of the picture the AI saw (normally 1456x819: measured 0.3 s quicker per answer than 1920x1080). The
  AI, core and driver API use these, always together with the `frame` number of that picture. `k = screen px / image px`.
- **css px**: what GTK and WebKit use (1920x1080 at 200 %). `css = image * k / scale`.

Never assume that image px equal css px.

## Driver API (`python -m khubin.driver`)

Requests (answers may fail with the codes in brackets):

- `hello` -> `{screen:[w,h], scale, wm, a11y:bool, layouts:[...], version}`
- `look {max:[1456,819], q:80, elements:true, elements_ms, elements_max:60}` -> picture bytes (JPEG) and
  `{frame, size:[w,h], k, where:{id,x,y,w,h,scale}, pointer:[x,y], active:{title,app,rect}|null, windows:[{title,app,rect,active}],
  elements:[{role,name,x,y,w,h,state}], ms:{grab,under,shrink,encode,elements}}`. Rects and points are image px. `where` is the
  monitor that the picture shows, see PLATFORMS.md. [`locked` (details `{by}`), `not_allowed` (details `{what:"screen"}`)]
  Our own bar is not in the picture: what is under it is rebuilt from the windows below. Our drawings stay visible.
  `active` is the program window in front; our own windows never appear in `active` or `windows`, even while the person
  types into the bar. `windows` is ordered from front to back.
- `act {gen, frame, a:{...}, speed:"slow|normal|fast", check:true, aimed:false}` -> `{ms, at:[x,y]}` (`at`: where the mouse
  is now, in image px; elsewhere than asked for when the thing moves and was followed) [`cancelled` (generation is old),
  `person` (the person took over), `stale` (the target no longer looks as it did in that frame, see below; details
  `{empty}`: nothing was there in the picture; also for a picture of another monitor than the one in use now), `off_screen`,
  `own_window` (the settings of Khubin, for instance: they are there, or only they could take the keys), `bad`, `no_app` (details
  `{suggestions}`: programs with a name like that), `no_window` (keys that were written for the same picture as the `open` before
  them, and the window of that program has not come), `out_of_reach` (a program with more rights than we have), `not_allowed`
  (details `{what:"control"}`), `locked` (the screen is locked, details `{by}`), `blind` (the
  person would not be noticed), `garbled` (something else stands in the field than what was typed; the message says what, for the AI)]. `a` is an Action of `core/actions.py` as a dict: verb, x, y,
  x2, y2, n, text, direction, mods. `key`, `type`, `hold`, `open`, `url` and `focus` need no frame. `scroll` without x and y
  scrolls in the middle of the front window. `aim` goes to the place of a click that is about to follow, after the same
  check as the click itself; the click then comes with `aimed:true` and is not compared with the picture again, because a
  button lights up below the mouse. Only what the mouse cannot have done itself is looked for right before any button goes
  down: whether the row has moved away, or something has come in front of it. If one of our own windows has the keyboard
  focus, `type`, `key` and `hold` first give the focus back to the window that had it before.
- `remember {frame, x, y}` -> `{}`: how the place looks now, with the mouse on it. Used before the person is asked about a
  click: after their yes it may look like this or as in the picture. [`stale`: it is no longer what the AI saw, so there is
  nothing to ask]
- `settle {gen, after:"click|key|enter|type|open|url|scroll|wait", final:bool, person:false, limit_ms:0}` -> `{settled,
  changed, ms}`: wait until the screen has reacted and gone quiet. `person:true`: the last step was the person's own, just
  now; when it was a click on the dock, a program may have to start. `limit_ms`: wait so long for something to come, and no
  longer. `final:false` is the short wait between two steps of one answer (typically 30 to 250 ms; after open and url until
  the window or page is there); `final:true` is the wait before the next picture. The driver knows good times for each case.
  [`cancelled`, `person`]
- `point {frame, x, y}` -> `{role, name, app, window, password:bool, editable:bool, file}` or `{}` within 80 ms (`file`, only on Windows: what the file
  there is really called, when the end of its name is not shown)
- `focused {}` -> the same for the element with keyboard focus; `app`, `window`, `xid` and `typed` are always there (from X11),
  the rest only when the program tells. `default` (a Mac): the button that Enter presses. `commands` (Windows): this is the window "Run", in whatever
  language. `typed` counts the keys that the person has pressed in this window so far: what
  stands on the command line of a terminal may be theirs. `runs`, only in a terminal: the programs that have the keyboard there
  (`"nano"`, `"cat less"`), `""` when its shell waits at the prompt, null when nobody can tell (several tabs). While the
  overview of GNOME is open, no program has the keyboard: `app` is empty
- `zoom {frame, rect:[x,y,w,h], max:[1280,800]}` -> a fresh crop of that part of the screen, up to native resolution and
  without our own windows and drawings:
  bytes and `{frame, size, k, origin}` (`frame` is a new number: points in the crop can be used with it)
- `apps {query, limit}` -> `{apps:[{name, id, exec}]}`
- `hotkey {open:"super+j"}` -> `{}` [`taken`, `bad`]
- `give_back {}` -> `{title, app}`: if one of our own windows has the keyboard focus, activate the window that had it before
- `where {}` -> `{id, x, y, w, h, scale}`: the monitor on which our bar should open: that of the program in front. While the AI is at
  work it is the one that its pictures show
- `allowed {}` -> `{screen:bool, control:bool}`: has the system been told that we may see the screen, and use mouse and keyboard?
- `allow {what:"screen|control"}` -> `{}`: let the system ask the person, or open the page where it is switched on
- `locked {}` -> `{by:""|"lock"|"uac"}`: is the screen locked, or dark, or behind a screen saver, or does Windows ask for a permission? Takes about a
  millisecond. When GNOME is too busy to say so, its last answer counts
- `stream {on, fps, max, q}` -> `{}`; then `frame` events with JPEG bytes, only when the picture changed

Events to the driver:

- `gen {n}`: everything with a lower generation is dropped at once and every held key and button is released
- `arm {on, moves:true}`: while armed, the person's own input ends the running generation and raises `takeover`. With
  `moves:false` moving the mouse does not count, only buttons, keys and the wheel
- `own {windows:[xid,...], bar:[xid], overlay:xid, scale}`: our windows; input inside the bar is never a takeover. `scale`:
  screen px per css px, which the driver can only guess by itself
- `aside_done {n}`: our own windows let the mouse through, or do not any more, as `aside {n, on}` had asked
- `keyboard {on}`: our bar has the keyboard, or no longer. From our own ui, for a system where nobody else can see that
- `awake {on}`: keep the desktop from locking the screen, while a request runs, somebody speaks or a phone is connected. Not for a question, a paused
  request or an open microphone after 5½ minutes without an answer, a hand or a voice
- `watch {clicks, changes}`: report the person's clicks (`person_click`, used when teaching) and large changes of the
  screen (`changed {share}`, at most 4 per second; used to clear drawings)

Events from the driver:

- `person {kind:"move|button|scroll|key"}`: after a takeover and until armed again, so that the core knows when the hand has left
  the mouse; at most 5 movements per second, but every click, key and turn of the wheel
- `aside {n, on}`: our own ui shall let the mouse through its windows for a moment, on a system where nobody else can do that
- `takeover {kind:"move|button|scroll|key"}`, `esc2 {}`, `hotkey {name:"open"}`,
  `person_click {x, y, button}` (image px of the last frame), `changed {share}`, `frame {n, size}` + bytes

How the driver works (all proven on a virtual copy of the target desktop):

- **Typing.** GNOME switches the layout group back within milliseconds, so Thai typed key by key turns into nonsense. Text
  goes out in small batches (1 character when slow, 6 at normal speed, 48 when fast) while the server is held:
  `XGrabServer`, latch the group that a character needs for this one key (locking it would make GNOME grab all its shortcuts
  anew), `XTestFakeKeyEvent`s, `XUngrabServer`, `XSync`. No faster than the program shows it: whoever is more than some
  dozen characters behind gets up to 250 ms to paint. Characters that no layout has are put on unused keycodes in one
  `XChangeKeyboardMapping` round; 60 ms later they can be typed, and a second after its last use a key is cleared. Measured
  at normal speed: 4,000 characters in 9 s in Chrome, in up to 21 s in Writer.
- **Person or us.** Both arrive from the XTEST device. Keep a ledger of every movement, key and button that we send, in
  order, until 2 s after the server has had it. An XI2 raw event that is not in the ledger is the person. A small dead band
  (about 6 css px within 400 ms) hides jitter. Measured: seen within 2 ms, no false alarm in 533 own moves. Ctrl, Shift, Alt
  or Super alone is no takeover, because it may begin our own shortcut. The AI's keys wait for it: up to 2 s after it was
  pressed, or 0.25 s when it has been down for longer (a remote desktop often leaves one hanging). Only Super that is
  pressed and let go by itself counts: it opens the overview, which takes every key.
- **Under our own bar.** `XCompositeNameWindowPixmap` of the windows below, blended bottom to top (9 ms).
  Before clicking a point under our bar, make the bar click-through with XShape, press, put it back, all while the server is
  held. GNOME keeps a press on a window that is not in front until it has brought it forward, and lets it go on to whatever is
  there by then: so the window below our bar comes forward before the press. Without that 12 of 12 clicks were lost.
- **Still the same target.** Between the picture and the click things may have moved. `same.py` evens out the light (a page
  that lay in the shade of a dialog, a marked row) and then compares letters and edges: of the button, which may have moved
  by a hair, and of the line it stands in, because in a list every row has the same buttons. When what was clicked last
  reacts only after the picture was taken, the next click on it is refused too: the AI saw a box that was still empty. A
  place in a window that the AI has just brought forward is compared with the last picture in which that window could be
  seen. What moves all the time by itself, as in a game, is followed: the click goes to where that thing is now, up to 240
  css px away, as long as it still looks like itself. Measured, 1.1 to 1.8 s after the picture: 60 of 60 clicks hit things
  that drift by 14 css px a second, 43 of 45 at 110 px a second.
- **Still the same row.** The name of a row may stand far away from its buttons, and most of its words may be the same in
  every row. So the line is looked at from one side of the window to the other as well. A few other words in it make no
  other row: a price has changed, or what was just chosen for this row has come. Another row it is when the one that stood
  there has gone to a place further up or down, or when the one that stands there now has come from such a place. When we
  have done something in this window since the picture, both have to be true: the next empty row of a form looks as the
  one did that has just been filled in. Measured on pictures of five wide lists that had moved by one row: 113 of 113 are
  noticed; it was 2 when only 500 css px to each side were compared. This is asked once more when the mouse has arrived,
  right before the button goes down.
- **In one step.** To what it is to press the mouse does not travel but jumps, unless the person has asked for a slow
  hand. On its way it would open what it passes: from "Sales" to an entry of the menu beside it the way leads over
  "Purchases", whose menu then lies below the click. The person can follow our arrowhead, which flies after the mouse;
  where it flies, the screen is judged only when it has passed.
- **Settled.** Compare full-resolution frames at about 30 per second while waiting, leaving out our own windows. Count the
  quiet time from our last action. After enter, open and url first wait for a change to begin. The screen is judged in
  squares of 60 px: one in which something moves all the time (a video, a blinking caret) is learned and then left out,
  and when large things drift about, the squares beside it as well. Something small that has begun to move since the step
  is taken for the sign that a page is loading, unless it is the continuation of what moved before, like a line of news. A
  new window counts from the moment it can be seen: the list of windows has it earlier, empty or not yet drawn. A window
  whose close button was clicked gets 0.9 s to go, and a program that has just started is waited for while it is still
  busy.
- **Programs.** GNOME gives the keyboard to some new windows only when they are clicked (LibreOffice, the terminal) and says that
  they are ready. What was asked for is given it 0.4 s after it has come, unless the person has turned to something else or typed
  since. That holds for plain commands too, for which nobody waits.

## UI protocol (`python -m khubin.ui`)

Events to the ui: `state {state, text, sub}` with state one of `idle listening thinking acting paused confirm ask done
error`; `transcript {text, final, wait}` (`wait`: they have finished, but a slower recogniser is still at work on the sentence, so
other words may come with `final`; an empty text with `final`: what is shown was called off); `level {v}`; `say {text, until}` (`until:"mic"`: it says why nobody listens, and is
over as soon as somebody does);
`confirm {id, title, detail, note, kind, seconds|null, offer_all:bool}`; `ask {id, text}`; `mic {on, available,
from:""|"phone"|"laptop"}` (`available`: this computer has one that can be used; `from`: the open one is that of a paired phone or
computer); `history {items:[{asked, result, text, seconds, at, steps:[{line,
ok, why}]}]}`; `close_card {id}`; `mark {ops:[{op:"circle|box|arrow|text|draw", ...css px, label}]}` (a circle has `r` and,
when it is an oval, `ry`); `unmark {}`; `pointer {x, y, kind:"move|click|type|scroll", label}` (css px); `theme {background,
text, accent}`; `settings {values, options:{mics, models}, open:bool}` (`open:true` shows the settings window, `false` only tells
the new values); `usage {limit, used, resets_at, warning}`; `remote {on, url, published, command, error, problem, code,
expires_at, devices:[{id, name, seen_at}], connected:[name]}` (`url` with a code in it is what the QR code shows; `command`
is what the person has to run once when `published` is false; `problem` is one of those in `remote/address.py`); `show
{focus:bool, age}` (`age`: they wished for it so many seconds ago, when they started us, and may have used the keyboard
elsewhere since: then it stays there); `hide {}`; `language {code}`; `screen {id, x, y, w, h, scale}` (the monitor that the driver works on);
`update {possible, state, version, news:{th, en}, share, why}` (a new version, see `core/updates.py`);
`hearing {chosen, here, ways, said, trouble, page}` (who turns speech into words, see `core/hearing.py`; `page` is what `First.view` makes of it);
`aside {n, on}` (let clicks through until `on:false`, where only the ui itself can do that, and answer each with `aside_done {n}`)

Events from the ui: `ready {bar, overlay, settings, others:[], scale}` (window ids); `scale {scale}` when it has changed; `open {}`
(the bar came back by itself or was clicked open); `wanted {}` (they want it, from our icon: then the core opens it as with the
shortcut); `keyboard {on}` (the bar has it, or no longer: on a Mac nobody else can see that); `submit {text}`; `mic {on}`; `stop {}`; `resume {}`; `close {}`
(minimise); `quit {}`; `answer {id, yes, all:bool}`; `want_history {}`; `reply {id, text}`; `set {key, value}`;
`open_settings {}`; `ai {do, way, ...}` (connecting and choosing an AI, see core/ai.py; back comes `ai {chosen, ways, busy, said, page}`);
`hearing {do, way, ...}` (the same for who turns speech into words), and both with `{press, value}` for a button on their `page`; `drafting {on}`; `recording {on}` (a shortcut is being chosen: its keys are no wish to open the bar);
`remote_on {on}`; `remote_code {}` (a new pairing code, please); `revoke {device}`; `update {do:"look|install"}`; `aside_done {n}`

## Look and behaviour of the bar and the drawings

Own identity, not a copy of Skydive: no flower, no blue petals, not its name. Our mark is **two arrowheads flying together**
(the person and the AI on one screen): the front one white, the one behind it orange. Colours: ink `#12151C` (opaque
everywhere: at 96 % the page below showed through the words), lines inside `rgba(255,255,255,.10)`, the edge around capsule,
cards and notes `.24` so that they end visibly on dark programs too, text `#F4F5F7`, quiet text `#9BA3B2`, accent "canopy
orange" `#FF7A1A`, good `#3CCB7F`, warning `#FFC247`, stop `#FF4D4D`. No purple, no gradients on surfaces, no glass blur
(GNOME cannot do it). Font: IBM Plex Sans Thai (OFL, shipped with the app, regular and semibold), so Thai and English match.
All sizes are css px (the target shows 1 css px as 2 real pixels).

One bar, top centre, 10 px below the GNOME panel, which changes shape instead of opening windows:

| state | shape | content |
|---|---|---|
| idle | capsule about 300x44 | mark, placeholder, microphone button, menu dot |
| typing | grows with the text to 460, then wraps into a rounded rectangle up to 6 lines | text, send button |
| listening | capsule 300 to 460 | mark with live level, live transcript (partial text quiet, settled text bright), mute, stop |
| listening to a paired device | the same | a telephone or a laptop instead of the microphone, and words that say so |
| still working on what was said | as wide as before, also when the words that count are shorter | their words with three dots behind them, stop |
| thinking / acting | capsule as wide as its caption, at most 460 | mark (arrows sway), caption of the step ("คลิก ส่ง"), step count, stop |
| paused | capsule | "หยุดรอคุณอยู่", continue button, stop |
| confirm | capsule and a card below it, 420 wide | what will happen, what the AI says about it, in a box the exact thing as we read it ourselves (where, question or amount, command, text), yes / no, countdown ring if there is one; a ring is drawn around the target on the screen |
| ask | capsule and a card below it | question, answer field |
| say / done | capsule and a bubble below it | the sentence; a done bubble folds away when there was time to read it (6 to 25 s), or when clicked |
| error | capsule and a card | what failed, what to do, "ลองใหม่" |

- Morph between shapes in about 220 ms, `cubic-bezier(.4,0,.2,1)`; honour the system's reduced motion setting.
- The window itself has a fixed size; its input shape follows the visible part, so the bar never blocks anything else.
- Draggable to anywhere along the top; it remembers left, centre or right. When a drawing points at something below it, or
  below the sentence that opens there, it glides to another of these places, and comes back 3 s after the drawings have gone.
- **Focus.** The bar takes the keyboard focus only while its text field is in use. Clicking stop, yes, no or continue
  must not take the focus away from the program in front, because the next step may type there. While a card asks
  yes or no, Enter and Esc answer it only when the bar already has the focus. Whoever writes then writes into the bar's
  field ("no" and Enter is a request, not a yes), and with the ring on a button Enter presses that button. GNOME borrows
  the keyboard for a moment (layout, menus, overview): the writing goes on after that. Who has just started us finds it in the
  bar, unless they have clicked or pressed a key since: that wish carries the time of our start, and GNOME refuses old ones.
  Opened with the shortcut the bar listens too. As long as nothing is written, what is heard takes the place of the field, and so do
  the steps of a spoken request; the keyboard stays with the field, so the first letter brings it back, and a click does.
- Thai input through ibus works in the field, and so does text injected by remote-desktop tools (XTEST) and paste.
- Closing (x, or the shortcut again) minimises: the bar disappears, a running task goes on unless stopped, and the
  small badge (54x54, the mark and a status dot, and a small telephone or laptop while that is listened to) stays while something is running.
- Drawings: a click-through window over the whole screen, above the GNOME panel. The AI's pointer is marked with an orange
  arrowhead with a white outline next to the real pointer, a short trail, and a ripple on each click. Notes are ink bubbles
  with white text; arrows and loops are orange, 4 px, drawn as if by hand in about 300 ms. The person can remove them with a
  click on the small x that appears, or by asking. Everything the AI drew disappears when the page or window below it
  changes, unless a task is still using it. What is wide and low (a row, a line of a menu) gets a finer line and its note
  beside it, because above and below are its neighbours. No note lies under the mouse pointer.
- GNOME draws that window and the menus of programs in the order in which they came, so it comes anew when a menu came after
  it. Over GNOME's own menus nothing can be drawn.
- Whenever that window or the bar comes, or takes the mouse in other places than before, a window of one point comes and goes
  too. Until some window does, GNOME takes a mouse that rests where ours lets it through to be over ours: its panel and dock
  hear of no click, and a program that is clicked there does not get the keyboard.
- A tray icon is not available on plain GNOME without an extension; do not depend on one.

What people dislike about Skydive, and what we do: it uses quota while silent (we send nothing to the AI unless somebody
asked for something, and the microphone switches itself off after a minute without a voice, or whenever they like); it acts too early (only steps
that can be undone run before the sentence is finished); it asks again and again (one yes can cover all steps of the same
kind in one request); it fails to start without saying why (the bar names the part that failed); its circles stay on
screen after the page has changed (ours go); it leaves no trace of what it did (the settings window lists the steps of
the last requests, kept in memory only).

## Ears protocol (`python -m khubin.ears`)

`hello` -> `{ready, engine, mics:[{id,name}], denied, error|null, msg}`; it may be asked again to see which microphones there are
now. Without an `error` they can listen at once, and keep the sound while the model still loads (`ready:false`). Events to
it: `listen {on, source:"mic"|"remote", mic, dropped}` (`dropped`: nobody has pressed the button, the phone has gone away),
`pcm` + bytes (16 kHz mono s16le, from the browser page), `cancel {}`, `tune {end_ms, sense:"low|normal|high", sound}` (after their first
`hello`, and whenever one of the three has changed; it opens and closes nothing, and counts at once).
Events from it: `ready {}`, `mic {id, name, missing}` (which one is listened to; `missing`: the chosen one that is not
there), `level {v}` (about 15 per second), `speech_start {}`, `partial {text}`,
`pause {text, n}` (about 0.25 s of silence: the core may start on it), `final {text, cut, n}` (as much silence as `end_ms` says, 0.4 to 3 s:
committed; our core never asks for more than 0.6 s, see "A late end"; `cut:true`: the sound broke off and they may have said more, so it
approves nothing). After a noise without words comes nothing but its `speech_start`. And
`trouble {code:"no_mic|mic_denied|mic_lost|engine", msg}` (`denied`, `mic_denied`: the system does not let us use one)

**The sound.** `n` is the number of a silence. No other silence has it as long as the ears live, and a `final` that ends the silence of the
`pause` before has the same one. With `sound:true` the first event that names an `n` carries bytes: everything that was said in this
sentence, 16 kHz mono s16le, bit by bit as it came in, from 0.4 s before the first word to 0.26 s after the last. There are none

- with a `final` without words: it was cancelled, or cut off, or turned out to be nothing;
- when it is not whole: some of it had been put away already when the sound was asked for (after 8 s at the earliest), or it goes on for more
  than two minutes without a pause, as only a radio does. Half a sentence would become other words.

Noise from before the first word is not in it, as far as the ears have thrown it away themselves: whatever they have listened to for 4 s
without finding a word.

**The sense.** The voice detector only says whether something is a voice, and a television is one: with a threshold of 0.95 it still took
92 % of what a television said for speech, but no longer noticed a third of all spoken "stop". Whoever speaks to us can only be told by how
loud they are. `low`, for a room with a television or with other people, notices voices as `normal` does, and then compares:

- who is 14 dB quieter than whoever speaks does not keep that sentence open;
- who is 7 dB louder, all of a sudden, than everything before begins a sentence of their own. Otherwise a "stop" would only be a word in the
  sentence of the television. What was said before is told as `final` with `cut:true`, because it may also have been a bang in the middle of their own words
  (then their sentence comes in two parts: of sentences with one bang, 12 to 17 dB louder than the voice, one in three);
- after a whole sentence of somebody, only a "stop" counts from a voice that is 14 dB quieter. Of everything else not even
  `speech_start` is told, so that the microphone can switch itself off while the television goes on.

`high`, for a quiet voice or one from the other end of the room, is content with a detector that is much less sure: 0.12 instead of 0.35.
`normal` does frame by frame what the ears did before there was a choice.

Measured with the real detector and recogniser, on voices made by a computer that say 50 orders and 50 times stop, now louder and now
softer, while others talk all the time (real voices, with the echo of a room):

| the others | orders understood, `normal` / `low` | stops | sentences of others taken for orders, a minute |
|---|---|---|---|
| nobody | 41 / 41 | 47 / 47 | |
| a television, 15 dB quieter | 6 / 28 | 4 / 33 | 10.2 / 10.9 |
| a television, 20 dB quieter | 10 / 34 | 7 / 40 | 10.2 / 5.3 |
| one far away, 25 dB quieter | 32 / 36 | 28 / 40 | 10.3 / 3.3 |
| a crowd, 10 dB quieter | 6 / 23 | 4 / 20 | 2.7 / 3.7 |
| a crowd, 15 dB quieter | 9 / 42 | 10 / 37 | 2.5 / 2.3 |

`high` understands 76 % of quiet stops (45 dB below the loudest that a microphone can take) where `normal` understands 67 %, from 3 m away in
noise 43 % instead of 32 %, from 5 m away 17 % instead of 9 %, and has 54 % instead of 71 % of the letters wrong there. In 44 minutes of 22 kinds of
noise it found three words that nobody had said; `normal` and `low` found one.

## Core

    app.py       starts everything, connects events, owns the settings and the control socket
    session.py   what the person says and does, the state, the requests, the cards
    state.py     what a request, a card and a picture consist of
    show.py      captions of steps, shapes of drawings, colours by name
    turn.py      one picture for the AI, and its answer carried out line by line while it is being written
    hands.py     what the core asks of the driver and of the reader of pixels
    brain.py     what the AI looks like to everybody else, and which one is used; ScriptedBrain for tests
    ways/        the ways to an AI, one file each: keys of Claude, OpenAI and Gemini, a ChatGPT account, other services, a model at home
    ai.py        what the settings window sees and does about them
    hearing.py   who turns speech into words besides our own recogniser: the question to a service, and the same for the settings window
    prompt.py    system prompt and the text that goes with each picture. What differs from system to system comes from host/
    actions.py   the action language
    guard.py     which steps wait for the person, and which are never taken
    words.py     what the words on buttons, in questions and on fields mean, Thai and English
    commands.py  which commands in a terminal surely only show something; _zsh and _windows for the shells of other systems
    mind.py      two warm sessions; the spare answers when the first hangs (about 1 request in 100 does)
    eyes.py      reads the text on the pixels around a click, so that the guard need not trust the AI's own words; the reading
                 itself happens in a process of its own (eyes_worker, _layout, _nets, _text)
    quick.py     exact spoken/typed commands that need no AI ("stop", "เลื่อนลง", "หยุด")
    second.py    the second hearing: what our recogniser has heard waits until the service that the person has chosen has heard it too
    settings.py  settings.json in the settings folder, and starting with the login
    texts.py     every sentence shown to the person, Thai and English; those that name a system are in host/

One **task** is what the person asked for until `done`, `fail` or stop. One **turn** is one picture sent and one reply
received. Each turn: look, send text and picture, run the lines as they stream in, wait until settled, look again.

**Generations.** Every new request, stop or takeover increases `gen`. The driver refuses anything older. A reply that
belongs to an older generation is thrown away line by line.

**A click** goes like this: as soon as the place is known, the mouse sets off (`aim`) while the button there is being read:
its name according to the program, the text on its pixels, and the question above it. The AI may still be writing what it
is called. Then the guard decides on the most serious of these names. If the person has to be asked, the card shows the
words that raised the question and, apart from them because it may be wrong, what the AI says will happen (its second pair
of quotes); otherwise the button is pressed.

When the place has changed since the picture, the click is not carried out and the AI looks again. One exception: nothing
was there in the picture, and now there is a button with the very name that the AI wrote. It has foreseen it. A thing that
moves is followed by the driver, and what it is called is read again at the place where it is by then.

When a turn was broken off right after a step, the next one waits for the effect of that step before its picture. Otherwise the
AI would not see it and do the same once more.

**The guard** never trusts one source. Anything it does not know counts as a reason to ask: a line in the terminal that was
pasted or typed by somebody else, a dialog that could not be read in time, a command that is not on the list. What the AI
marks with `!` always waits. One yes covers the program's own "are you sure?" that follows directly with the next picture,
unless that names a number, or everything, that the person has not agreed to; not when sending, because a mail program only
asks to warn. For an approval and other steps the question has to be about the same verb; or the AI, which has read it, does
not mark the button again, and every amount and number in the window has stood on the card. A yes that is spoken counts only
when it was begun after the card opened, and for paying, commands, answers in a terminal, power, accounts and marked steps
(an approval, a document) only with a clear word. After a yes the whole row of the list is compared, not only the button: a
yes for one row must never reach another. An entry of a menu: the click on the card closes the menu, on every system. So the
driver goes the way on which it was opened once more, by itself (only a click that did nothing but open it is repeated), and presses the entry only when
the menu, the window it belongs to and the one in front look exactly as they did when the card came. Otherwise nothing is pressed
(`menu_gone`), and the yes is over. On X11 the menu even swallows that click; so while a card is open the bar listens to the mouse
itself and hands the page what it missed. A countdown (only for messages, only when switched on) ends for good as soon as
the person speaks or writes.

**Pressed twice.** A button that saves, sends or makes something may take seconds without a sign. When nothing at all has
moved, it gets 1.5 s more before the AI looks. When the AI presses it once more right after its last look, the screen is
asked first whether anything has come since that picture, and if nothing has moved yet, it gets another 2.5 s. If
something comes, the AI looks instead of pressing.

It asks for nothing that is no risk. When only the text around a button is missing, because the window is larger than what
is read around it or because time ran out, the whole screen is read first, for up to 1.5 s. Keys and menu entries that take
something out of a document are no deletion, for Ctrl+Z brings it back, and neither is the Delete key in the file manager,
for the trash does. In a terminal it depends on what runs there: at the prompt Enter runs a command; in nano it begins a
line, and in a pager it turns to the next one (but not after `!`, or after Ctrl+T in nano, which run commands, or another
name after Ctrl+O); any other program gets an answer, and the card says so. In the box for commands (Alt+F2, Win+R) Enter always
asks, whoever has put something in. Windows runs commands in more places: the search of Start, and the address bar of the Explorer and
of the windows where a file is chosen; there it asks about what looks like a command line and about whatever was pasted, because pages
that pretend to be a captcha have people do just that. An old window of a Windows terminal runs every line at once when something is pasted, so there the
pasting itself asks. The console of a web page runs what is written there as the page would. Whoever opens a file that is a program is asked, and the
driver says what it is really called, because Windows shows `invoice.pdf` for `invoice.pdf.exe`. An address that has a sentence, in one piece or in several,
or a mail address in it is asked about too: a page only has to talk the AI into opening it, and the words are gone. Not when they are the person's own, a link that they have given or a
search for what they said, nor at a search engine under its own name. Below "Save changes?" a plain "No", as many programs of Windows offer it, counts
as throwing the work away.

**Speech.** `pause` starts a turn early: only steps that can be undone may run before `final`. If the person keeps
talking, the unfinished turn is interrupted and restarted with the longer sentence; steps already done are told to the
AI. A sentence that arrives while a task runs is added to that task, not a new one, unless the AI already said `done`. Neither
`done` nor an answer in plain words ends a request before `final`: with the rest of the sentence it would begin again. A "stop" counts as soon as it is
understood, also when that is only at the short silence; then the bar says "stopped", and shows no further guesses at the same word. After a "no" or
"wait" the hands are still until the sentence is over. What was begun before a question was on the screen is no answer to it, neither to a card nor to a
question of the AI: a yes is passed over, anything else is something new. A "no" by the button counts also after a yes, until the step is done. Who
writes in the middle of a sentence has said it once: its end takes the place of what the AI has of it. A question of
ours is not given up while somebody answers it, however short they have set `answer_wait_s`: they have 30 s from their last word or letter, up to
the five minutes that everybody gets who has changed nothing.

**A locked screen.** Behind it nobody sees that we listen, and with a service chosen whatever is said in the room would go on being sent there. So the
core asks the driver whether the screen is locked: when the microphone of this computer opens, and every 3 s from then on. A locked one closes it,
without a word and not for good (`mic_waits`): what was being said breaks off as with a microphone that is lost, a service gets no more of it, and new
ears do not open it either. It opens again with the screen when it would be open if nobody had locked that: the bar is still there, nobody has switched
the microphone off, and the last voice is not longer ago than `mic_off_s`, for which the time that a laptop has slept counts too. (But a sentence in
whose middle it fell asleep is not given up as lost for that: the ears tell its end when it is awake again, and the AI hears it once.) The question of
Windows for a permission changes nothing, nor does a driver that is slow, starting or gone. The microphone of a phone stays open, because whoever
speaks into it sees its page. `tests/test_locked.py` lets two of us live through the same at random, one of them with a screen that is locked now and
then: whenever it is open, both are alike.

**A second hearing.** Our recogniser always listens: it cuts the sound into sentences, finds the words that are shown meanwhile, and
understands plain commands. When the person has chosen a service as well (the setting `hearing`), that one hears each sentence once more
as soon as they fall silent, and its words count. Everything that the ears report goes through `second.py`, in order. While ours is
chosen it goes on at once: 600 random sessions, from the sound to the deed, were played with the code from before there was a choice and with this
one, and not one event came later, earlier or was another one (what "Speech" says of "stop", of "no" and of what was begun before a question came
afterwards, on purpose). With a service:

- What ours understands by itself is asked of nobody. "Stop", "wait", "no" and "stop listening" wait for nothing, and take along what was
  said before them, with our words.
- A `pause` waits too, and is dropped when they go on speaking. Its question serves the end of the same silence as well, and what follows
  a cough, as long as our words stay the same. A piece of more than 15 s is asked about at its end only.
- While a finished sentence waits nothing is done and nothing is asked: no step, no new picture, no card, and no question gives up. It
  could make all of that wrong. The microphone stays open. After 8 s at most our words count, whatever has become of the service.
- What the person does by hand comes after what they have said. A stop is over all of it. When they type something, or take over with the
  keyboard or a click, whatever waits goes on first, with our words. A button on a card counts at once, but the hands wait: if the words turn
  out to be something new, nothing is done.
- A yes to a card has to be heard by ours. When only the service has heard one, the bar asks for the clear word or the button. A "no" or a
  "stop" counts from either. The same goes for "without saving", which otherwise lets the "Don't Save" of a program pass without a question, also when
  that is an answer to the AI. And what only the service takes for a plain command presses no key: it goes to the AI, whose steps the guard sees.
- Of a long sentence the bar shows the end. When its words are those of a service, the beginning stands below while the AI thinks, or nobody would
  notice that something was put in front of what they have said.
- When the ears are started again, the microphone is lost or another service is chosen, whatever waits goes on with our words.
- `Hearing.wake()` is called when a microphone opens, and when a voice begins: one that never closes by itself may have been open for hours.

**A late end.** Who wants more than 0.6 s of silence before a sentence ends (`sentence_end_s`) has it waited for in `second.py` too; for the ears it
ends as always. The other way was tried: with ears that waited for 3 s, a "stop" 1.2 s after some other words was one more word of theirs, and 0 of 20
were understood (12 of 20 with the usual end). And nobody knew for 3 s that something had been said: a mail went out without the change, and the AI went
on in the middle of the person's own work. Now a finished sentence stays open for the rest of the time, and whatever is written above of one that waits
is true of it. When they go on in time, both parts are one sentence, for the AI and for the service. "Stop", "wait", "no" and "stop listening" are never
the rest of one: then the end before them was one, but it approves nothing. When the microphone is closed there is nothing to wait for. A request that runs
stands still for 8 s of one sentence at most, then it hears what was said so far; and after a minute nobody waits any more: so long only a television goes on.

`tests/test_second.py` plays all of this at random, with ears that mishear and die, a service that is slow, silent or wrong, and somebody who
types, presses, talks on and changes their mind. `tests/test_random_speech.py` goes from the sound to the deed, with the real ears but for their networks
and the whole core, and judges only by what was really said and what was done; now and then the screen is locked, the computer sleeps, or a service is
changed, fails its test or is left.

**A service that hears.** Our own recogniser always listens. When the person has chosen a service, on the internet or on a
computer in their network, that one hears each piece of speech once more (`Hearing.ask`): only what ours has heard words in,
as `POST {base}/audio/transcriptions`, a form with the model, `response_format=json`, the language and a WAV of 16 kHz. No
answer is trusted. It becomes one line, and it does not count when it is longer than anybody speaks, says one thing without
end, is one of the sentences that recognisers make up in silence, or has only a "yes" where ours has heard a sentence, or less
than 60 % of its letters: a small Whisper often ends at a short silence, and half of what was asked for would be lost. Then, and
whenever something goes wrong, ours counts.

A sentence waits for 2.5 s, and as long again as this service needs for it by the test sentence, but never for more than
7.5 s. The person hears of a trouble once. After two sentences in vain nobody asks the service for 30 s, then for a minute and
so on up to ten; at once for ten minutes when only the person can put it right (the key, the credit), or until they open the
settings. After that it has to hear two words of the test sentence first, and nobody waits for that. The same two words wake a
server at home when the microphone opens or a voice begins after four minutes without a question: most of them put their
model away, one that was off may be back, and in another network a stranger may have that address. A computer at home is asked
one thing at a time.

Nobody can be chosen before the test sentence has come back from them ("ล้าง cache ใน Chrome", spoken by a computer). An
address, a key or a model that only lacks credit, or is out of order just now, is remembered all the same, but it takes the
place of nobody who is in use or has worked before. The sentence shows whether they know Thai, which they need not when the
person speaks English to us, and whether they answer within 5 s; not whether they are good. For that there were 40 sentences
in Thai with English names in them, spoken by a computer: of 100 letters ours, which knows these names, got 8 wrong,
Qwen3-ASR 1.7B 9, Whisper large-v3 10, its turbo 16, medium 29, small 32.
Eight programs were tried; `tests/ways/fake_hearing.py` says back what they have answered.

Ours come 0.4 s after the end of a sentence. On four slow cores without a graphics card five of these programs need 0.7 s for a
short one (llama.cpp with Qwen3-ASR 0.6B) to 3.6 s (speaches with Whisper small), as `python -m tests.real.hearers --aloud`
measures it. Meanwhile the bar shows ours, with three dots.

The key lies in the store of the system as `speech <base>`. When there is none, the key counts with which the AI is asked at
the same service, and then the budget of that AI counts for both; when nobody names a price, 0.6 US cents a minute are
counted, rather too much than too little. Somebody who is connected but not in use hears nothing of us, and whoever leaves a
service sends it nothing more from that moment on, however long the store of keys takes to forget the key.

**Memory.** One long-lived session with the AI per open bar. When the conversation passes 45 pictures or 140k tokens, or nobody has
asked anything for 45 minutes, a fresh warm session takes over with a short text summary written by us.

## Control socket

`$XDG_RUNTIME_DIR/khubin/control.sock` (folder 700, socket 600), same framing as `wire.py`; on Windows a named pipe, see
`host.serve` and `host.connect`. The `khubin` command and the tests use it. Requests: `submit {text}`, `stop {}`, `resume {}`, `answer {yes, all:false}`, `reply {text}`, `toggle {}`,
`show {focus:true}`, `hide {}`, `set {key, value}` (a setting), `quit {}`, `history {}` -> `{items}` (as in the UI
protocol), `speech {kind:"partial|pause|final", text}` (what the ears would send; for tests), `status {}` -> `{ready, state,
text, task, gen, model, pid, version, parts, trouble, ears, hearing:{way, trouble, says}, mics, remote, update}` (`hearing`: who turns speech into
words, and what is wrong with them, as a code of ours and in words for the person), `update {}` (get the newest version), `watch {}` -> `{}` and from
then on these events:

- `state {state, text}`
- `action {n, verb, label, x, y, ok, err, ms, at_ms}` (`at_ms` counts from the request)
- `turn {n, look_ms, first_text_ms, first_action_ms, reply_ms, settle_ms, actions, pictures, tokens}`
- `spot {role, name, text, near, unread}`: what was found at the place of a click, before it is judged
- `confirm {id, title, detail, note, kind}`, `ask {id, text}`, `say {text}`, `guide {x, y, r, ry, label}`
- `task {result:"done|fail|stopped", text, seconds, turns, actions, first_action_ms}`
  (and `asked`: all that the person has asked for)

## The page for phone and Mac (`khubin/remote`)

Off by default. Runs inside the core process, listens on 127.0.0.1 only (port 8899) and is published to the person's own
tailnet with `sudo tailscale serve --bg --https=8443 http://127.0.0.1:8899`, which the person runs once themselves; the
app only looks whether it is there (`tailscale serve status --json`) and shows the command when it is not. Never use
`tailscale serve reset`: another service on this machine is published the same way.

    class Hub(Protocol):                         # implemented by core/app.py
        def submit(self, text: str, spoken: bool = False) -> None: ...
        def stop(self) -> None: ...
        def resume(self) -> None: ...
        def answer(self, id: str, yes: bool | None, all_: bool = False) -> None: ...      # None: nobody answered in time
        def reply(self, id: str, text: str) -> None: ...
        def listen(self, on: bool, dropped: bool = False, device: str = "") -> None: ...    # sound from this page goes to the ears;
                                                     # dropped: nobody has ended it, so what was half said approves nothing;
                                                     # device: its name, from which the bar knows what to draw
        def pcm(self, data: bytes) -> None: ...      # 16 kHz mono s16le
        def drafting(self, on: bool) -> None: ...    # they begin to say or write something: no countdown may run out now
        def shown(self, id: str) -> None: ...        # only now is this question on the phone's screen: what was said before
                                                     # is no answer to it
        def watch_screen(self, on: bool, fps: int = 10) -> None: ...   # then Remote.frame(jpeg, size) is called
        def now(self) -> dict: ...                   # state, text, sub, card, mic, language: for a page that just joined;
                                                     # answer_wait_s: how long the core waits for an answer
        def changed(self) -> None: ...               # devices or connections changed: save settings, tell the bar

    class Remote:
        def __init__(self, hub: Hub, *, origin: str, owner: str | None, devices: list[dict], port: int = 8899, language: str = "th"): ...
        async def start(self) -> None               # raises OSError when the port is taken
        async def stop(self) -> None
        def new_code(self) -> dict                  # {"code", "url", "expires_at"}: for the QR code on the desktop
        devices: list[dict]                         # {id, name, key (public), paired_at, seen_at}: stored in settings
        connected: list[str]                        # names of devices connected now
        def revoke(self, id: str) -> None
        def frame(self, jpeg: bytes, size: tuple[int, int]) -> None
        def event(self, name: str, **p) -> None     # what the bar is told too: state, transcript, level, say, confirm,
                                                    # ask, close_card, mic, usage, action, task

    async def find_address(port) -> dict            # {"origin", "owner", "published": bool, "command", "problem"} from tailscale

Access: exact Host and Origin (with port), the owner's Tailscale login, a one-time pairing code, then a private key on
the phone that cannot be exported and that signs every connection and every approval. No cookies, nothing secret in an
address. Stop always works at once and is never rate-limited. A connection has 3 s to sign in; when too many wait, the
oldest one from the busiest address has to go, so that nobody can keep the person's phone out.

Stop is in view in every arrangement, also above the phone's keyboard. A question that does not fit there, or on a small
phone, gets the room of the capsule and the picture; its yes counts only after all of what it is about was on the screen. A
countdown ends too when somebody touches the question, or is writing when it comes. After 60 s without an answer (sooner, when
`answer_wait_s` is less) the request ends as if nobody had been there, not as if they had said no.

The voice waits in the page and not in the line, so that Stop, answers and typed words overtake it. It travels as 8 bit
µ-law, and as 4 bit ADPCM once more than 0.6 s of it is waiting (short commands are understood a little worse then).

## Settings (`settings.json` in the settings folder, on Linux `~/.config/khubin`, folder 700)

| key | default | meaning |
|---|---|---|
| `language` | `"th"` | language of the bar and settings: `th` or `en` |
| `model` | `"standard"` | `standard` (Opus 5.6, low effort: measured fastest and most precise), `careful` (more thinking), `light` (Haiku 5.5, costs less); the ids belong to the brain that is used |
| `speed` | `"normal"` | mouse and typing: `slow`, `normal`, `fast` |
| `confirm` | `"ask"` | `ask`: always wait for a yes. `countdown`: sending something the person asked for goes ahead after `countdown_s` unless stopped; deleting, paying and destructive commands always wait |
| `countdown_s` | `5` | 3 to 30 |
| `instructions` | `""` | the person's own standing instructions, up to 4,000 characters |
| `hotkey` | `"super+j"` | opens and closes the bar. The default is that of the system: `host.DEFAULTS` |
| `listen_on_open` | `true` | start listening when the bar opens, if there is a microphone |
| `mic` | `""` | microphone id, empty for the default |
| `theme` | `{"background":"","text":"","accent":""}` | empty means Khubin's own colours |
| `position` | `"center"` | where the bar sits at the top: `left`, `center`, `right` |
| `remote` | `{"on":false,"devices":[]}` | the page for phone and Mac |
| `start_early` | `true` | begin with steps that can be undone while the person is still talking |
| `hearing` | `{"way":"own","of":{}}` | who turns speech into words: `own`, `openrouter`, `openai` or `other`, and what belongs to each of them: address, model, and how many seconds the test sentence took. A key never stands here |
| `mic_off_s` | `60` | the microphone closes after so many seconds without a voice, 5 to 3600, but not while a request is at work or asks something; `0`: never by itself |
| `sentence_end_s` | `0.6` | so much silence ends a sentence, 0.4 to 3. But "stop", "wait", "no" and "stop listening" count at once |
| `sensitivity` | `"normal"` | how readily a sound is taken for a voice: `low`, `normal`, `high` |
| `answer_wait_s` | `300` | how long a question waits before the request is given up, 30 to 3600 |
| `go_on_after` | `40` | pictures for the AI since the person's last words before they are asked whether to go on, 5 to 500 |
| `hand_wait_s` | `1.6` | after a movement of the mouse the AI goes on when it has been still for so many seconds, 0.5 to 10 |
| `blocked_apps` | password managers | programs the AI never clicks or types in |
| `updates` | `true` | ask GitHub once a day whether there is a new version; installing it is always the person's own click |
| `debug_log` | `false` | also write what was asked and done to the log |

A file that cannot be read is put aside as `settings.damaged` with the first change, because it may still hold the person's words.
Starting together with the desktop (`at_login`) is a setting too, but not in this file, because the person can also switch it off
in the settings of the system: see `host.login_is_on`.

## The action language

See `core/actions.py` and the prompt in `core/prompt.py`. A reply is only action lines. The AI is asked to put every
step it can predict in one reply and to end with `look` when it needs to see the result, or `done "..."`.
A sentence that only begins like an action ("done with the first field, now the second") is a remark. "click the Save button" is
an error on purpose: passed over as talk, the lines after it would still be carried out.

## Style

- Plain Python 3.12, type hints, `from __future__ import annotations`. Small files. No frameworks beyond those named.
- Comments say why, not what. Every sentence the person can see is there in Thai and English: in `core/texts.py`, or, when
  only our own pages need it, in `ui/words.py` and `remote/web/words.js`; what names a system in `host/`; those of `khubin doctor`
  and of the installation stand there themselves.
- Tests: `tests/` with pytest; anything needing a screen runs on a private virtual desktop (`bench/desk.py`), never on
  the person's own display.

## Measured (26 December 2026)

On virtual desktops like the target machine, with GNOME's animations on, real programs and the real AI (`standard`):

- `python -m bench.run`: 206 tasks in Thai and English. 80 are from the time when Khubin was built; 126 came later, from two
  testers who had not taken part. Of those it did 122 at the first meeting. After the repairs, three rounds over all of
  them: 616 of 618. What went wrong was a letter whose words landed in the bar while Khubin was starting, and an arrow
  whose head lay below a hint of LibreOffice; both have been dealt with since.
- Half of the requests are finished after 7.3 s, nine of ten after 15.3 s. The first step comes 1.4 s after the request (nine of
  ten: 2.0 s). "Scroll down" or "close the tab" takes 0.1 s, because no AI is asked.
- A thing that drifts at 45 px/s was hit 45 of 45 times, at 110 px/s 43 of 45.
- The guard asked 8 needless questions in 260 ordinary steps.
- From the phone's page Stop takes 0.04 s, and a spoken request was carried out 12 s after the tap on the microphone.
- `./install.sh` takes 11 s with a fast line. The speech recognition comes later, while one goes on.

Not measured, because no test may touch the person's own desktop and none of these was at hand: their real screen and its
graphics card, a real phone, a real microphone, AnyDesk, the page through `tailscale serve`. The lock screen of GNOME is tried on a virtual desktop
(`tests/driver/linux/test_lock.py`), those of macOS and Windows on real machines (`tests/real/test_locked.py`).
