"""COM objects made of Python functions, with real tables of real addresses, so that names_com.py, names_uia.py and the reader run on Linux exactly as
they will on Windows, only against a program that does not exist. Every string and every reference that is handed out is counted."""
from __future__ import annotations

import ctypes as C
from typing import Any


from khubin.driver.win import names_com as com, names_uia as uia
from khubin.driver.win.names_com import FUNC, INT, PTR, RECT, UINT, VARIANT, Bstr, TaskString

strings: dict[int, Any] = {}        # those that nobody has freed yet
failures: list[str] = []            # an exception in a function that C has called goes nowhere, so it is noted here
kept: list = []                     # functions and tables live as long as the test
by_address: dict[int, Any] = {}     # every object that was ever made


def bstr(text: str) -> int:
    data = text.encode("utf-16-le")
    buffer = C.create_string_buffer(4 + len(data) + 2)
    C.memmove(buffer, len(data).to_bytes(4, "little") + data, 4 + len(data))
    at = C.addressof(buffer) + 4
    strings[at] = buffer
    return at


class OS:
    """The functions of Windows that com.py calls."""
    created: dict[str, Any] = {}

    @staticmethod
    def SysStringLen(p: int) -> int:
        return int.from_bytes(C.string_at(p - 4, 4), "little") // 2

    @staticmethod
    def SysFreeString(p: int) -> None:
        del strings[p]                                  # KeyError: freed twice, or not ours

    @staticmethod
    def VariantClear(v: Any) -> int:
        v = v._obj
        if v.vt == com.VT_BSTR and v.value:
            OS.SysFreeString(v.value)
        v.vt = 0
        return 0

    @staticmethod
    def CoInitializeEx(_: Any, model: int) -> int:
        return 0

    @staticmethod
    def CoUninitialize() -> None:
        pass

    @staticmethod
    def CoCreateInstance(clsid: Any, _: Any, where: int, iid: Any, out: Any) -> int:
        made = OS.created.get(str(clsid._obj))
        if made is None:
            return -2147221164                          # REGDB_E_CLASSNOTREG
        out._obj.value = made.lend()
        return 0


com.OS = OS


class Fake:
    """One COM object that implements the methods of one interface class of ours. What a method returns becomes its result; an int
    in `raises` becomes its error."""

    def __init__(self, interface: type[com.IUnknown], **does: Any):
        self.interface, self.does, self.references, self.calls = interface, does, 0, []
        tables = {n: getattr(interface, n).table for n in dir(interface) if hasattr(getattr(interface, n), "table")}
        size = max([3, *(t[0] + 1 for t in tables.values())])
        nothing = FUNC(INT, PTR)(lambda me: -2147467263)                    # E_NOTIMPL
        functions = [nothing] * size
        functions[0] = FUNC(INT, PTR, PTR, PTR)(self._query)
        functions[1], functions[2] = FUNC(UINT, PTR)(self._add), FUNC(UINT, PTR)(self._release)
        for name, (index, takes, gives) in tables.items():
            raw = {Bstr: PTR, TaskString: PTR}.get(gives) or (gives if isinstance(gives, type) else PTR if gives else None)
            functions[index] = FUNC(INT, PTR, *takes, *([PTR] if raw else []))(self._method(name, len(takes), raw, gives))
        self._table = (PTR * size)(*[C.cast(f, PTR) for f in functions])
        self._object = PTR(C.addressof(self._table))
        kept.append((self, functions))
        self.ptr = C.addressof(self._object)
        by_address[self.ptr] = self

    def lend(self) -> int:
        self.references += 1
        return self.ptr

    def _query(self, me: int, iid: int, out: int) -> int:
        wanted = str(com.GUID.from_address(iid))
        fits = any(getattr(c, "IID", "").lower() == wanted for c in self.interface.__mro__)
        PTR.from_address(out).value = self.lend() if fits else None
        return 0 if fits else -2147467262

    def _add(self, me: int) -> int:
        self.references += 1
        return self.references

    def _release(self, me: int) -> int:
        self.references -= 1
        if self.references < 0:
            failures.append(f"{self.interface.__name__} was released once too often")
        return self.references

    def _method(self, name: str, takes: int, raw: Any, gives: Any) -> Any:
        def call(me: int, *args: Any) -> int:
            self.calls.append((name, args[:takes]))
            # On Windows an object whose last reference is gone is gone itself, and its memory belongs to somebody else.
            for what, o in (("asked", self), *(("handed on", by_address.get(a)) for a in args[:takes] if isinstance(a, int))):
                if o is not None and o.references < 1:
                    failures.append(f"{o.interface.__name__} was {what} after it had been given back ({self.interface.__name__}.{name})")
            try:
                result = self.does[name](*args[:takes]) if name in self.does else None
            except Exception as e:
                failures.append(f"{name}: {e!r}")
                return -2147467259
            if isinstance(result, OSError):
                return result.hresult - (1 << 32) if result.hresult >> 31 else result.hresult
            if raw is None:
                return 0
            out = args[-1]
            if gives is Bstr:
                PTR.from_address(out).value = bstr(result or "")
            elif gives is RECT:
                x, y, w, h = result
                RECT.from_address(out).left, RECT.from_address(out).top = round(x), round(y)
                RECT.from_address(out).right, RECT.from_address(out).bottom = round(x + w), round(y + h)
            elif gives is VARIANT:
                v = VARIANT.from_address(out)
                if result is None:
                    v.vt = com.VT_UNKNOWN                   # "not supported"
                elif isinstance(result, bool):
                    v.vt, v.value = com.VT_BOOL, 0xFFFF if result else 0
                elif isinstance(result, int):
                    v.vt, v.value = com.VT_I4, result
                elif isinstance(result, float):
                    v.vt, v.value = com.VT_R8, C.c_int64.from_buffer_copy(C.c_double(result)).value
                else:
                    v.vt, v.value = com.VT_BSTR, bstr(result)
            elif isinstance(gives, type):
                raw.from_address(out).value = int(result or 0)
            else:
                PTR.from_address(out).value = result.lend() if result is not None else None
            return 0
        return call


