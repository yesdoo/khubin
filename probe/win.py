"""First look at a real Windows: pictures, mouse, keyboard, hooks, accessibility."""
import ctypes as C, ctypes.wintypes as W, os, platform, subprocess, sys, time, threading
import numpy as np
from PIL import Image
u, g, k = C.WinDLL("user32", use_last_error=True), C.WinDLL("gdi32"), C.WinDLL("kernel32", use_last_error=True)
out = sys.argv[1]; os.makedirs(out, exist_ok=True)
print(platform.platform(), platform.machine(), "dpi", u.SetProcessDpiAwarenessContext(C.c_void_p(-4)))
u.OpenInputDesktop.restype = W.HANDLE; desk = u.OpenInputDesktop(0, False, 0x0001); name = C.create_unicode_buffer(100); u.GetUserObjectInformationW.argtypes = [W.HANDLE, C.c_int, C.c_void_p, W.DWORD, C.c_void_p]; u.GetUserObjectInformationW(desk, 2, name, 200, None); print("input desktop", bool(desk), name.value)
print("screen", u.GetSystemMetrics(0), u.GetSystemMetrics(1), "monitors", u.GetSystemMetrics(80), "remote", u.GetSystemMetrics(0x1000), "dpi", u.GetDpiForSystem())
ULONG_PTR = C.c_size_t
class MI(C.Structure): _fields_=[("dx",W.LONG),("dy",W.LONG),("mouseData",W.DWORD),("dwFlags",W.DWORD),("time",W.DWORD),("dwExtraInfo",ULONG_PTR)]
class KI(C.Structure): _fields_=[("wVk",W.WORD),("wScan",W.WORD),("dwFlags",W.DWORD),("time",W.DWORD),("dwExtraInfo",ULONG_PTR)]
class U(C.Union): _fields_=[("mi",MI),("ki",KI)]
class INPUT(C.Structure): _fields_=[("type",W.DWORD),("u",U)]
u.SendInput.argtypes=[W.UINT,C.POINTER(INPUT),C.c_int]
MARK=0x7A4D3E
seen=[]
HOOK=C.WINFUNCTYPE(C.c_ssize_t,C.c_int,W.WPARAM,W.LPARAM)
class KB(C.Structure): _fields_=[("vk",W.DWORD),("scan",W.DWORD),("flags",W.DWORD),("time",W.DWORD),("extra",ULONG_PTR)]
u.CallNextHookEx.argtypes=[W.HHOOK,C.c_int,W.WPARAM,W.LPARAM]; u.CallNextHookEx.restype=C.c_ssize_t
u.SetWindowsHookExW.argtypes=[C.c_int,HOOK,W.HINSTANCE,W.DWORD]; u.SetWindowsHookExW.restype=W.HHOOK
@HOOK
def kb(n,w,l):
    if n>=0:
        e=C.cast(l,C.POINTER(KB)).contents; seen.append((hex(w),hex(e.vk),hex(e.flags),hex(e.extra)))
    return u.CallNextHookEx(None,n,w,l)
def loop():
    h=u.SetWindowsHookExW(13,kb,None,0); print("hook",bool(h),C.get_last_error())
    m=W.MSG()
    while u.GetMessageW(C.byref(m),None,0,0)>0: pass
threading.Thread(target=loop,daemon=True).start(); time.sleep(.3)
p=subprocess.Popen(["notepad.exe"]); time.sleep(3)
WE=C.WINFUNCTYPE(W.BOOL,W.HWND,W.LPARAM); wins=[]
@WE
def each(h,l):
    if u.IsWindowVisible(h):
        t=C.create_unicode_buffer(200); u.GetWindowTextW(h,t,200); c=C.create_unicode_buffer(100); u.GetClassNameW(h,c,100); wins.append((h,t.value,c.value))
    return True
u.EnumWindows(each,0); print(wins)
np_=next(h for h,t,c in wins if c=="Notepad"); print("front",u.SetForegroundWindow(np_), u.GetForegroundWindow()==np_)
def uni(s):
    data=s.encode("utf-16-le"); units=[int.from_bytes(data[i:i+2],"little") for i in range(0,len(data),2)]
    a=(INPUT*(2*len(units)))()
    for i,c in enumerate(units):
        for j,f in enumerate((4,6)): a[2*i+j]=INPUT(1,U(ki=KI(0,c,f,0,MARK)))
    return u.SendInput(len(a),a,C.sizeof(INPUT))
