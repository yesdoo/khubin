"""What the accessibility system of macOS calls things, in the words that the AI reads, and which things are of use.

The words are the ones of the Linux version, because the guard and the instructions of the AI rely on them. macOS has a role
("AXCheckBox") and often a finer kind of it ("AXSwitch"). The finer one is looked up first.
"""
from __future__ import annotations

# role: (the word, how useful it is when there is not room for everything)
ROLES = {
    "AXTextField": ("field", 40), "AXTextArea": ("field", 40), "AXDateField": ("field", 36), "AXTimeField": ("field", 36),
    "AXComboBox": ("combo box", 36), "AXPopUpButton": ("combo box", 36), "AXIncrementor": ("number field", 34),
    "AXButton": ("button", 30), "AXMenuButton": ("button", 30), "AXCheckBox": ("checkbox", 30), "AXMenuItem": ("menu item", 30),
    "AXRadioButton": ("radio button", 28), "AXSlider": ("slider", 24), "AXLink": ("link", 18), "AXRow": ("row", 16),
    "AXDockItem": ("icon", 16), "AXColorWell": ("button", 14), "AXMenuBarItem": ("menu", 12), "AXCell": ("cell", 10),
    "AXDisclosureTriangle": ("toggle button", 9)}
KINDS = {
    "AXSecureTextField": ("password field", 40), "AXSearchField": ("field", 40), "AXSwitch": ("switch", 30),
    "AXToggle": ("toggle button", 28), "AXToggleButton": ("toggle button", 28),         # AppKit's word and Chrome's
    "AXTabButton": ("tab", 26), "AXOutlineRow": ("tree item", 16), "AXSortButton": ("column header", 8),
    # Every window has these, and the AI sees them well enough: the last to go into the list.
    "AXCloseButton": ("button", 6), "AXMinimizeButton": ("button", 5), "AXZoomButton": ("button", 5), "AXFullScreenButton": ("button", 5)}
TITLE_BAR = {"AXCloseButton": "Close", "AXMinimizeButton": "Minimize", "AXZoomButton": "Zoom", "AXFullScreenButton": "Full Screen"}
IN_A_LIST = {"AXGroup", "AXCell", "AXStaticText", "AXTextField", "AXImage", "AXUnknown"}        # what icon views and column views consist of

FIELDS = {"field", "password field", "combo box", "number field"}
TICKS = {"checkbox", "switch", "radio button", "toggle button"}
ITEMS = {"row", "tree item", "list item", "cell"}
LABELS = {"AXStaticText", "AXHeading"}
DIALOGS = {"AXSheet", "AXDialog", "AXSystemDialog", "AXApplicationDialog", "AXApplicationAlert", "AXApplicationAlertDialog"}
POPUPS = {"AXMenu", "AXPopover", *DIALOGS}

# The entries of a menu that is not open must never be asked for: that makes the program build the menu, runs its own code and
# can hang it (Chrome). An open one is found at its place on the screen instead.
HAVE_MENUS = {"AXMenuItem", "AXMenuBarItem", "AXMenuButton", "AXPopUpButton"}
# There is nothing to be found inside of these.
LEAVES = {"AXTextField", "AXTextArea", "AXComboBox", "AXPopUpButton", "AXMenuButton", "AXButton", "AXCheckBox", "AXRadioButton", "AXSlider",
          "AXIncrementor", "AXLink", "AXColorWell", "AXDisclosureTriangle", "AXMenuItem", "AXMenuBarItem", "AXDockItem", "AXStaticText",
          "AXImage", "AXScrollBar", "AXSplitter", "AXValueIndicator", "AXProgressIndicator", "AXBusyIndicator", "AXLevelIndicator",
          "AXRelevanceIndicator", "AXGrowArea", "AXMatte", "AXRuler", "AXRulerMarker", "AXHandle", "AXDateField", "AXTimeField"}
# Which question gives what can be seen of a long list; the first that has an answer counts.
INSIDE = {"AXTable": ("AXVisibleRows", "AXRows", "AXChildren"), "AXOutline": ("AXVisibleRows", "AXRows", "AXChildren"),
          "AXList": ("AXVisibleChildren", "AXChildren"), "AXBrowser": ("AXVisibleColumns", "AXChildren")}
# What only holds other things: its name says nothing about a click in it.
CONTAINERS = {"AXWindow", "AXSheet", "AXPopover", "AXGroup", "AXSplitGroup", "AXScrollArea", "AXToolbar", "AXTabGroup", "AXRadioGroup", "AXList",
              "AXTable", "AXOutline", "AXBrowser", "AXColumn", "AXWebArea", "AXLayoutArea", "AXApplication", "AXMenu", "AXMenuBar", "AXUnknown"}
# What a browser is asked for on its page. Chrome takes everything that can have the keyboard for a control.
ON_PAGES = ("AXControlSearchKey", "AXTextFieldSearchKey", "AXButtonSearchKey", "AXCheckBoxSearchKey", "AXLinkSearchKey")
# Other things, for whoever only wants to know what is at a point.
PLAIN = {"AXStaticText": "label", "AXHeading": "heading", "AXImage": "image", "AXWebArea": "page", "AXWindow": "window", "AXSheet": "dialog",
         "AXScrollBar": "scroll bar", "AXSplitter": "splitter", "AXMenu": "menu", "AXMenuBar": "menu bar", "AXToolbar": "tool bar"}


def useful(role: str, kind: str = "", above: str = "") -> tuple[str, int] | None:
    """(word, worth) of something that can be acted on, None for everything else. `above`: the role of what it hangs in."""
    if kind in KINDS and role != "AXTextArea":
        return KINDS[kind]
    if role == "AXRadioButton" and above == "AXTabGroup":
        return KINDS["AXTabButton"]
    if above == "AXList" and role in IN_A_LIST:
        return "list item", 16
    if above in ("AXRow", "AXCell") and role in IN_A_LIST:
        return None                     # the row is listed itself; the Finder calls the names of files text fields
    return ROLES.get(role)
