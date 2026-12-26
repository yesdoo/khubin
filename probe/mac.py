"""First look at a real Mac: permissions, pictures, mouse, keyboard, accessibility."""
import ctypes, os, subprocess, sys, threading, time, traceback
from pathlib import Path
import numpy as np
from PIL import Image
import objc
import Quartz as Q
import ApplicationServices as AS
import ScreenCaptureKit as SCK
import CoreMedia as CM
from AppKit import NSScreen, NSWorkspace, NSApplication
from Foundation import NSRunLoop, NSDate, NSObject
out = Path(sys.argv[1]); out.mkdir(exist_ok=True)

def part(f):
    print(f"\n== {f.__name__}", flush=True)
    try: f()
    except Exception: traceback.print_exc()

@part
def permissions():
    print("screen", Q.CGPreflightScreenCaptureAccess(), "post", Q.CGPreflightPostEventAccess(), "listen", Q.CGPreflightListenEventAccess(), "ax", AS.AXIsProcessTrusted())
    for s in NSScreen.screens(): print("screen", s.frame(), s.visibleFrame(), s.backingScaleFactor(), s.localizedName())

def shareable():
    done, box = threading.Event(), {}
    def got(content, error): box.update(c=content, e=error); done.set()
    SCK.SCShareableContent.getShareableContentExcludingDesktopWindows_onScreenWindowsOnly_completionHandler_(False, True, got)
    if not done.wait(10): raise TimeoutError("no answer to getShareableContent")
    if box["e"]: raise RuntimeError(box["e"])
    return box["c"]

def pixels(image):
    w, h, row = Q.CGImageGetWidth(image), Q.CGImageGetHeight(image), Q.CGImageGetBytesPerRow(image)
    data = Q.CGDataProviderCopyData(Q.CGImageGetDataProvider(image))
    return np.frombuffer(data, np.uint8).reshape(h, row)[:, :w * 4].reshape(h, w, 4)

def shot(name, exclude=()):
    c = shareable(); d = c.displays()[0]
    f = SCK.SCContentFilter.alloc().initWithDisplay_excludingWindows_(d, [w for w in c.windows() if w.windowID() in exclude])
    conf = SCK.SCStreamConfiguration.alloc().init(); k = f.pointPixelScale() if hasattr(f, "pointPixelScale") else 1
    conf.setWidth_(int(d.width() * k)); conf.setHeight_(int(d.height() * k)); conf.setShowsCursor_(False); conf.setPixelFormat_(0x42475241)
    done, box = threading.Event(), {}
    def got(image, error): box.update(i=image, e=error); done.set()
    t = time.perf_counter(); SCK.SCScreenshotManager.captureImageWithFilter_configuration_completionHandler_(f, conf, got)
    if not done.wait(10): raise TimeoutError("no picture")
    if box["e"]: raise RuntimeError(box["e"])
    ms = (time.perf_counter() - t) * 1000; a = pixels(box["i"])
    if name: Image.fromarray(a[..., [2, 1, 0]]).save(out / name)
    return ms, a.shape

@part
def pictures():
    c = shareable(); print("displays", [(d.displayID(), d.width(), d.height()) for d in c.displays()], "windows", len(c.windows()))
    print("first", shot("1-sck.png")); print("next", [round(shot("")[0], 1) for _ in range(8)])

@part
def stream():
    class Out(NSObject, protocols=[objc.protocolNamed("SCStreamOutput")]):
        def stream_didOutputSampleBuffer_ofType_(self, s, buffer, kind): times.append((time.perf_counter(), CM.CMSampleBufferGetImageBuffer(buffer) is not None))
    times = []; c = shareable(); d = c.displays()[0]
    f = SCK.SCContentFilter.alloc().initWithDisplay_excludingWindows_(d, [])
    conf = SCK.SCStreamConfiguration.alloc().init(); conf.setWidth_(d.width()); conf.setHeight_(d.height()); conf.setPixelFormat_(0x42475241); conf.setMinimumFrameInterval_(CM.CMTimeMake(1, 60))
    o = Out.alloc().init(); s = SCK.SCStream.alloc().initWithFilter_configuration_delegate_(f, conf, None)
    print("add", s.addStreamOutput_type_sampleHandlerQueue_error_(o, 0, None, None)); started = threading.Event(); t0 = time.perf_counter()
    s.startCaptureWithCompletionHandler_(lambda e: (print("started", e), started.set())); started.wait(10); time.sleep(1); n = len(times)
    t1 = time.perf_counter(); Q.CGEventPost(Q.kCGHIDEventTap, Q.CGEventCreateKeyboardEvent(None, 49, True)); time.sleep(1)
    print("in the first second", n, "first after ms", round((times[0][0] - t0) * 1000) if times else None, "all", len(times)); s.stopCaptureWithCompletionHandler_(lambda e: None)

