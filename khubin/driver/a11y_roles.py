"""The words of the accessibility system: what kinds of things there are, their states, and which of them are of use."""
from __future__ import annotations


class R:
    """Kinds of things, numbered as in atspi-constants.h."""
    ALERT, CHECK_BOX, CHECK_ITEM, COLUMN_HEADER, COMBO_BOX, DIALOG = 2, 7, 8, 10, 11, 16
    FILLER, FRAME, ICON, IMAGE, INTERNAL_FRAME, LABEL, LIST, LIST_ITEM = 20, 23, 26, 27, 28, 29, 31, 32
    MENU, MENU_BAR, MENU_ITEM, TAB, TAB_LIST, PANEL, PASSWORD, POPUP_MENU, BUTTON = 33, 34, 35, 37, 38, 39, 40, 41, 43
    RADIO, RADIO_ITEM, ROOT_PANE, SCROLL_BAR, SCROLL_PANE, SEPARATOR, SLIDER, SPIN = 44, 45, 46, 48, 49, 50, 51, 52
    SPLIT_PANE, STATUS_BAR, TABLE, CELL, TABLE_COLUMN_HEADER = 53, 54, 55, 56, 57
    TERMINAL, TEXT, TOGGLE, TOOL_BAR, TOOL_TIP, TREE, TREE_TABLE, UNKNOWN, VIEWPORT, WINDOW = 60, 61, 62, 63, 64, 65, 66, 67, 68, 69
    HEADER, FOOTER, PARAGRAPH, APPLICATION, ENTRY, DOCUMENT_FRAME, HEADING, SECTION, FORM, LINK = 71, 72, 73, 75, 79, 82, 83, 85, 87, 88
    ROW, TREE_ITEM, SHEET, PRESENTATION, DOCUMENT, WEB, LIST_BOX, GROUPING = 90, 91, 92, 93, 94, 95, 98, 99
    LANDMARK, STATIC, MENU_BUTTON, SWITCH = 110, 116, 129, 130


class S:
    """States, as bits."""
    ACTIVE, CHECKED, EDITABLE, EXPANDED, FOCUSABLE, FOCUSED = 1 << 1, 1 << 4, 1 << 7, 1 << 10, 1 << 11, 1 << 12
    MODAL, PRESSED, SELECTABLE, SELECTED = 1 << 16, 1 << 20, 1 << 22, 1 << 23
    SENSITIVE, SHOWING, CHECKABLE, READ_ONLY = 1 << 24, 1 << 25, 1 << 41, 1 << 43


# What can be acted on: the word the AI reads, and how useful it is when there is not room for everything.
USEFUL: dict[int, tuple[str, int]] = {
    R.ENTRY: ("field", 40), R.TEXT: ("field", 40), R.PASSWORD: ("password field", 40), R.COMBO_BOX: ("combo box", 36),
    R.SPIN: ("number field", 34), R.TERMINAL: ("terminal", 34), R.DOCUMENT: ("document", 34), R.MENU: ("menu", 32),
    R.BUTTON: ("button", 30), R.MENU_BUTTON: ("button", 30), R.CHECK_BOX: ("checkbox", 30), R.SWITCH: ("switch", 30),
    R.MENU_ITEM: ("menu item", 30), R.CHECK_ITEM: ("menu item", 30), R.RADIO_ITEM: ("menu item", 30),
    R.RADIO: ("radio button", 28), R.TOGGLE: ("toggle button", 28), R.TAB: ("tab", 26), R.SLIDER: ("slider", 24),
    R.LINK: ("link", 18), R.LIST_ITEM: ("list item", 16), R.TREE_ITEM: ("tree item", 16), R.ROW: ("row", 16),
    R.ICON: ("icon", 16), R.CELL: ("cell", 10), R.COLUMN_HEADER: ("column header", 8), R.TABLE_COLUMN_HEADER: ("column header", 8)}
# These exist as plain text and decoration too; only one that can be picked, or typed into, is of use.
ONLY_IF_ACTIVE = {R.LIST_ITEM, R.TREE_ITEM, R.ROW, R.ICON, R.CELL, R.MENU}
ONLY_IF_EDITABLE = {R.TEXT, R.DOCUMENT}

FIELDS = {R.ENTRY, R.TEXT, R.PASSWORD, R.COMBO_BOX, R.SPIN}
ITEMS = {R.ROW, R.LIST_ITEM, R.TREE_ITEM, R.CELL}
HEADERS = {R.COLUMN_HEADER, R.TABLE_COLUMN_HEADER}
MENU_ITEMS = {R.MENU_ITEM, R.CHECK_ITEM, R.RADIO_ITEM}
TICKS = {R.CHECK_BOX, R.RADIO, R.TOGGLE, R.SWITCH}
DIALOGS = {R.DIALOG, R.ALERT}
POPUPS = {*DIALOGS, R.MENU, R.POPUP_MENU}
# Controls that the older toolkits describe completely; what is inside them adds nothing.
PRESSABLE = {R.BUTTON, R.MENU_BUTTON, R.TOGGLE, R.SWITCH, R.CHECK_BOX, R.RADIO, R.LINK, *MENU_ITEMS}
CHILDLESS = {R.LABEL, R.IMAGE, R.ICON, R.SEPARATOR, R.SCROLL_BAR, R.STATIC, R.ENTRY, R.TEXT, R.PASSWORD, R.TERMINAL, R.SLIDER,
             R.SPIN, R.TOOL_TIP}
# These never have more than a few dozen children. Anything else is asked for their number before they are listed.
SMALL = {R.FRAME, R.WINDOW, R.DIALOG, R.ALERT, R.PANEL, R.FILLER, R.ROOT_PANE, R.SCROLL_PANE, R.VIEWPORT, R.SPLIT_PANE,
         R.TOOL_BAR, R.MENU_BAR, R.TAB, R.TAB_LIST, R.STATUS_BAR, R.LIST_ITEM, R.INTERNAL_FRAME}
# What only holds other things. Its name, often the title of the whole page, says nothing about a click in it, and what
# LibreOffice calls the name of a paragraph is its text.
CONTAINERS = {R.PARAGRAPH, R.FRAME, R.WINDOW, R.DIALOG, R.ALERT, R.PANEL, R.FILLER, R.ROOT_PANE, R.SCROLL_PANE, R.VIEWPORT, R.SPLIT_PANE,
              R.TOOL_BAR, R.MENU_BAR, R.TAB_LIST, R.STATUS_BAR, R.INTERNAL_FRAME, R.LIST, R.LIST_BOX, R.TABLE, R.TREE,
              R.TREE_TABLE, R.UNKNOWN, R.APPLICATION, R.HEADER, R.FOOTER, R.SECTION, R.FORM, R.GROUPING, R.LANDMARK,
              R.DOCUMENT_FRAME, R.DOCUMENT, R.WEB, R.SHEET, R.PRESENTATION}


def useful(role: int, st: int) -> bool:
    if role in ONLY_IF_EDITABLE:
        return bool(st & S.EDITABLE)
    if role in ONLY_IF_ACTIVE:
        return bool(st & (S.SELECTABLE | S.FOCUSABLE | S.CHECKABLE))
    return role in USEFUL
