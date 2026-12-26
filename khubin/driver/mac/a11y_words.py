"""What the accessibility system of macOS calls things, and which of our kinds of things (a11y_roles.py) that is.

macOS has a role ("AXCheckBox") and often a finer kind of it, the subrole ("AXSwitch"). The finer one is looked up first.
"""
from __future__ import annotations

from ..a11y_roles import R

ROLES = {
    "AXTextField": R.ENTRY, "AXTextArea": R.TEXT, "AXDateField": R.ENTRY, "AXTimeField": R.ENTRY, "AXDateTimeArea": R.ENTRY,
    "AXComboBox": R.COMBO_BOX, "AXPopUpButton": R.COMBO_BOX, "AXIncrementor": R.SPIN,
    "AXButton": R.BUTTON, "AXMenuButton": R.MENU_BUTTON, "AXCheckBox": R.CHECK_BOX, "AXMenuItem": R.MENU_ITEM,
    "AXRadioButton": R.RADIO, "AXSlider": R.SLIDER, "AXLink": R.LINK, "AXRow": R.ROW, "AXDockItem": R.ICON, "AXColorWell": R.BUTTON,
    "AXMenuBarItem": R.MENU, "AXCell": R.CELL, "AXDisclosureTriangle": R.TOGGLE}
KINDS = {
    "AXSecureTextField": R.PASSWORD, "AXSearchField": R.ENTRY, "AXSwitch": R.SWITCH,
    "AXToggle": R.TOGGLE, "AXToggleButton": R.TOGGLE,           # AppKit's word and Chrome's
    "AXTabButton": R.TAB, "AXOutlineRow": R.TREE_ITEM, "AXSortButton": R.COLUMN_HEADER}
# Every window has these, and the AI sees them well enough: the first to be left out.
TITLE_BAR = {"AXCloseButton": "Close", "AXMinimizeButton": "Minimize", "AXZoomButton": "Zoom", "AXFullScreenButton": "Full Screen"}
IN_A_LIST = {"AXGroup", "AXCell", "AXStaticText", "AXTextField", "AXImage", "AXUnknown"}        # what icon views and column views consist of

LABELS = {"AXStaticText", "AXHeading"}
DIALOGS = {"AXSheet", "AXDialog", "AXSystemDialog", "AXApplicationDialog", "AXApplicationAlert", "AXApplicationAlertDialog"}
POPUPS = {"AXMenu", "AXPopover", *DIALOGS}

# The entries of a menu that is not open are not asked for: that makes the program build the menu, runs its own code and can hang it
# (Chrome). An open one is found at its place on the screen instead.
HAVE_MENUS = {"AXMenuItem", "AXMenuBarItem", "AXMenuButton", "AXPopUpButton"}
# There is nothing to be found inside of these.
LEAVES = {"AXTextField", "AXTextArea", "AXComboBox", "AXPopUpButton", "AXMenuButton", "AXButton", "AXCheckBox", "AXRadioButton", "AXSlider",
          "AXIncrementor", "AXLink", "AXColorWell", "AXDisclosureTriangle", "AXMenuItem", "AXMenuBarItem", "AXDockItem", "AXStaticText",
          "AXImage", "AXScrollBar", "AXSplitter", "AXValueIndicator", "AXProgressIndicator", "AXBusyIndicator", "AXLevelIndicator",
          "AXRelevanceIndicator", "AXGrowArea", "AXMatte", "AXRuler", "AXRulerMarker", "AXHandle", "AXDateField", "AXTimeField", "AXDateTimeArea"}
# Which question gives what can be seen of a long list; the first that has an answer counts.
INSIDE = {"AXTable": ("AXVisibleRows", "AXRows", "AXChildren"), "AXOutline": ("AXVisibleRows", "AXRows", "AXChildren"),
          "AXList": ("AXVisibleChildren", "AXChildren"), "AXBrowser": ("AXVisibleColumns", "AXChildren")}
# What only holds other things: its name says nothing about a click in it.
CONTAINERS = {"AXWindow", "AXSheet", "AXPopover", "AXGroup", "AXSplitGroup", "AXScrollArea", "AXToolbar", "AXTabGroup", "AXRadioGroup", "AXList",
              "AXTable", "AXOutline", "AXBrowser", "AXColumn", "AXWebArea", "AXLayoutArea", "AXApplication", "AXMenu", "AXMenuBar", "AXUnknown"}
# What a browser is asked for on its page. Chrome takes everything that can have the keyboard for a control.
ON_PAGES = ("AXControlSearchKey", "AXTextFieldSearchKey", "AXButtonSearchKey", "AXCheckBoxSearchKey", "AXLinkSearchKey")
IN_SAFARI = (*ON_PAGES, "AXKeyboardFocusableSearchKey")         # else it leaves out tabs
# Other things, for whoever only wants to know what is at a point.
PLAIN = {"AXStaticText": "label", "AXHeading": "heading", "AXImage": "image", "AXWebArea": "page", "AXWindow": "window", "AXSheet": "dialog",
         "AXScrollBar": "scroll bar", "AXSplitter": "splitter", "AXMenu": "menu", "AXMenuBar": "menu bar", "AXToolbar": "tool bar"}


def role_of(role: str, kind: str = "", above: str = "") -> int | None:
    """Our kind for something that can be acted on, None for everything else. `above`: the role of what it hangs in."""
    if kind in KINDS and role != "AXTextArea" and (role, kind) != ("AXButton", "AXSearchField"):         # the Finder's magnifier opens the field first
        return KINDS[kind]
    if role == "AXRadioButton" and above == "AXTabGroup":
        return R.TAB
    if above == "AXList" and role in IN_A_LIST:
        return R.LIST_ITEM
    if above in ("AXRow", "AXCell") and role in IN_A_LIST:
        return None                     # the row is listed itself; the Finder calls the names of files text fields
    return ROLES.get(role)
