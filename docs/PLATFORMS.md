# One Khubin for Linux, macOS and Windows

DESIGN.md says what Khubin does and how its processes talk to each other. This file says how the same program runs on three
systems: what is shared, what every system has to bring along, and where it lives. Where the two disagree, this one is newer.

## The idea

What Khubin *decides* knows no system: whether a click still hits what the AI saw, whether the screen has come to rest, whether
a movement was the person's hand, when to ask. All of that is written once and tested once. What *touches* the computer is small,
stupid and different: take a picture, press a button, list the windows. Each system has a folder with these things, always with the
same names and the same meaning.

    shared                                    linux        mac          win
    khubin/core, ears (hearing), remote
    khubin/driver/*.py                        driver/linux driver/mac   driver/win
    khubin/ui/*.py, ui/web                    ui/linux     ui/mac       ui/win
    khubin/ears/listener.py, ...              ears/linux.py ears/mac.py  ears/win.py
    khubin/host/__init__.py                   host/linux.py host/mac.py host/win.py
    khubin/core/commands.py                   (one list of harmless commands for each shell: the same work everywhere, so it is shared)
    packaging/                                packaging/linux, mac, win

Three rules:

1. **Shared code never asks which system it runs on.** No `sys.platform` outside `driver/system.py`, `ui/system.py`,
   `ears/system.py` and `host/__init__.py`, which pick the folder. When shared code needs to know something, the system's folder tells it,
   by a method or a value with a name that says what it means ("sees_us", not "is_linux"). `tests/test_structure.py` holds this rule.
2. **A system's folder never decides.** If a rule would be the same on two systems, it belongs into the shared part.
3. **A folder may only import what its system has.** `driver/mac` is never imported on Linux, except by tests that bring stand-ins
   for the frameworks. Everything else must be importable everywhere.

Python 3.12 to 3.14. Supported: Ubuntu 24.04 and other desktops on Xorg; macOS 15 and newer on Apple silicon; Windows 10 22H2 and
Windows 11, x64 and ARM64.

## Places on the screen

- **The screen in use.** With several monitors the AI sees one of them: a picture of all together would be too small to read. It is
  the one on which the program in front lies for the most part (while our own bar has the keyboard: the program behind it), or, when there
  is none, the one with the mouse. A system only tells which `monitors()` there are and `use`s the one it is given; `service.py`
  chooses. Only `look`, the last wait before it (`settle {final:true}`: a program may have opened elsewhere) and `where`, while the
  AI is not at work, may change to another, so everything between two pictures speaks of the same one.
- **px**: real pixels of the screen in use, from its top left corner. Everything in the shared part of the driver counts in them.
- **desktop places**: how the system itself counts, over all monitors: root pixels on X11, points on macOS (they may be
  negative), physical pixels of the virtual screen on Windows. Only the system's folders and the accessibility readers know
  them. `Monitor.px(x, y)` and `Monitor.desktop(x, y)` turn one into the other; `density` is the number of px in one of its units.
- **image px**: pixels of the picture that the AI saw, always with the number of that picture.
- **css px**: what our pages count in, from the top left corner of the screen in use. `scale` = px per css px.

A `Shot` remembers on which monitor it was taken (`where`). An action for a picture of another monitor than the one in use now is `stale`.
The `id` of a monitor is 0 when it is the only one. So a second one that is plugged in makes the last picture `stale` too.

## The driver

    service.py    answers the core, spread over threads; which monitor is in use
    same.py       is it still the same target?
    settle.py     has the screen come to rest?
    monitor.py    the live picture for the phone, and whether much has changed
    pictures.py   Shot, Album, making pictures smaller, JPEG
    own.py        our own windows; `Unseen` for a Screen whose pictures are without them
    mouse.py      how one travels, clicks, drags and scrolls
    person.py     what counts as the person: tremor, Esc Esc, shortcut, takeover; how long their Ctrl is waited for
    apps.py       finding, starting, addresses (what is allowed and what is meant)
    apps_names.py names of programs in Thai and English
    a11y.py       keeps the reader of buttons alive, which is a process of its own; and what a reader has to answer
    a11y_roles.py the kinds of things there are, and which of them are of use
    a11y_items.py which of all that is in a window the AI is told, in what order and words, and what stays secret
    keys.py       how people and models write keys, and how fast text is typed. The names in it are those of X ("Return", "Control_L",
                  "Super_L"); each system turns them into its own numbers. Super_L is the Command key on a Mac and the Windows key on
                  a PC. "cmd" is the key that copies and pastes, `COMMAND` of the system: Ctrl, or Super on a Mac
    terminals.py  what runs in a terminal, from the list of all processes
    stop.py       who may act right now
    lookout.py    the watch over the person in a process of its own, for a system that needs that (`WATCHER`)
    system.py     THE CONTRACT: what a system has to bring along, with types. `here` in it is the folder of this computer

Only `__main__.py` takes `here` and hands it to the service; everybody else gets what they need of it as an argument, and nothing shared
imports from the folder of a system. So all of it can be read, and tested, on a computer without any desktop. A system's folder may import
from the shared part. `driver/linux` is the example: `desktop.py` in it is the list of all that is asked for.

Read `driver/system.py`: it is the full list. What is behind it:

**Pictures.** `Screen.grab()` gives the whole screen in use as numbers 0x??RRGGBB, as fast as the system can (below 15 ms for 4K; it is
called up to 50 times a second while we wait). On X11 our own windows are in that picture and are taken out afterwards
(`sees_us` is true; `without`, `without_drawings`, `hidden`, `programs` and `shape` do that). macOS and Windows can leave them out
themselves: there `class Screen(own.Unseen)` has nothing to do for that, and `sees_us` is false. The picture for the phone
(`Screen(with_us=True)`) should show our drawings. The AI is to see its own circles and notes too, `with_drawings` gives that picture; what is
compared before a click is always the one without them. No picture has the arrow of the mouse in it.

A stream of pictures is some 20 to 60 ms behind what the programs draw, and between two steps we wait for only 20 to 50 ms of quiet. So
`catch_up()` is asked before anybody believes that the screen is at rest, and `part()`, by which a click is decided, waits by itself.

**Windows.** `clients()` and `active()` are called as often as `grab()` and must be cheap (a few ms). The answer lists only what a
person would call a window: no tooltips, no shadows, nothing cloaked or on another desktop unless `is_shown` says no.

**Clicking through ourselves.** The AI works on what is below our bar. `Screen.let_through(ids)` makes these windows of ours
transparent for the mouse for the length of a `with` block. Where a process may not do that to the window of another (macOS), it asks
our own ui over the core: event `aside {n, on}` up, `aside_done {n}` down. The system gets a function for that in `prepare(aside)`, which
returns only when it is so. A Mac gives the bar the keys while another program stays in front: nobody can see that from outside, and nobody
else can give them back. So the ui says it (event `keyboard {on}`, handed to `ours_has_keyboard`), and `activate` asks for `aside` on and at once off again
when that is so. When the ui does not answer within half a second, nothing is pressed, and it hears `on:false` at once: it may only have been slow.

**The mouse.** `Hand` knows five things: go to a place, press, let go, turn the wheel, and be alone for a moment. It marks or notes
what it sends, so that `Watch` can tell it from the person. On a Mac the first click into a window behind only brings it forward
(`first_click_is_lost`): there every click does that first.

**The person.** `Watch` is a thread that
hears every key, button and movement of the computer, throws away our own, and tells `Person` about the rest in plain words: `moved`,
`button`, `wheel`, `touched`, `key`, `shortcut`, and `turned_to` when another window has got the keyboard (see `person.py`). `Person`
decides. From the hand on the mouse to the stopped AI it may take 100 ms at most, whatever else is going on.

- On a real Mac a thread of the driver has needed up to 125 ms for that beside others that compute, on Windows up to 824. There `WATCHER` names a module, and `Watch`
  and `Person` live in a process of their own, which `lookout.py` starts, teaches and replaces when it dies. For the folder nothing else changes: the same
  `Watch`, which must not take for granted that Hand and Keyboard are in its own process (`person.driver` is the number of theirs, and Windows has a
  mark on each event). In there `Screen` is only asked about windows and the pointer.
- `Watch.sees()` says whether the person would be noticed. If not, no step is taken: `blind`. On a Mac Esc twice stops the AI also while macOS does not let
  us listen, and while a password field hides the keyboard: then Esc is a shortcut of ours, as long as the AI is at work.
- macOS 27.3 shows a mark in the menu bar for as long as somebody listens. So the service says when nobody uses us (`rest`); the shortcut has to go on, and does, because
  on a Mac it is not the driver that hears it (see "The ui").
  What was typed meanwhile nobody knows, and then the core must not take a command line for ours (`person.gaps`).

**The main thread** belongs to the system: `System.run(work)` gets what the driver does as a function. macOS tells about keyboards and programs only in the main
thread, while an event loop turns there; it gives `work` to another one.

**Keys.** `Keyboard.type` writes any text whatever layout is active, no faster than the program can follow, asks before every piece
whether the same window still has the keyboard, and stops between two characters when it is told to. The pace is the same on every system
(`keys.PACES`), because the core has to know how long a text may take. A Ctrl that the person holds is waited for with
`person.wait_for_modifiers` before anything goes out. On a Mac `fields.py` asks afterwards whether the text stands in the field that was clicked, and says `garbled` when it does
not; before the first letter it waits until that field has the keyboard, which takes a while on a page that is still loading, and types nothing when something else keeps it.

**Programs.** A system lists what is installed (`programs`), knows which of them a window can belong to (`owners`) and what the person
has chosen for an address or a file (`default_for`), and starts one. Which one is meant, whether it is on its way already, and whether its
window needs the keyboard is decided in `apps.py`. `categories` are words of the freedesktop menu on every system: with at least
`WebBrowser`, `FileManager`, `TerminalEmulator`, `TextEditor`, `Calculator`, `Spreadsheet`, `WordProcessor` and `Email` people can ask for
"the browser" without a name. Ids of single programs can be added to `KINDS` in `apps_names.py`.

**The reader of buttons** (`READER`) is a process of its own, because a program that hangs can hold it up for seconds. What it is asked and
has to answer stands in `a11y.py`; it counts in desktop places. It makes an `Item` of everything that can be used and lets `a11y_items.py`
sort out which of them the AI is told.

**Not allowed, out of reach, locked.** Three more answers that `look` and `act` can give:
- `not_allowed` with `{what: "screen" | "control"}`: macOS has not been told that we may see the screen or use the mouse.
  `allowed {}` -> `{screen, control, why}` asks without a prompt (the doctor does), `allow {what}` opens the system's own question or page.
  Before every picture and every step the driver looks at `System.allowed()` itself, so the answer has to be quick.
  On a Mac `why: {screen: "asking"}` stands beside it: with the first picture macOS asks a second time, about its own window picker. The driver takes that picture as soon as the screen is
  allowed, so that the question comes while the page about it is open and not in the first request (`rights.Second`). After about a month it comes in the middle of a request: the same
  page opens, and the request goes on after the answer. The driver is not started anew for it, or macOS might ask again.
- `out_of_reach`: the window belongs to a program that runs with more rights than we have (Windows: "as administrator"). Only the
  person can use it. Asked for the window below a click, both ends of a drag, and the window that gets keys or the wheel.
- `blind`: nobody would notice the hand of the person, or the system hides their keys while a password is asked for. Nothing was pressed.
- `locked` with `{by: "lock" | "uac"}`: the lock screen, or a question of Windows that no program may see. A screen saver counts as the first, and so
  does a screen that is only dark, because the display of a Mac sleeps or GNOME has blanked it; on Windows that is not noticed. `locked {}` -> `{by}` asks
  without wanting anything: for the microphone, see DESIGN.md. Tried on real machines with `python -m pytest -s tests/real/test_locked.py`.

All of these end the request, because no other step would help. The bar shows a card that says what to do, with "Try again"; its words are in
`host.TEXTS` where they name the system, else in `core/texts.py`: `not_allowed_screen`, `not_allowed_control`, `out_of_reach`, `locked`,
`locked_uac`; a second line, if there is one, has the same name with `_sub`. For `not_allowed` the core opens
the page of the first start about this permission (see there), whose button lets the system ask. When the person tries again, the AI is told why its step was
not done (`prompt.WHY`).

**Which monitor.** `look` answers with `where: {id, x, y, w, h, scale}` (desktop places); so does `where {}`, asked when the driver has
started and before the bar is shown (for at most 0.3 s: a driver that hangs does not hold up the bar). When it is another one than
before, the core hands it to the ui (`screen {id, x, y, w, h, scale}`), before `show` and before the next drawing, and to a new ui right
after its `ready`. The ui brings bar and drawings to that monitor.

### The driver on Windows

- **Pictures.** Windows 11 with the updates of 2026 leaves our windows out of our own pictures (`capture/session.py`). Windows 10, older Windows 11 and the servers cannot:
  there `sees_us` is true, and for a picture for the AI and for the place of a click our ui hides the bar and the drawings from all pictures for a tenth of a second
  (`curtain.py`, a thread that the ui starts). Whoever looks through AnyDesk sees them blink then. Which of the two it is `Screen` finds out by trying.
- **Hands and watch** share a page of memory (`ledger.py`) besides the one of `lookout.py`. Every event that we send carries a mark with a number, and a press counts as done when
  the watch has seen that number: Windows never says that it has thrown something away. What does not come back within a second is `blind`.
- **Text** goes out as characters without a key, each one when the window has fetched the last. The text box of Notepad in Windows 11 garbles them: it gets its text over the clipboard,
  whose content is put back. Where Windows can say what stands there now, it is asked, and what is wrong and cannot be put right is `garbled`. `boxes.py` chooses the way; programs that
  nobody has tried get at most one character in 15 ms.
- **Windows that run as administrator** take nothing from us, and while one is in front the mouse is dead everywhere: `reachable` is false for all windows then.
- `tests/driver/win` tries all this on every computer against an imitation of Windows. `python -m tests.real.win.driver out`, `...hands out` and `...walls out rights uac` do it on a real one.

## The ui

    app.py       connects the core with the windows
    bar.py       where the bar sits, how it glides and makes room, which parts take the mouse
    glass.py     which drawing makes sense, following the mouse, when the sheet is there
    panel.py     the settings window, choosing a shortcut
    page.py      messages between a page and Python, whatever shows the page; what the page may load
    web/         the pages: the same on every system
    system.py    THE CONTRACT for the ui. `load()` gives the folder of this computer; only `__main__.py` asks for it, so everything else
                 can be loaded and tested on every computer

A system brings along six classes: a main loop with timers and what is asked about the screen (`Kit`), a view that shows one of our pages
(`View`), three kinds of windows (`BarHost`, `GlassHost`, `PanelHost`), and the whole keyboard while a shortcut is chosen (`Keys`). Its folder
offers them as `system`. The shared part makes one Kit, then Bar, Glass and Panel, and each of these makes its own page and window: first the
View, then the window around it. What the windows of a system have to know of each other lies in its Kit, which all of them get.

Everything happens on the main thread, and nothing there may take long: Stop is a button of the bar. Whatever of ours a system calls (a timer,
`heard`, `on_focus`, `closed`) may fail. That goes to the log, and the system does not notice: an error that gets out into Cocoa or into a hook of
Windows ends the process.

**All places are css px from the top left corner of the screen in use.** Where that corner is, only the system's folder knows: it adds it
when it moves a window, and takes it away from the place of the mouse. `Kit.use(monitor)` only remembers which one it is; the shared part
then puts bar and drawings there. Until the core has named a monitor, it is the main one, and so it is when the one in use has been unplugged. After
every change of the monitor, its resolution or its scale the shared part calls `move`, `take_input` and `fit` again: that is the moment for a
window to get its new size in px. The bar always has the same size in css px.

**What a View has to see to.** `page.py` says what a page may load (`served(path)`: the file and its type, or None), where it is
(`address(name)`) and what the policy is (`POLICY`, or `policy(source)` for a view that cannot have the scheme `khubin:`). The page says
`T.send(...)`, and `common.js` finds the way out by itself: a message handler called `khubin` in WebKit, `chrome.webview` in WebView2. The other
way the text goes into `T.receive(...)` as an argument, or as a string message of WebView2. Everything else that a web view does by itself is
wrong for us:

- It goes to its own address and nowhere else: no links, no new windows, nothing dropped onto it. It keeps nothing: no cookies, no cache,
  no history. No camera, no place, no other permission.
- The first click counts, and the page notices the mouse above it, although another program has the keyboard. When the mouse leaves what
  can be seen of a window that is mostly empty, the page hears that it has left, also while it is still inside the window.
- Where the page cannot hear the mouse by itself, somebody in the system's folder tells it: `tell('{"e": "mouse", "p": {"x": 120, "y": 30}}')`,
  css px in the page, and without a place when the mouse has left; now and then also while it rests, because the page changes below it.
  WebKit on a Mac is deaf to movements while another program has the keyboard. With `"click": true` the button at this place is pressed: for a sheet of
  drawings that lets every click through, with a window of its own over the small x's (Windows).
- A page that nobody sees still hears what it is told, answers, and has working timers.
- No keys and no wheel of a web browser: nothing that reloads, prints, searches or enlarges. But Tab reaches every button. No help with
  writing: no spelling, no completing, no translating. The menu of the right mouse button (the page asks for it only where there is text)
  offers to cut, copy, paste and select, and what an input method needs.
- With `exact` nothing enlarges the page, also not the person's wish for larger letters: its places are places on the screen.
- When its process is gone, `died(why)`: page.py loads it again and tells it everything, up to three times a minute.

**The bar** floats above everything, also above programs in full screen, and is there on every workspace (Space, virtual desktop), like the
drawings. It is in no dock, no taskbar and no Alt+Tab, and nobody but us closes
or hides it. It takes the mouse only at `take_input`, whose round corners `rounded()` in `bar.py` cuts into plain rectangles. That has to hold for a
click that jumps there from far away, as those of the AI and of a remote desktop do: whoever switches the whole window on and off while the mouse
moves loses some. Where the window itself is cut (Windows), nothing is seen outside of these places either: leave some px more, for the soft
edge and a thin shadow.

**The keyboard** comes to the bar only by `take_focus`, and `drop_focus` gives it back to the window that had it. The page lives on `on_focus`, so
every wish ends in one: `(True, False)`, or `(False, False)` when it came to nothing. Until then the page takes it that somebody is about to
write, and the AI keeps still. A wish has an `age` when they have just started us: whoever has clicked or pressed a key since then is writing
elsewhere and must not find half of it in our bar. With `back` the system has only borrowed the keyboard (GNOME for its menus and for
switching the layout), and the writing goes on after that; a system that never does this never says so.

A Mac gives the bar the keys while another program stays in front. From outside nobody can see that, and nobody else can give them back. So the
ui says it (`keyboard {on}`), and `aside {on}` gives them back too.

**The drawings** lie above everything: the system's own bars, menus as far as possible, and our bar. `fit()` returns the size that the sheet really
has: on X11 it is one row short of the screen, because GNOME would take it for a program in full screen. So does Windows. A sheet that swallows
every click would be a disaster: when in doubt, let everything through.

**The settings window** is an ordinary one. It exists from the start, unseen, because the driver has to know from the start which windows
are ours. When it goes, the program that was in front before has to be there again; macOS does not see to that by itself.

**Keys**: `COMMAND`, `FREE` and `HOLD` are for the advice about shortcuts, `NAMES` for the keys that the pages draw and speak of ("Hold Cmd or
Ctrl together with it"). `taken()` lists what the system uses itself; on a Mac that is Cmd+Space, on Windows Super+L.

**The shortcut that opens the bar has one owner on every system.** On Linux it is the driver, which hears every key anyway (`Watch.set_hotkey`). On a Mac it is the ui
(`Kit.hotkey`, by RegisterEventHotKey): macOS tells only a program with windows, wants no permission for that, and so the shortcut works on the first day and while a password
field hides the keyboard from everybody else. The ui learns it from the settings, registers it, and tells the core `hotkey {}`; when it is taken it says so itself. The driver of such a system is told
the shortcut too, as everywhere, but only so that it does not take these keys for the person's hand on the keyboard: its `set_hotkey` answers "", it never calls `person.shortcut()`, and
while nobody uses us (`rest`) it may be deaf. Were both to tell of it, the bar would open and close in the same moment. While a new shortcut is being chosen, `Keys.start` lets go of the old one.

**An icon** in the menu bar (macOS) or the notification area (Windows) opens the bar and the settings and ends Khubin. GNOME has none. Nobody can
rely on it: both systems may hide it. Through the same function comes what the system itself wants of us: to come up when they start Khubin
once more, or to leave.

**Further windows** that a system needs, such as one that catches the clicks on the small x's, stand in `Kit.others`: the driver has to know that
they are ours.

New messages, in the way of DESIGN.md:

- to the ui: `screen {id, x, y, w, h, scale}` (desktop places): the monitor in use. Bar and drawings go there. It has to come before the
  first drawing for another monitor; the same one again does nothing. `id` is 0 when it is the only one, so a system finds it by its place.
- to the ui: `aside {n, on}`: the AI is about to click on what lies below our windows, or to write there (`on`), or has done so. From the ui:
  `aside_done {n}` when nothing of ours takes the mouse any more and the bar has given the keyboard back. Before it writes, the driver of a system that
  needs this asks for `on` and at once for the end of it: the bar must not be deaf for as long as a text takes. When the end comes while the
  keyboard is still on its way, there is one answer for both, once it has gone. Should nobody say that it is over, the
  bar takes the mouse again by itself after 10 s: a driver that dies in the middle of a click must not leave a Stop button that cannot be pressed.
- from the ui: `keyboard {on}`: the bar has the keyboard, or no longer. It is for the driver of a system where that cannot be seen from outside,
  because `active` and `gets_keys` in its contract mean our windows too. The core has to pass it on there; on Linux nobody needs it.
- from the ui: `wanted {}`: they want the bar, from our icon or by starting Khubin once more. The core opens it as with the shortcut (`show`),
  because the AI and the ears have to wake up too.
- from the ui: `hotkey {}`: the shortcut was pressed, on a system where it belongs to the ui.
- from the ui: `ready` has `others:[id, ...]` too, see above.

**On Windows** (`ui/win`) the pages are shown by WebView2, a part of Windows, through `ctypes` alone. What is special there:

- `WebView2Loader.dll` (Microsoft's, BSD) has to lie in `ui/win`, for the processor of the Python that loads it. The build puts it there; from the source folder
  `python tools/fetch_webview2.py` does. Pages come from `https://khubin.example`, a name that nobody can own; every request is answered in our own process
  (`page.served`), with the policy and `sandbox` in its headers, so a page has no origin, no cookies and no storage. Crash reports of WebView2 to Microsoft are off.
- The bar is cut into shape (`SetWindowRgn`); Windows decides about each click. The sheet of the drawings never takes the mouse; `Catcher`, a window that consists only of the
  small x's, tells the page of them. WebView2 renews itself every few weeks, and see-through pages have broken before. So the sheet proves once, on 24 x 8 px in a corner of the
  screen, that one can see through it (`glass.py`). As long as it has not, there are no drawings.
- A missing or old WebView2 (below 120) is `host.trouble()` = `no_webview2`: words in the terminal and in a box that say where to get it, and a line of `khubin doctor`. When the ui
  fails for another reason, the core tries again three times and then says `no_bar`, in a box too: a notification would go unseen into a list while "do not disturb" is on.
- The driver asks for `Curtain` (`driver/win/curtain.py`) in our process where Windows cannot leave our windows out of its pictures.
- The keyboard: `front.py` sends an empty mouse event marked `0x4B424D31` when Windows does not let us come forward. The driver knows it (`driver/win/send.py`).

**Testing it.** On every computer, without a screen: `pytest tests/ui tests/test_ui_logic.py tests/test_ui_pages.py` (it needs `pytest`,
`pytest-asyncio`, `playwright`, `pillow` and Chrome).

- `tests/ui/pretend.py` is a system in memory with a clock that is turned by hand: the contract in a form that runs.
- `tests/ui/test_contract.py` reads the folders of all systems and says what is missing or has another name.
- `tests/ui/desktop.py` is a desktop made of Chrome tabs, for the whole ui with its real pages. `python -m bench.ui_gallery --chrome` takes
  pictures of everything on it.
- **A new folder is ready when `python -m tests.ui.real` says so on the system itself.** It opens the real windows and takes them through the
  contract, one line for each thing that holds or does not. `tests/ui/test_real.py` does it on Linux on a virtual desktop, elsewhere with
  `KHUBIN_REAL_DESKTOP=yes`. It has no hands: whether clicks go through the bar belongs into the tests of each system. For Windows those are
  `python -m tests.real.win_ui` (the ui alone) and `python -m tests.real.win_whole` (all of Khubin, the `khubin` command, and what stays behind).
  `python -m tests.real.win_use Khubin-Setup.exe --out out` uses the finished installer like a person: first start, an AI that is a stand-in on the same
  computer, real programs, everything that goes wrong, and with `--rest 15` a quarter of an hour of peace.

## The ears

`ears/system.py` picks who records: `ears/linux.py` (PipeWire/PulseAudio), `ears/mac.py` (an Audio Queue) or `ears/win.py` (WASAPI), the last two
through `ctypes`, without a package. Each brings `microphones()` and `Recorder(mic, heard, lost)`; what they have to keep stands in `ears/system.py`,
which has `choose(wanted)` for all of them. `Mic` and `NoMic` are in `ears/mic.py`, because both sides need them.

When a microphone breaks off after it has worked for 3 s, the ears try the same one again for a second and a half: Windows ends a recording also when it
only sets the microphone up anew, because a call begins for instance, and macOS when its sound service starts anew. They never go over to another one:
a headset hears one person, the next microphone the whole room. Then it is `mic_lost`, as on Linux.

What a system forbids (the microphone switch of macOS or Windows) is `NoMic` with `denied=True`, from `microphones()` or from `Recorder`. The
ears pass it on: `denied` in their answer to `hello`, or `trouble {code:"mic_denied"}`. The bar then says where to switch it on
(`host.TEXTS["mic_denied"]`), and every time it opens the core asks again. Where a forbidden microphone gives silence instead of an error,
as on macOS, `ears/mac.py` asks for the permission itself; the recording then begins with the person's yes.

The models are not part of the download. The person starts right away by typing; `core/models.py` fetches them once, in the background, after the first
page has asked: first those of the eyes (12 MB), then those of the ears (665 MB). How far it is stands on the page about talking, in Settings > Voice and
in the menu ⋮. It can be put off (setting `fetch_speech`), goes on where the line broke, also at the next start, and tries again by itself. When
something has arrived, the ears are started anew.

## The first five minutes

    core/first_run.py    which page comes when, what counts as done, what each button means. Only decisions, on plain facts
    core/first_words.py  every word, Thai and English, also the names that macOS gives to its permissions
    core/welcome.py      connects that with the driver, the ears, the AI and the window
    ui/start.py, web/welcome.*   the window. web/card.js draws a page; the sections "AI" and "Voice" of the settings (web/ai.js, web/voice.js) use it too

It opens when the person starts Khubin and has not finished it, never at the login, and from the menu ⋮. How far they are is in the setting `first`. Nothing
is fetched or asked before they press Start, and the microphone does not open by itself before the page about it.

Later the same window shows one page alone when a request comes to nothing for want of something that only the person can give: the AI (`BrainError` with
`no_key`, `bad_key`, `signed_out`, `not_allowed`, `consent`) or a permission (`not_allowed {what}` from the driver). As soon as it is there the page closes and the
request goes on. On a Mac the page comes before the system's own question: its button sends the driver `allow {what}`. When a permission has been given, the
driver is started anew.

- to the ui: `welcome_window {open, aside}` (aside: hidden for as long as a practice request runs), `welcome {step, title, lines, ...}` (all that is on the
  page, see `First.view`), `scroll {direction, next}`, `speech {state, share, why, mb}`.
- from the ui: `welcome {do, value}`, `start_again {}`, `report {}`, `speech {fetch}`, and `ai {press, value}` or `hearing {press, value}` for a button on the page of the
  AI or of the speech recognition in the settings.
- `ready` and `hello` have the id of this window too: `start`.

`khubin/report.py` writes what "Report a problem" shows: only what it knows to be harmless. It opens the form on GitHub; nothing is sent by us.

Mac: whoever tells the core that the person has started Khubin calls `App.arrive`, not `App.show`: it opens the first start as long as that is not finished.

## The host

`khubin/host` is everything around the screen: folders, the channel over which the `khubin` command talks to the running program, starting
helpers without a black window and ending them with all they have started, a notification, starting with the login, a safe place for the key,
the defaults that differ (shortcut, programs that stay closed), and the words by which the AI is told where it is. Its docstring is the
contract: every name with its meaning. `NAMES` in it is the `__all__` of each module, so one that lacks something cannot be loaded.

    linux.py    everything for Linux. secret_service.py is the keyring, over D-Bus
    mac.py      everything for macOS. mac_app.py is what macOS expects of a program that it has started, see below
    win.py      everything for Windows. win_pipe.py is the channel, win_processes.py helpers and leaving, win_secrets.py the Credential Manager,
                win_api.py how functions of Windows are declared
    unix.py     what Linux and macOS share: socket, signals, groups of processes
    keyfile.py  keys in a file that nobody else may read: where there is no keyring, and below KHUBIN_HOME on every system
    kept_file.py  the sign-in of ChatGPT: a file, on Windows locked with their account, and the turn to renew it, one process at a time
    tied.py     programs of others that we start (llama.cpp), so that they end with us
    mac_apart.py  starts such a program on a Mac without lending it the permissions of Khubin

Each of these can be imported on every computer; what only its own system has, it imports inside the function that needs it. So what they
say and decide is tested everywhere (`tests/test_host.py`, `test_prompt.py`, `test_other_systems.py`).

Four of its values are data for shared code:
- `PROMPT`: words that fill the gaps `{like_this}` in `core/prompt.py`, and one paragraph `here` about the system. For Linux the finished
  prompt is compared with a copy, because it was tuned word by word: whoever changes it runs the bench.
- `KEYS`: the combinations that differ. Seven for the instant commands (`WAYS`), and six groups for the guard (`RISKS`): what sends, deletes for
  good, signs out, opens a box for commands. In the AI's words: "cmd" on a Mac, although the driver calls that key Super.
- `SHELL`: whose commands `core/commands.py` lets run without a question. On Windows nobody can tell PowerShell from cmd, so both have to
  find a line harmless.
- `TEXTS`: sentences that name the system or one of its settings, in Thai and English. They win over those in `core/texts.py`, and the lines of
  `khubin doctor` about the system are among them.

| | Linux | macOS | Windows |
|---|---|---|---|
| settings | `~/.config/khubin` | `~/Library/Application Support/Khubin` | `%APPDATA%\Khubin` |
| log | `~/.local/state/khubin` | `~/Library/Logs/Khubin` | `%LOCALAPPDATA%\Khubin\Logs` |
| models | `~/.local/share/khubin/models` | `~/Library/Application Support/Khubin/models` | `%LOCALAPPDATA%\Khubin\models` |
| channel | unix socket, folder 700 | unix socket, folder 700 | named pipe that only this person may open |
| key | Secret Service, else a file 600 | a file 600 | Credential Manager |

**The shortcut.** `DEFAULTS["hotkey"]` is what everybody starts with: on Windows Win+Shift+J, because Win+J belongs to Windows itself on some computers (Recall). Another program may
have it. The driver only says `taken`; the core decides (`App._grab_hotkey`): when the person has not chosen a shortcut themselves and the system names a
`second_hotkey` (Windows: Ctrl+Alt+J), it asks once more after a second and then takes that one, for good, and shows it in the settings. If that is taken too, or
the person's own choice is, the bar says so.

**Helpers on Windows** go into a job object of whoever has started them, first thing (`host.prepare`), so they end with it, also when it crashes. What they start themselves is not in it:
nobody has to say anything special when they open a program for the person, and that program stays when Khubin leaves. `kill_tree` ends a helper, our own programs below it
and its browser, and nothing else.

**Opened once more, and the end of the session.** macOS talks to the process that it has started, and that is the core: it wants to hear that we are open, says so when somebody
opens Khubin a second time (it starts nothing then), and asks to go when the person logs out. A process that does not listen is "not responding". So the core calls
`host.check_in(loop, again, leave)` once at its start. `mac_app.py` makes an application without a window of it, which looks for messages four times in a second beside asyncio. The answer says
whether the login has started us: macOS opens the app then like a double click does, without "background" on the command line. The ui is an application too, with the same class.

The keychain of a Mac recognises a program without a certificate from Apple only by the hash of one build: after every update it would ask for the
password of the Mac. So the key is in a file there, as long as we have none.

**A new version** is found, fetched and checked by shared code: `khubin/update.py` (what is believed) and `core/updates.py` (when, and what the person hears). How it takes
the place of the running one is `host.installer`, a small module for each system: `installer_linux.py` lets the `install.sh` of the new version do it, `installer_mac.py` takes the app out of
the disk image, compares it with the running one and has a shell rename both when we have left, `installer_win.py` starts Setup with `/UPDATE=1`. `prepare` does whatever can be done
while the person goes on working; `replace` begins the rest, waits for us to end, and Khubin comes back by itself. RELEASE.md says how a release is made.

`KHUBIN_HOME` moves all of it below one folder, on every system: for tests. Then the keys are in a file there, never in the person's own
keyring, and Khubin does not start with their login. `tests/conftest.py` sets it for every test, and as a second lock hides the session bus of the
desktop: a test that needs a keyring starts one of its own.

## The download for Windows

`packaging/win/build.py` puts it together (its first lines say how to call it), `khubin.iss` is the installer, `.github/workflows/windows.yml` builds, signs and tries both.

    %LOCALAPPDATA%\Programs\Khubin\      made by the installer, for one person, without an administrator. Khubin never writes there
        khubinw.exe                       a window program: Khubin itself and every helper (`khubinw.exe -m khubin.driver`)
        bin\khubin.exe                    the command. Only this folder is in the PATH. `khubin` alone starts khubinw.exe and gives the terminal back
        python314.dll  python314._pth     the Python of python.org, unchanged. Only what stands in the ._pth is looked at: no PYTHONPATH
        app\khubin  lib  licences         Khubin, the packages, all terms

- **`host.python()`** is khubinw.exe, also below `khubin.exe`. Nothing of ours has a black window as long as programs of others (`tailscale`, `claude`) are started with
  `CREATE_NO_WINDOW`; khubinw.exe is no terminal program and needs nothing.
- **It starts only modules of Khubin**, with `-X utf8 -B`. A new package goes into `requirements.in`; `build.py --lock`, then one build on Linux says whether both processors have it
  and whether it needs a DLL that a fresh Windows lacks. `khubin -m khubin.check` (check.py) tries everything on the spot: packages, helpers, WebView2.
- **Names that the installer knows**: every process holds the mutex `Local\Khubin.Alive` and ends when the event `Local\Khubin.Leave` is set (khubin.c). The AppUserModelID is
  `KhubinDesktop.Khubin`: the shortcut and khubinw.exe have it, and notifications have to use it. Start with Windows: the value `Khubin` below `...\CurrentVersion\Run`, with the command
  `"...\khubinw.exe" background`. Keys: `Khubin/<name>` in the Credential Manager. All of these the uninstaller takes away.
- **Update**: `Khubin-Setup.exe /SILENT /UPDATE=1`. It asks the running Khubin to leave (`khubinw.exe quit`), waits up to 10 s, ends what is left by the event, replaces the files and starts Khubin again.
- **Removing** takes away everything below `%LOCALAPPDATA%\Khubin`, and asks about `%APPDATA%\Khubin` and the keys. Without a person to ask (`/VERYSILENT`) these two stay.

## The AI

`core/brain.py` keeps the interface (`Brain`, `Usage`, `BrainError`, `Check`) and picks the one to use (`load()`). The ways to an AI are in `core/ways/`,
one file each, and the setting `ai` says which the person has chosen:

    chatgpt.py          their ChatGPT account, whose plan pays
    claude.py           Claude, with a key of their own
    openai_key.py       OpenAI, with a key. openai_protocol.py is how one talks to it and to
    other.py            every other service that speaks its protocol, with an address, a key and the name of a model
    gemini.py           Google Gemini, with a key
    local.py            a model on this computer: local_programs.py finds or fetches what runs it, local_brain.py talks to it
    way.py              `Way`: what the settings can ask of each of them
    shared              net.py (certificates, proxy), keys.py (the store of keys), purse.py (money and budget), grid.py (models that count places from 0 to
                        1000 instead of pixels), look_test.py (does an unknown model find twelve small buttons?)

`load()` looks at the settings every time, and `App.change("ai", ...)` makes new conversations: so another way, key or model counts from the next request on.
Before the first picture goes out `load()` raises `BrainError("consent")` when the way has something that the person has to agree to: with a free key Google may look
at the pictures, and Anthropic keeps what Opus 5.6 sees for 30 days. Anthropic does not let other programs offer the sign-in with a Claude subscription, so
there is none here, neither in the program nor in its documentation.

**Another computer in the local network** needs a permission of its own on a Mac (Apple's TN3179; tried on 15.8, 26.7 and 27.0). macOS asks at the first connection, and
refuses that one and all others at once, with `host.LAN_REFUSED`, until the person has said yes, there or in System Settings > Privacy & Security > Local Network. So
`once_allowed` in `way.py` goes on trying while somebody connects something. The internet, this computer, addresses behind the router and those of Tailscale need no
permission. A `.local` name is held back while macOS asks, for up to 35 seconds, and not found after a no.

A new way is a file with a class `Way` (name, costs, privacy, `connect` with a real test question, `disconnect`, `consent`, `brain`) and a class that keeps the interface
`Brain`; `ways()` in `ways/__init__.py` lists it, and `tests/ways/test_whole.py` wants a stand-in for it: a click has to arrive at the right pixel. Every sentence that is the same
for every AI names none (`core/texts.py`); a way brings along those that name its own.

`core/ai.py` is what the settings window talks to. Event `ai {do: look | connect | paste | cancel | choose | disconnect | agree | budget, way, ...}` up, and down comes `ai`
with everything there is to show, in the person's language: its docstrings say what is in both.

For the bench, whose desktops have no settings and no store of keys: `KHUBIN_AI=openai KHUBIN_KEY_FILE=/a/file` (see `core/ways/keys.py`).

Who wants to connect something else puts a file `brain.py` into the settings folder with a class `Brain` that follows the interface; `khubin
doctor` says when one is in use. The app for the Mac does not run it (`host.guarded`): with a file there any other program would have the permissions that macOS has given to Khubin alone. Nobody outside a brain knows whether there is a key, a sign-in or a program behind it:

- `models`: what can be chosen in the settings (`standard`, `careful`, `light`; the first one counts when it has not the chosen one).
  The settings window gets them as `options.models`.
- `check()` -> a list of `Check(ok, th, en, fix)`: its lines in `khubin doctor`. It may take some seconds.
- `BrainError(code, ...)`: for the codes in `core/texts.py` (`no_key`, `bad_key`, `limit`, `overloaded`, `network`, `refused`, `too_long`, `unknown`) the words
  are there. For anything else the brain brings them along: `says` (what is wrong) and `fix` (what to do; a command stands behind ": ",
  and the bar offers to copy it). `final=True`: asking again would end the same way, so nobody tries.
- `watch(report, say)`, a class method and a coroutine, if there is something that ends by itself, like a sign-in. It runs as long as Khubin.
- `on_a_desk()`, a function of its file, if the bench has to give it something on a virtual desktop: `{"env": {...}, "write": [folders]}`.

What differs for the AI from system to system is one short text (`host.PROMPT`): what the system is called, Cmd or Ctrl, where the menu is, how
windows are closed. The rest of the prompt is the same.

## Tests

- `tests/` runs everywhere without a screen. What belongs to one system has its folder: `tests/driver/linux`, `tests/driver/mac`, `tests/driver/win`,
  `tests/ui/...`. Tests of a system that is not this one run against stand-ins for its frameworks where that proves something, else they are skipped by name.
  Those that need a virtual desktop are marked `desk`: `pytest -m "not desk"` leaves them out.
- What Khubin *decides* for a system is tested on all of them: `Guard(win)`, `table(mac)`, `system_prompt(size, here=win)` and `harmless(line, "zsh")` take
  the system as an argument. The program itself gives none, and then it is that of the computer.
- `tests/driver/pretend.py` is a desktop that exists only in memory: windows with pictures, buttons that react, a person who can be played,
  monitors of different scale, our own windows in the pictures or not. `pretend_system.py` is what the driver gets of it: the contract as
  something that runs. All that is shared in the driver is tested on it, on every system. What a real `Screen`, `Hand`, `Keyboard` or `Watch` has
  to do can be read there. `tests/driver/test_contract.py` compares the folder of this computer with the contract: begin with that one when you
  write a new folder.
- A folder of tests for one system decides by itself what of it runs elsewhere. Only `tests/driver/linux` is left out as a whole on another system.
- Helpers are started with `python -m`, and find `khubin` through `PYTHONPATH`. The Python that is packed into programs for Windows ("embeddable")
  looks neither there nor in the working folder: the folder with `khubin` in it has to stand in its `python314._pth`.
- `tests/real/` drives the real desktop of a throw-away machine (GitHub's runners): never start it on a computer that somebody uses. It refuses to run
  unless `KHUBIN_REAL_DESKTOP=yes` is set. `python -m tests.real.mac.driver` takes the whole driver of a Mac through everything the core asks for, and
  `python -m tests.real.mac.rights` one that macOS has not allowed anything yet.
  `python -m tests.real.mac_use Khubin-mac.dmg out` uses the finished download as a person does: the first start, real tasks in real programs with a stand-in for the AI, and what goes wrong;
  `--rest 15` also looks at memory and processor time after a quarter of an hour.
  On a Mac, `python -m tests.real.mac_ui` uses the bar, the drawings and the settings with a real mouse and keyboard over another program, and `python -m tests.real.mac_core` opens
  the core as an app. GitHub's machines with macOS 27 show no web page in any picture, so there WebKit paints the pages into files (`mac_ui_face.py`).
  `python -m tests.real.voice_page out` walks through Settings > Voice in the real window of Windows or a Mac, in Thai and in English, and chooses another
  computer for the speech. `python -m tests.real.hearers ollama llamacpp speaches whispercpp localai` puts the real programs in the place of the played ones, on Ubuntu with
  Docker: it connects, asks, wakes, kills and finds them again. On Windows and on a Mac `python -m tests.real.hearers recipe` installs llama.cpp as we tell people to do it.
- GitHub runs them for every push and pull request (`.github/workflows/tests.yml`): all that needs no screen on Ubuntu, macOS and Windows (x64 and ARM64), and what needs one on Ubuntu. What is needed for
  it stands in `requirements-dev.txt`. Not every machine there is quick: a test that measures time has to allow for that.
- `bench/` stays Linux: virtual desktops with real programs and the real AI. `KHUBIN_BRAIN=/path/to/brain.py` gives the Khubin there a brain of one's own.