print("sent",uni("Hello สวัสดีครับ ที่นี่ 😀"),C.get_last_error()); time.sleep(1)
print("hook saw",len(seen),seen[:3])
t0=time.perf_counter()
w,h=u.GetSystemMetrics(0),u.GetSystemMetrics(1); dc=u.GetDC(None); u.GetDC.restype=W.HDC
class BIH(C.Structure): _fields_=[("s",W.DWORD),("w",W.LONG),("h",W.LONG),("p",W.WORD),("b",W.WORD),("c",W.DWORD),("si",W.DWORD),("x",W.LONG),("y",W.LONG),("cu",W.DWORD),("ci",W.DWORD)]
for f in ("CreateCompatibleDC","CreateDIBSection","SelectObject"): getattr(g,f).restype=C.c_void_p
g.CreateDIBSection.argtypes=[C.c_void_p,C.c_void_p,W.UINT,C.POINTER(C.c_void_p),C.c_void_p,W.DWORD]; g.SelectObject.argtypes=[C.c_void_p,C.c_void_p]; g.BitBlt.argtypes=[C.c_void_p]+[C.c_int]*4+[C.c_void_p,C.c_int,C.c_int,W.DWORD]; g.CreateCompatibleDC.argtypes=[C.c_void_p]
m=g.CreateCompatibleDC(dc); bits=C.c_void_p(); b=g.CreateDIBSection(dc,C.byref(BIH(40,w,-h,1,32)),0,C.byref(bits),None,0); g.SelectObject(m,b)
print("blt",g.BitBlt(m,0,0,w,h,dc,0,0,0x00CC0020)); a=np.ctypeslib.as_array(C.cast(bits,C.POINTER(C.c_uint32)),shape=(h,w)); print("ms",round((time.perf_counter()-t0)*1000,1))
Image.frombuffer("RGB",(w,h),a.tobytes(),"raw","BGRX",0,1).save(os.path.join(out, "1-notepad.png"))
try:
    import comtypes.client
    from comtypes import GUID
    mod=comtypes.client.GetModule("UIAutomationCore.dll"); ui=comtypes.client.CreateObject("{e22ad333-b25f-460c-83d0-0581107395c9}",interface=mod.IUIAutomation)
    f=ui.GetFocusedElement(); print("focused",f.CurrentControlType,repr(f.CurrentName),f.CurrentClassName)
    r=W.RECT(); u.GetWindowRect(np_,C.byref(r)); e=ui.ElementFromPoint(mod.tagPOINT((r.left+r.right)//2,(r.top+r.bottom)//2)); print("at",e.CurrentControlType,e.CurrentName,e.CurrentClassName)
except Exception as e: print("uia",type(e),e)
print("affinity",u.SetWindowDisplayAffinity(np_,0x11),C.get_last_error())
def picture(name):
    g.BitBlt(m,0,0,w,h,dc,0,0,0x40CC0020); Image.frombuffer("RGB",(w,h),a.tobytes(),"raw","BGRX",0,1).save(os.path.join(out,name))
times=[]
for _ in range(20):
    t0=time.perf_counter(); g.BitBlt(m,0,0,w,h,dc,0,0,0x00CC0020); times.append(round((time.perf_counter()-t0)*1000,1))
print("blt again", times)
for x in (200, 500, 800):
    t0=time.perf_counter(); i=INPUT(0,U(mi=MI(int(x*65536/w)+1,int(300*65536/h)+1,0,0x8001,0,MARK))); print("move",u.SendInput(1,C.byref(i),C.sizeof(INPUT))); time.sleep(.05); pt=W.POINT(); u.GetCursorPos(C.byref(pt)); print("at",pt.x,pt.y)
class R(C.Structure): _fields_=[("a",W.LONG),("b",W.LONG)]
print("hotkeys", {n: bool(u.RegisterHotKey(None, 100+i, mod, vk)) for i,(n,mod,vk) in enumerate({"win+j":(8,0x4A),"ctrl+alt+k":(3,0x4B),"ctrl+alt+space":(3,0x20),"alt+space":(1,0x20),"win+alt+space":(9,0x20),"ctrl+shift+space":(6,0x20),"win+k":(8,0x4B),"win+shift+k":(12,0x4B)}.items())})
r=W.RECT(); u.GetWindowRect(np_,C.byref(r)); picture("2-before-affinity.png")
import tkinter
root=tkinter.Tk(); root.overrideredirect(True); root.geometry("300x60+100+100"); root.attributes("-topmost",True); root.configure(bg="orange"); root.update(); hw=u.GetAncestor(root.winfo_id(),2); time.sleep(.5); picture("3-own-window.png")
print("affinity", u.SetWindowDisplayAffinity(hw,0x11), C.get_last_error()); root.update(); time.sleep(.5); picture("4-own-window-hidden.png")
subprocess.Popen(["explorer.exe"]); time.sleep(4); wins.clear(); u.EnumWindows(each,0); print(wins[:30]); picture("5-explorer.png")
p.kill()
