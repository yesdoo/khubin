import ctypes as C, time, sys, objc
from AppKit import NSApplication, NSScreen
from Foundation import NSMakeSize, NSRunLoop, NSDate
import Quartz as Q
app = NSApplication.sharedApplication(); app.setActivationPolicy_(1)
cg = C.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
def turn(s=1.5): NSRunLoop.mainRunLoop().runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(s))
def screens(what):
    turn(); print(what, [(int(s.deviceDescription()["NSScreenNumber"]), s.frame().size.width, s.frame().size.height, s.backingScaleFactor()) for s in NSScreen.screens()], flush=True)
class Mode(C.Structure):
    _pack_ = 4
    _fields_ = [("n", C.c_uint32), ("flags", C.c_uint32), ("w", C.c_uint32), ("h", C.c_uint32), ("depth", C.c_uint32), ("a", C.c_uint8*170), ("freq", C.c_uint16), ("b", C.c_uint8*16), ("density", C.c_float)]
print("size", C.sizeof(Mode))
def cgs(d):
    n = C.c_int(); print("count", cg.CGSGetNumberOfDisplayModes(C.c_uint32(d), C.byref(n)), n.value); out = []
    for i in range(min(n.value, 200)):
        m = Mode(); cg.CGSGetDisplayModeDescriptionOfLength(C.c_uint32(d), i, C.byref(m), 0xD4); out.append((m.n, m.w, m.h, round(m.density, 1), m.freq))
    return out
def choose(d, n):
    cfg = C.c_void_p(); a = cg.CGBeginDisplayConfiguration(C.byref(cfg)); b = cg.CGSConfigureDisplayMode(cfg, C.c_uint32(d), n); c = cg.CGCompleteDisplayConfiguration(cfg, 0); print("choose", n, a, b, c, flush=True)
screens("begin")
main = Q.CGMainDisplayID()
modes = Q.CGDisplayCopyAllDisplayModes(main, {Q.kCGDisplayShowDuplicateLowResolutionModes: True})
print("main public", [(Q.CGDisplayModeGetWidth(m), Q.CGDisplayModeGetHeight(m), Q.CGDisplayModeGetPixelWidth(m)) for m in modes or []])
all_ = cgs(main); print("main cgs", all_)
two = [m for m in all_ if m[3] == 2.0]
if two:
    best = max(two, key=lambda m: m[1]); choose(main, best[0]); screens("main in 2x")
named = lambda name: objc.lookUpClass(name).alloc()
for hidpi, px, sizes in ((1, (2560, 1600), [(1280, 800)]), (1, (2560, 1600), [(2560, 1600)]), (1, (2560, 1600), [(2560, 1600), (1280, 800)]), (2, (2560, 1600), [(1280, 800)]), (1, (5120, 3200), [(1280, 800)])):
    d = named("CGVirtualDisplayDescriptor").init()
    d.setQueue_(objc.objc_object(c_void_p=C.addressof(C.c_char.in_dll(C.CDLL(None), "_dispatch_main_q"))))
    d.setName_("Second"); d.setMaxPixelsWide_(px[0]); d.setMaxPixelsHigh_(px[1]); d.setSizeInMillimeters_(NSMakeSize(290, 180)); d.setProductID_(0x1234); d.setVendorID_(0x3456); d.setSerialNum_(sizes[0][0] + hidpi)
    v, how = named("CGVirtualDisplay").initWithDescriptor_(d), named("CGVirtualDisplaySettings").init()
    how.setHiDPI_(hidpi); how.setModes_([named("CGVirtualDisplayMode").initWithWidth_height_refreshRate_(*s, 60) for s in sizes])
    print("\n", hidpi, px, sizes, "apply", v.applySettings_(how)); turn(2); screens("with it")
    all_ = cgs(v.displayID()); print("cgs", all_)
    for m in [m for m in all_ if m[3] == 2.0][:2]: choose(v.displayID(), m[0]); screens(f"after {m}")
    del v, how, d; turn(2)
screens("end")