# ------------------------------------------------------------------ a program


class Control(Fake):
    """An element of a window that does not exist. `extra` are properties by their number in uia.P."""
    trips = 0                       # questions that would have gone to the program
    walked = 0                      # parts that it has gone through for them

    def __init__(self, type_: int, name: str = "", box: tuple = (0, 0, 100, 20), kids: tuple = (), *, enabled: bool = True, offscreen: bool = False,
                 focusable: bool = True, password: bool = False, focus: bool = False, cls: str = "", aria: str = "", framework: str = "Win32",
                 automation_id: str = "", help: str = "", gone: bool = False, slow: float = 0, hwnd: int = 0, **extra: Any):
        self.name, self.box, self.kids, self.up = name, box, list(kids), None
        self.extra = {getattr(uia.P, k): v for k, v in extra.items()}
        self.password, self.slow, self.type, self.offscreen = password, slow, type_, offscreen
        for k in self.kids:
            k.up = self
        error = com.ComError(uia.GONE, "gone")
        super().__init__(
            uia.Element, FindAllBuildCache=lambda scope, condition, request: error if gone else self._found(scope),
            BuildUpdatedCache=lambda request: error if gone else self._again(request), GetCachedPropertyValueEx=self._value,
            get_CachedControlType=lambda: type_, get_CachedName=lambda: name, get_CachedBoundingRectangle=lambda: box, get_CachedIsOffscreen=lambda: offscreen,
            get_CachedIsEnabled=lambda: enabled, get_CachedIsKeyboardFocusable=lambda: focusable, get_CachedIsPassword=lambda: password,
            get_CachedHasKeyboardFocus=lambda: focus, get_CachedClassName=lambda: cls, get_CachedAriaRole=lambda: aria, get_CachedFrameworkId=lambda: framework,
            get_CachedAutomationId=lambda: automation_id, get_CachedHelpText=lambda: help, get_CachedProcessId=lambda: 4242, get_CachedNativeWindowHandle=lambda: hwnd)

    def _found(self, scope: int) -> Fake:
        import time
        Control.trips += 1
        time.sleep(self.slow)
        if scope == uia.CHILDREN:
            Control.walked += len(self.kids)
            return Array(self.kids)
        all_ = list(self.below())
        Control.walked += len(all_)
        return Array([c for c in all_ if c.type in uia.SOUGHT and not c.offscreen])

    def below(self) -> Any:
        for k in self.kids:
            yield k
            yield from k.below()

    def _again(self, request: int) -> "Control":
        Control.trips += 1
        return self

    def _value(self, prop: int, ignore: int) -> Any:
        assert ignore == 1
        if prop == uia.P.VALUE and self.password:
            failures.append(f"the value of the password field {self.name!r} was asked for")
        return self.extra.get(prop)

    def at(self, x: int, y: int) -> "Control | None":
        for k in reversed(self.kids):
            if hit := k.at(x, y):
                return hit
        bx, by, w, h = self.box
        return self if bx <= x < bx + w and by <= y < by + h else None


class Array(Fake):
    def __init__(self, items: list):
        super().__init__(uia.Elements, get_Length=lambda: len(items), GetElement=lambda i: items[i])


class Automation(Fake):
    """UI Automation itself, for one window."""

    def __init__(self, root: Control, focus: Control | None = None):
        self.root, self.focus = root, focus
        plain = Fake(uia.CacheRequest)
        super().__init__(uia.IUIAutomation2, ElementFromHandleBuildCache=lambda h, r: self.root, ElementFromPointBuildCache=lambda p, r: self.root.at(p.x, p.y),
                         GetFocusedElementBuildCache=lambda r: self.focus, get_ControlViewWalker=lambda: Fake(uia.TreeWalker, GetParentElementBuildCache=self._parent, GetNextSiblingElementBuildCache=lambda e, r: self._sibling(e, 1),
                                                                                       GetFirstChildElementBuildCache=lambda e, r: self._child(e, 0), GetLastChildElementBuildCache=lambda e, r: self._child(e, -1),
                                                                                       GetPreviousSiblingElementBuildCache=lambda e, r: self._sibling(e, -1)),
                         CreateCacheRequest=lambda: plain, CreateTrueCondition=lambda: Fake(uia.Condition), CreateAndCondition=lambda a, b: Fake(uia.Condition),
                         CreatePropertyCondition=self._property, CreateOrConditionFromNativeArray=self._any_of)
        self.conditions: list = []
        OS.created[uia.CUIAutomation8] = self

    def _property(self, prop: int, value: Any) -> Fake:
        v = VARIANT.from_address(value)
        self.conditions.append((prop, v.vt, v.value))
        return Fake(uia.Condition)

    def _any_of(self, them: int, count: int) -> Fake:
        assert all(by_address[PTR.from_address(them + 8 * i).value].references for i in range(count))
        return Fake(uia.Condition)

    def _parent(self, element: int, request: int) -> Control | None:
        me = next(o for o, _ in kept if o.ptr == element)
        return me.up

    def _child(self, element: int, which: int) -> Control | None:
        kids = next(o for o, _ in kept if o.ptr == element).kids
        return kids[which] if kids else None

    def _sibling(self, element: int, step: int) -> Control | None:
        me = next(o for o, _ in kept if o.ptr == element)
        Control.trips += 1
        row = me.up.kids if me.up else [me]
        at = row.index(me) + step
        return row[at] if 0 <= at < len(row) else None
