"""A see-through panel with a web page in it, as our bar will be."""
import objc
from AppKit import *
from Foundation import NSMakeRect, NSObject
from WebKit import WKWebView, WKWebViewConfiguration
HTML = """<body style="margin:0;background:transparent"><div style="margin:12px auto;width:300px;height:44px;border-radius:22px;background:#12151C;color:#F4F5F7;font:15px -apple-system;display:flex;align-items:center;justify-content:center;box-shadow:0 6px 24px rgba(0,0,0,.4)">สวัสดี Khuhu</div></body>"""
class Panel(NSPanel):
    def canBecomeKeyWindow(self): return True
app = NSApplication.sharedApplication(); app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
s = NSScreen.mainScreen(); f = s.visibleFrame()
p = Panel.alloc().initWithContentRect_styleMask_backing_defer_(NSMakeRect(f.origin.x + (f.size.width - 584) / 2, f.origin.y + f.size.height - 660, 584, 660), NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel, NSBackingStoreBuffered, False)
p.setOpaque_(False); p.setBackgroundColor_(NSColor.clearColor()); p.setHasShadow_(False); p.setLevel_(NSStatusWindowLevel); p.setCollectionBehavior_(NSWindowCollectionBehaviorCanJoinAllSpaces | NSWindowCollectionBehaviorFullScreenAuxiliary | NSWindowCollectionBehaviorStationary)
v = WKWebView.alloc().initWithFrame_configuration_(NSMakeRect(0, 0, 584, 660), WKWebViewConfiguration.alloc().init()); v.setValue_forKey_(False, "drawsBackground"); v.loadHTMLString_baseURL_(HTML, None)
p.setContentView_(v); p.orderFrontRegardless(); print("window", p.windowNumber(), flush=True); app.run()
