"""UI Automation: the part of its interfaces that Khubin uses, and one connection to it that all threads of the worker share.

Everything is asked for in bulk: a question names the properties it wants, and the answer brings them along for all elements at
once. Asking an element for one more property costs a trip to its program each time, some hundred microseconds.

Two rules that are easily broken:
- Text patterns are only for terminals. A browser or an Electron program that is asked for one, or whether it has one, takes us
  for a screen reader: VS Code then changes its editor.
- A value is never asked for before it is known that the field is no password.
"""
from __future__ import annotations

from typing import Any, Iterable, Iterator, NamedTuple

from com import INT, POINT, PTR, RECT, UINT, VARIANT, Bstr, ComError, IUnknown, create, method, variant

Box = tuple[int, int, int, int]                     # x, y, width, height in pixels of the screen

TIMEOUT = 0x80131505                                # UIA_E_TIMEOUT
GONE = 0x80040201                                   # UIA_E_ELEMENTNOTAVAILABLE


class T:
    """Kinds of controls (UIA_...ControlTypeId)."""
    BUTTON, CALENDAR, CHECK_BOX, COMBO_BOX, EDIT, LINK, IMAGE, LIST_ITEM, LIST, MENU, MENU_BAR, MENU_ITEM = range(50000, 50012)
    PROGRESS, RADIO, SCROLL_BAR, SLIDER, SPINNER, STATUS_BAR, TAB, TAB_ITEM, TEXT, TOOL_BAR, TOOL_TIP, TREE = range(50012, 50024)
    TREE_ITEM, CUSTOM, GROUP, THUMB, DATA_GRID, DATA_ITEM, DOCUMENT, SPLIT_BUTTON, WINDOW, PANE, HEADER = range(50024, 50035)
    HEADER_ITEM, TABLE, TITLE_BAR, SEPARATOR, SEMANTIC_ZOOM, APP_BAR = range(50035, 50041)


class P:
    """Properties (UIA_...PropertyId)."""
    BOUNDS, PROCESS, TYPE, TYPE_NAME, NAME = 30001, 30002, 30003, 30004, 30005
    HAS_FOCUS, FOCUSABLE, ENABLED, AUTOMATION_ID, CLASS, HELP = 30008, 30009, 30010, 30011, 30012, 30013
    LABELED_BY, PASSWORD, HWND, OFFSCREEN, FRAMEWORK, HAS_INVOKE, HAS_SELECTION = 30018, 30019, 30020, 30022, 30024, 30031, 30036
    VALUE, READ_ONLY, RANGE_VALUE, ROWS, COLUMNS = 30045, 30046, 30047, 30062, 30063
    EXPANDED, SELECTED, TOGGLED, ARIA_ROLE = 30070, 30079, 30086, 30101


TEXT_PATTERN = 10014
ELEMENT, CHILDREN, DESCENDANTS = 1, 2, 4            # TreeScope
LINE = 3                                            # TextUnit


# ------------------------------------------------------------------ interfaces


class Condition(IUnknown):
    IID = "352ffba8-0973-437c-a61f-f64cafd81df9"
    __slots__ = ()


class CacheRequest(IUnknown):
    IID = "b32a92b5-bc25-4078-9c08-d7ee95c48e03"
    __slots__ = ()
    AddProperty = method(3, INT)
    put_TreeScope = method(7, INT)
    put_TreeFilter = method(9, PTR)
    put_AutomationElementMode = method(11, INT)


class Elements(IUnknown):
    IID = "14314595-b4bc-4055-95f2-58f2e42c9855"
    __slots__ = ()
    get_Length = method(3, gives=INT)
    GetElement = method(4, INT, gives=lambda: Element)

    def __iter__(self) -> Iterator["Element"]:
        for i in range(self.get_Length()):
            if (e := self.GetElement(i)) is not None:
                yield e


class Element(IUnknown):
    IID = "d22108aa-8ac5-49a5-837b-37bbb3d7591e"
    __slots__ = ()
    FindAllBuildCache = method(8, INT, PTR, PTR, gives=lambda: Elements)
    BuildUpdatedCache = method(9, PTR, gives=lambda: Element)
    GetCachedPropertyValueEx = method(13, INT, INT, gives=VARIANT)
    GetCurrentPattern = method(16, INT, gives=lambda: IUnknown)
    get_CachedProcessId = method(52, gives=INT)
    get_CachedControlType = method(53, gives=INT)
    get_CachedName = method(55, gives=Bstr)
    get_CachedHasKeyboardFocus = method(58, gives=INT)
    get_CachedIsKeyboardFocusable = method(59, gives=INT)
    get_CachedIsEnabled = method(60, gives=INT)
    get_CachedAutomationId = method(61, gives=Bstr)
    get_CachedClassName = method(62, gives=Bstr)
    get_CachedHelpText = method(63, gives=Bstr)
    get_CachedIsPassword = method(67, gives=INT)
    get_CachedNativeWindowHandle = method(68, gives=PTR)
    get_CachedIsOffscreen = method(70, gives=INT)
    get_CachedFrameworkId = method(72, gives=Bstr)
    get_CachedBoundingRectangle = method(75, gives=RECT)
    get_CachedAriaRole = method(77, gives=Bstr)

    def value(self, prop: int) -> Any:
        """A property of a control pattern from the last bulk answer; None when the element has nothing like that."""
        return self.GetCachedPropertyValueEx(prop, 1)