seen = []
@part
def tap():
    src = Q.CGEventSourceCreate(Q.kCGEventSourceStatePrivate); Q.CGEventSourceSetUserData(src, 0x4B48)
    def heard(proxy, kind, event, ref):
        seen.append((kind, Q.CGEventGetIntegerValueField(event, Q.kCGEventSourceUserData), time.perf_counter())); return event
    mask = sum(1 << k for k in (Q.kCGEventMouseMoved, Q.kCGEventKeyDown, Q.kCGEventLeftMouseDown, Q.kCGEventScrollWheel))
    t = Q.CGEventTapCreate(Q.kCGSessionEventTap, Q.kCGHeadInsertEventTap, Q.kCGEventTapOptionListenOnly, mask, heard, None); print("tap", t is not None)
    def loop():
        Q.CFRunLoopAddSource(Q.CFRunLoopGetCurrent(), Q.CFMachPortCreateRunLoopSource(None, t, 0), Q.kCFRunLoopCommonModes); Q.CGEventTapEnable(t, True); Q.CFRunLoopRun()
    threading.Thread(target=loop, daemon=True).start(); time.sleep(.3)
    for x in range(100, 600, 100):
        t0 = time.perf_counter(); Q.CGEventPost(Q.kCGHIDEventTap, Q.CGEventCreateMouseEvent(src, Q.kCGEventMouseMoved, (x, 300), 0)); time.sleep(.05)
        p = Q.CGEventGetLocation(Q.CGEventCreate(None)); print("at", p.x, p.y, "heard after ms", round((seen[-1][2] - t0) * 1000, 2) if seen else None, "mark", hex(seen[-1][1]) if seen else None)

def type_text(s):
    src = Q.CGEventSourceCreate(Q.kCGEventSourceStatePrivate); u = s.encode("utf-16-le")
    for i in range(0, len(u) // 2, 16):
        piece = u[2 * i:2 * i + 32].decode("utf-16-le", "surrogatepass")
        for down in (True, False):
            e = Q.CGEventCreateKeyboardEvent(src, 0, down); Q.CGEventKeyboardSetUnicodeString(e, len(piece.encode("utf-16-le")) // 2, piece); Q.CGEventPost(Q.kCGHIDEventTap, e)
        time.sleep(.01)

def ax(e, name):
    err, v = AS.AXUIElementCopyAttributeValue(e, name, None); return v if err == 0 else f"error {err}"

@part
def textedit():
    subprocess.run(["defaults", "write", "com.apple.TextEdit", "NSShowAppCentricOpenPanelInsteadOfUntitledFile", "-bool", "false"]); subprocess.run(["defaults", "write", "com.apple.TextEdit", "RichText", "-int", "0"])
    t = time.time(); print(subprocess.run(["open", "-a", "TextEdit"], capture_output=True, text=True)); time.sleep(5)
    NSRunLoop.currentRunLoop().runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(.2)); print("front", NSWorkspace.sharedWorkspace().frontmostApplication().localizedName())
    print("windows", [(w.get("kCGWindowOwnerName"), w.get("kCGWindowName"), w.get("kCGWindowLayer"), dict(w["kCGWindowBounds"])) for w in Q.CGWindowListCopyWindowInfo(Q.kCGWindowListOptionOnScreenOnly | Q.kCGWindowListExcludeDesktopElements, 0)][:14])
    type_text("Hello สวัสดีครับ ที่นี่ 😀 น้ำ"); time.sleep(1); shot("2-textedit.png")
    system = AS.AXUIElementCreateSystemWide(); f = ax(system, "AXFocusedUIElement"); print("focused", f if isinstance(f, str) else (ax(f, "AXRole"), repr(ax(f, "AXValue"))))

@part
def bar():
    code = Path(__file__).with_name("mac_bar.py"); p = subprocess.Popen([sys.executable, str(code)], stdout=subprocess.PIPE, text=True); line = p.stdout.readline().strip(); print("bar says", line); time.sleep(3)
    id_ = int(line.split()[-1]) if line else 0; print(shot("3-with-bar.png")); print(shot("4-without-bar.png", {id_})); subprocess.run(["screencapture", "-x", str(out / "5-screencapture.png")])
    print("front while the bar is there", NSWorkspace.sharedWorkspace().frontmostApplication().localizedName()); p.kill()
