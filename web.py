"""Six windows with the same page, each made a little differently: which of them can be seen in a picture of the screen?"""
import subprocess, sys, threading, time, traceback
import objc
from AppKit import *
from Foundation import NSMakeRect, NSObject, NSURL, NSData, NSURLResponse, NSTimer
from WebKit import WKWebView, WKWebViewConfiguration, WKSnapshotConfiguration, WKWebsiteDataStore
import Quartz as Q
out = sys.argv[1]
PAGE = '<!doctype html><body style="margin:0;background:%s;font:22px -apple-system;color:#111"><div style="margin:20px;padding:14px;border-radius:20px;background:#ff7a1a">%s</div><script>document.title="ready "+document.visibilityState</script></body>'
class Panel(NSPanel):
    def canBecomeKeyWindow(self): return True
class Scheme(NSObject, protocols=[objc.protocolNamed("WKURLSchemeHandler")]):
    def webView_startURLSchemeTask_(self, view, task):
        d = NSData.dataWithBytes_length_(self.page, len(self.page)); u = task.request().URL()
        task.didReceiveResponse_(NSURLResponse.alloc().initWithURL_MIMEType_expectedContentLength_textEncodingName_(u, "text/html", len(self.page), "utf-8")); task.didReceiveData_(d); task.didFinish()
    def webView_stopURLSchemeTask_(self, view, task): pass
app = NSApplication.sharedApplication(); app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
keep = []
def make(i, name, see_through=False, panel=False, scheme=False, prefs=(), level=None):
    x, y = 20 + (i % 3) * 335, 420 - (i // 3) * 230
    if panel:
        w = Panel.alloc().initWithContentRect_styleMask_backing_defer_(NSMakeRect(x, y, 320, 190), NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel, NSBackingStoreBuffered, False); w.setOpaque_(False); w.setBackgroundColor_(NSColor.clearColor()); w.setHasShadow_(False)
    else:
        w = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(NSMakeRect(x, y, 320, 190), NSWindowStyleMaskTitled | NSWindowStyleMaskClosable, NSBackingStoreBuffered, False); w.setTitle_(name)
    w.setReleasedWhenClosed_(False); w.setLevel_(level if level is not None else NSStatusWindowLevel)
    if name == "no web":
        v = NSTextField.labelWithString_("plain text field"); v.setFrame_(NSMakeRect(0, 0, 320, 190))
    else:
        c = WKWebViewConfiguration.alloc().init()
        if see_through: c.setValue_forKey_(False, "drawsBackground")
        if scheme:
            c.setWebsiteDataStore_(WKWebsiteDataStore.nonPersistentDataStore()); h = Scheme.alloc().init(); h.page = (PAGE % ("transparent", name)).encode(); c.setURLSchemeHandler_forURLScheme_(h, "khuhu"); keep.append(h)
        for key, value in prefs:
            try: c.preferences().setValue_forKey_(value, key)
            except Exception as e: print("no such preference", key, e)
        v = WKWebView.alloc().initWithFrame_configuration_(NSMakeRect(0, 0, 320, 190), c)
        v.loadRequest_(__import__("Foundation").NSURLRequest.requestWithURL_(NSURL.URLWithString_("khuhu://ui/x.html"))) if scheme else v.loadHTMLString_baseURL_(PAGE % ("transparent" if see_through else "#fff", name), None)
    w.setContentView_(v); w.orderFrontRegardless(); keep.append((w, v, name)); return w
make(0, "ordinary"); make(1, "see-through", see_through=True); make(2, "panel", see_through=True, panel=True); make(3, "own scheme", see_through=True, panel=True, scheme=True); make(4, "no web"); make(5, "level 0", level=0)
def shots(tag):
    subprocess.run(["screencapture", "-x", f"{out}/{tag}.png"])
    for w, v, name in keep[-0:] if False else [k for k in keep if isinstance(k, tuple)]:
        if name == "no web": continue
        print(tag, name, "title", v.title(), "loading", v.isLoading(), "window", w.windowNumber(), "visible", w.isVisible(), "occlusion", w.occlusionState(), flush=True)
def snap():
    for w, v, name in [k for k in keep if isinstance(k, tuple)]:
        if name == "no web": continue
        def got(image, error, name=name):
            print("snapshot", name, image, error, flush=True)
            if image is not None: NSBitmapImageRep.imageRepWithData_(image.TIFFRepresentation()).representationUsingType_properties_(NSBitmapImageFileTypePNG, {}).writeToFile_atomically_(f"{out}/snap-{name.replace(' ', '-')}.png", True)
        v.takeSnapshotWithConfiguration_completionHandler_(None, got)
class Clock(NSObject):
    n = 0
    def tick_(self, t):
        self.n += 1
        try:
            if self.n == 4: shots("after-4s")
            if self.n == 5: snap()
            if self.n == 8: keep[0][0].makeKeyAndOrderFront_(None); app.activateIgnoringOtherApps_(True)
            if self.n == 10: shots("active"); print(subprocess.run("ps -A -o pid,%cpu,rss,comm | grep -i webkit", shell=True, capture_output=True, text=True).stdout)
            if self.n == 11: app.terminate_(None)
        except Exception: traceback.print_exc()
c = Clock.alloc().init(); NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(1.0, c, "tick:", None, True)
app.run()