class TreeWalker(IUnknown):
    IID = "4042c624-389c-4afc-a630-9df854a541fc"
    __slots__ = ()
    GetParentElementBuildCache = method(9, PTR, PTR, gives=lambda: Element)
    GetFirstChildElementBuildCache = method(10, PTR, PTR, gives=lambda: Element)
    GetNextSiblingElementBuildCache = method(12, PTR, PTR, gives=lambda: Element)


class TextRange(IUnknown):
    IID = "a543cc6a-f4ae-494b-8239-c814481187a8"
    __slots__ = ()
    ExpandToEnclosingUnit = method(6, INT)
    GetText = method(12, INT, gives=Bstr)


class TextRanges(IUnknown):
    IID = "ce4ae76a-e717-4c98-81ea-47371d028eb6"
    __slots__ = ()
    get_Length = method(3, gives=INT)
    GetElement = method(4, INT, gives=lambda: TextRange)


class TextPattern(IUnknown):
    IID = "32eba289-3583-42c9-9c59-3b6d9a1e9b6a"
    __slots__ = ()
    GetSelection = method(5, gives=lambda: TextRanges)
    GetVisibleRanges = method(6, gives=lambda: TextRanges)


class IUIAutomation(IUnknown):
    IID = "30cbe57d-d9d0-452a-ab13-7ac5ac4825ee"
    __slots__ = ()
    ElementFromHandleBuildCache = method(10, PTR, PTR, gives=lambda: Element)
    ElementFromPointBuildCache = method(11, POINT, PTR, gives=lambda: Element)
    GetFocusedElementBuildCache = method(12, PTR, gives=lambda: Element)
    get_ControlViewWalker = method(14, gives=lambda: TreeWalker)
    get_RawViewCondition = method(17, gives=lambda: Condition)
    CreateCacheRequest = method(20, gives=lambda: CacheRequest)
    CreateTrueCondition = method(21, gives=lambda: Condition)
    CreatePropertyCondition = method(23, INT, VARIANT, gives=lambda: Condition)
    CreateAndCondition = method(25, PTR, PTR, gives=lambda: Condition)
    CreateOrConditionFromNativeArray = method(30, PTR, INT, gives=lambda: Condition)


class IUIAutomation2(IUIAutomation):
    """Windows 8 and later."""
    IID = "34723aff-0c9d-49d0-9896-7ab52df8cd8a"
    __slots__ = ()
    put_AutoSetFocus = method(59, INT)
    put_ConnectionTimeout = method(61, UINT)
    put_TransactionTimeout = method(63, UINT)


class IUIAutomation6(IUIAutomation2):
    """Windows 10 1809 and later."""
    IID = "aae072da-29e3-413d-87a7-192dbf81ed10"
    __slots__ = ()
    put_ConnectionRecoveryBehavior = method(74, INT)


CUIAutomation8 = "e22ad333-b25f-460c-83d0-0581107395c9"


# ------------------------------------------------------------------ the connection


SHAPE = (P.TYPE, P.NAME, P.BOUNDS, P.OFFSCREEN, P.ENABLED, P.FOCUSABLE, P.HWND, P.ROWS, P.COLUMNS, P.HAS_SELECTION)      # what the walk through a window asks for
# What is looked for when a page is searched as a whole: all that can be used, and dialogs, which hide what lies behind them.
SOUGHT = (T.BUTTON, T.SPLIT_BUTTON, T.CHECK_BOX, T.COMBO_BOX, T.EDIT, T.LINK, T.LIST_ITEM, T.MENU_ITEM, T.RADIO, T.SLIDER, T.SPINNER, T.TAB_ITEM,
          T.TREE_ITEM, T.DATA_ITEM, T.HEADER_ITEM, T.WINDOW)
DETAIL = (P.TYPE, P.NAME, P.BOUNDS, P.OFFSCREEN, P.ENABLED, P.PROCESS, P.HAS_FOCUS, P.FOCUSABLE, P.PASSWORD, P.CLASS, P.AUTOMATION_ID,
          P.HELP, P.FRAMEWORK, P.ARIA_ROLE, P.HWND, P.HAS_INVOKE, P.EXPANDED, P.SELECTED, P.TOGGLED, P.READ_ONLY)      # and about those that are chosen


