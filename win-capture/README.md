# Pictures of the screen on Windows

`wincap/` gives the driver a whole monitor as numpy (height, width) numbers 0xFFRRGGBB, without our own windows in it, and says where something has
changed. Plain ctypes and Microsoft's own interfaces; no compiler and nothing to install on a person's computer. x64 and ARM64, Python 3.12 or later
(3.13 or later is better on Windows: before that `time.monotonic` goes in steps of 16 ms there, and settle.py depends on it).

It has never run on a real Windows yet. What was checked, and how, stands below; what is only believed is measured by `first_run/`.

In the ui, which owns the windows:

    from wincap.curtain import BAR, Curtain
    from wincap.monitors import prepare
    prepare()                                           # first of all, before the first window
    curtain = Curtain(lambda kind: [bar] if kind == BAR else [glass])
    curtain.start()                                     # curtain.handle goes to the driver, together with the handles of the windows

In the driver:

    from wincap.curtain import Cord
    from wincap.for_the_driver import DriverCamera, Repaints
    from wincap.monitors import monitors, prepare
    from wincap.screen import Own, screen
    prepare()                                           # here too
    s = screen(monitors()[0].handle)                    # one for each monitor, shared by all threads
    s.own = Own(bars=(bar,), drawings=glass, shown=[(x, y, w, h)], drawn=[], cord=Cord(curtain))      # each time the ui says something new
    camera = DriverCamera(s)                            # one for each thread
    picture = camera.grab()                             # as often as you like: usually nothing has changed, and nothing is copied
    for_the_ai, clean = camera.look()                   # the screen at this very moment, without the bar, and without anything of ours

| file | what it does |
|---|---|
| `screen.py` | chooses the way, goes on in another one when one breaks off; `Camera`, `Own` |
| `session.py` | first way: Windows.Graphics.Capture with a list of windows to leave out (Windows 11 with the updates of 2026) |
| `duplication.py` | second way: DXGI Desktop Duplication (Windows 10 and 11) |
| `gdi.py` | last way, and the one inside a Remote Desktop session |
| `curtain.py` | for the second and the last way: the ui hides its windows from all pictures for a moment. `Curtain` runs in the ui, `Cord` in the driver |
| `for_the_driver.py` | the questions of settle.py and same.py under their old names; `Repaints` in place of repaints.py |
| `gpu.py`, `com.py` | Direct3D and COM through ctypes; from the graphics card into numpy, upright, HDR as ordinary colours |
| `monitors.py`, `win32.py`, `mirror.py` | monitors and their scale, lock screen, the plain functions of Windows, what has changed where |

`requirements.txt` has the packages. The ui needs none of them for the curtain.

## Tests

    python -m pip install pytest numpy pillow ziglang
    python -m pytest tests

They run anywhere. `test_capture.py` plays through everything on a pretended Windows (`fakes.py`) with the bad habits of the real one.
`test_layouts.py` compares every structure, method, signature, id and constant with the headers of Windows, for x64 and ARM64, through the compiler in
the package `ziglang`. `test_first_run.py` rehearses the measuring script.

## First run on a real Windows

`first_run/first-run-on-windows.yml` is a workflow for GitHub's machines. By hand, on any PC:

    python -m pip install -r requirements.txt pillow
    python first_run/probe.py result

Please do not cover the red window with the green ones, which is there for about a minute. `result/result.json` has the numbers, the pictures lie beside it.
