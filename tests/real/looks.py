import ctypes, sys, gc
from ctypes import wintypes as w
sys.path.insert(0, ".")
import asyncio
from khubin import update
from khubin.core.updates import in_thread
k = ctypes.WinDLL("kernel32"); k.GetCurrentProcess.restype = w.HANDLE; k.GetProcessHandleCount.argtypes = (w.HANDLE, ctypes.POINTER(w.DWORD))
def n():
    c = w.DWORD(); k.GetProcessHandleCount(k.GetCurrentProcess(), ctypes.byref(c)); return c.value
async def main():
    print("before", n(), "possible", update.possible())
    for i in range(1, 31):
        try: r = await in_thread(update.look)
        except Exception as e: r = repr(e)
        if i in (1, 2, 3, 5, 10, 20, 30): print(i, n(), r, flush=True)
asyncio.run(main())