class Client:
    """UI Automation with its settings, ready for questions. Its thread must belong to the multithreaded apartment (com.begin)."""

    def __init__(self, connect_ms: int = 400, answer_ms: int = 700):
        """`connect_ms`, `answer_ms`: so long a program may take; Windows would give it 2 s and 20 s."""
        self.uia = create(CUIAutomation8, IUIAutomation2)
        self.uia.put_AutoSetFocus(0)                    # nothing that we ask may move the focus
        self.uia.put_ConnectionTimeout(connect_ms)
        self.uia.put_TransactionTimeout(answer_ms)
        try:
            self.uia.query(IUIAutomation6).put_ConnectionRecoveryBehavior(1)        # one that hangs is not waited for again and again
        except ComError:
            pass                                        # an older Windows 10
        # Whatever may stand below an element. The view that is searched is the one of the request: the control view, without what only
        # serves the layout. Should Windows search the raw view all the same, there are a few boxes more and nothing is lost.
        self.anything = self.uia.CreateTrueCondition()
        kinds = [self.uia.CreatePropertyCondition(P.TYPE, variant(t)) for t in SOUGHT]
        some = self.uia.CreateOrConditionFromNativeArray((PTR * len(kinds))(*[k.ptr for k in kinds]), len(kinds))
        self.usable = self.uia.CreateAndCondition(some, self.uia.CreatePropertyCondition(P.OFFSCREEN, variant(False)))
        self.walker = self.uia.get_ControlViewWalker()
        self.shape, self.detail, self.value = self.request(SHAPE), self.request(DETAIL), self.request((P.VALUE, P.RANGE_VALUE))

    def request(self, properties: Iterable[int], scope: int = ELEMENT) -> CacheRequest:
        r = self.uia.CreateCacheRequest()
        for p in properties:
            r.AddProperty(p)
        r.put_TreeScope(scope)
        return r

    def window(self, hwnd: int) -> Element:
        return self.uia.ElementFromHandleBuildCache(hwnd, self.shape)

    def children(self, e: Element, request: CacheRequest | None = None) -> list[Element]:
        found = e.FindAllBuildCache(CHILDREN, self.anything, request or self.shape)
        return list(found) if found else []

    def search(self, e: Element) -> list[Element]:
        """Everything usable in sight below an element, however deep, in the order of the page. One question, but its program goes through all that
        there is before it does anything else: only for what is known to be small."""
        found = e.FindAllBuildCache(DESCENDANTS, self.usable, self.shape)
        return list(found) if found else []

    def parent(self, e: Element, request: CacheRequest | None = None) -> Element | None:
        return self.walker.GetParentElementBuildCache(e, request or self.shape)

    def at(self, x: int, y: int, request: CacheRequest | None = None) -> Element | None:
        """What the topmost window there says is at this point. It may be one of ours."""
        return self.uia.ElementFromPointBuildCache(POINT(x, y), request or self.detail)

    def focused(self) -> Element | None:
        return self.uia.GetFocusedElementBuildCache(self.detail)

    def again(self, e: Element, request: CacheRequest | None = None) -> Element:
        """The same element with fresh answers. Raises ComError when it is gone."""
        return e.BuildUpdatedCache(request or self.detail)


class Detail(NamedTuple):
    """Everything about one element that has been chosen."""
    type: int
    name: str
    box: Box
    offscreen: bool
    enabled: bool
    pid: int
    has_focus: bool
    focusable: bool
    password: bool
    cls: str
    automation_id: str
    help: str
    framework: str
    aria: str
    hwnd: int
    invokable: bool
    expanded: int | None        # 0 closed, 1 open, 2 partly, 3 nothing to open
    selected: bool | None
    toggled: int | None         # 0 off, 1 on, 2 partly
    read_only: bool | None


def detail(e: Element) -> Detail:
    return Detail(e.get_CachedControlType(), e.get_CachedName(), e.get_CachedBoundingRectangle(), bool(e.get_CachedIsOffscreen()),
                  bool(e.get_CachedIsEnabled()), e.get_CachedProcessId(), bool(e.get_CachedHasKeyboardFocus()),
                  bool(e.get_CachedIsKeyboardFocusable()), bool(e.get_CachedIsPassword()), e.get_CachedClassName(), e.get_CachedAutomationId(),
                  e.get_CachedHelpText(), e.get_CachedFrameworkId(), e.get_CachedAriaRole(), e.get_CachedNativeWindowHandle() or 0,
                  bool(e.value(P.HAS_INVOKE)), e.value(P.EXPANDED), e.value(P.SELECTED), e.value(P.TOGGLED), e.value(P.READ_ONLY))


def visible_text(e: Element, most: int = 20000) -> str:
    """What a terminal shows. Only for terminals: see the top of this file."""
    pattern = e.GetCurrentPattern(TEXT_PATTERN)
    ranges = pattern.query(TextPattern).GetVisibleRanges() if pattern else None
    return "\n".join(ranges.GetElement(i).GetText(most) for i in range(ranges.get_Length())) if ranges else ""


def line_at_caret(e: Element, most: int = 400) -> str:
    """The line of a terminal in which its cursor stands. Without a selection, a terminal gives the place of the cursor for one."""
    pattern = e.GetCurrentPattern(TEXT_PATTERN)
    ranges = pattern.query(TextPattern).GetSelection() if pattern else None
    if not ranges or not ranges.get_Length():
        return ""
    line = ranges.GetElement(0)
    line.ExpandToEnclosingUnit(LINE)
    return line.GetText(most)
