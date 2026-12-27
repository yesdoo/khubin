"""A window with every kind of widget, GTK 3 or 4: a11y_window.py 3|4 [rows]

Each widget has a colour of its own, so that a test can find its true place in a picture of the screen.
"""
import sys

import gi

V = sys.argv[1]
ROWS = int(sys.argv[2]) if len(sys.argv) > 2 else 300
gi.require_version("Gtk", V + ".0")
gi.require_version("Gdk", V + ".0")
from gi.repository import Gdk, Gio, Gtk  # noqa: E402

from tests.driver.linux.a11y_colours import COLOURS  # noqa: E402

TITLE = f"GTK {V} widgets"


def css() -> bytes:
    plain = "background-image: none; box-shadow: none; text-shadow: none; border-color: transparent; color: black; outline: none;"
    return "\n".join(f"#{k}, #{k}:disabled, #{k}:checked, #{k}:focus {{ background-color: {v}; {plain} }}" for k, v in COLOURS.items()).encode()


def fill(window: Gtk.Window, menu_bar) -> None:
    four = V == "4"
    grid = Gtk.Grid(column_spacing=12, row_spacing=10, margin_top=16, margin_bottom=16, margin_start=16, margin_end=16)

    def add(row, column, widget, name="", width=1):
        if name:
            widget.set_name(name)
        grid.attach(widget, column, row, width, 1)
        return widget

    def caption(row, text, target):
        label = add(row, 0, Gtk.Label(label=text, xalign=0, use_underline=True))
        label.set_mnemonic_widget(target)

    first = add(0, 1, Gtk.Entry(text="Somchai", width_chars=22), "name")
    caption(0, "_Name:", first)
    secret = Gtk.PasswordEntry(show_peek_icon=True) if four else Gtk.Entry(visibility=False, input_purpose=Gtk.InputPurpose.PASSWORD)
    secret.set_text("hunter2")
    caption(1, "_Secret word:", add(1, 1, secret, "secret"))
    hidden = add(2, 1, Gtk.Entry(visibility=False), "hidden")
    hidden.set_text("topsecret")
    add(2, 0, Gtk.Label(label="Password again:", xalign=0))         # only stands next to the field
    add(1, 2, Gtk.Entry(placeholder_text="A note"), "note")
    add(3, 0, Gtk.CheckButton(label="Remember me", active=True), "remember")
    if four:
        red = add(3, 1, Gtk.CheckButton(label="Red", active=True), "red")
        add(3, 2, Gtk.CheckButton(label="Blue", group=red), "blue")
    else:
        red = add(3, 1, Gtk.RadioButton(label="Red"), "red")
        add(3, 2, Gtk.RadioButton(label="Blue", group=red), "blue")
    add(4, 0, Gtk.ToggleButton(label="Bold", active=True), "bold")
    add(4, 1, Gtk.Button(label="ส่งเลย"), "send")
    add(4, 2, Gtk.Button(label="Disabled", sensitive=False), "off")
    add(5, 0, Gtk.Switch(active=True, halign=Gtk.Align.START, valign=Gtk.Align.CENTER, tooltip_text="Dark"), "switch")
    volume = add(5, 1, Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1), "volume")
    volume.set_value(30)
    add(5, 2, Gtk.SpinButton.new_with_range(0, 100, 1), "count").set_value(7)
    cities = ("Bangkok", "Chiang Mai", "Phuket")
    if four:
        add(6, 0, Gtk.DropDown.new_from_strings(cities))
    else:
        city = add(6, 0, Gtk.ComboBoxText())
        for text in cities:
            city.append_text(text)
        city.set_active(0)
    add(6, 1, Gtk.SearchEntry(placeholder_text="Search here"), "search")
    add(6, 2, Gtk.LinkButton(uri="https://example.com", label="A link"), "link")
    icon = {"icon_name": "document-save-symbolic"} if four else {"image": Gtk.Image(icon_name="document-save-symbolic")}
    add(7, 0, Gtk.Button(tooltip_text="Save it", halign=Gtk.Align.START, **icon), "save")
    menu = Gio.Menu()
    for text in ("First action", "ลบไฟล์"):
        menu.append(text, "win.act")
    more = Gio.Menu()
    more.append("Deep item", "win.act")
    menu.append_submenu("More", more)
    button = add(7, 1, Gtk.MenuButton(label="Actions", menu_model=menu), "actions")
    if four:                                # the button one sees is inside of it
        button.set_name("")
        button.get_first_child().set_name("actions")
    book = Gtk.Notebook()
    for text in ("General", "Advanced"):
        book.append_page(Gtk.Label(label="page of " + text), Gtk.Label(label=text))
    add(8, 0, book, width=2)
    rows = Gtk.ListBox()
    for i, text in enumerate(("Row one", "Row two", "Row three"), 1):
        row = Gtk.ListBoxRow(name=f"row{i}")
        label = Gtk.Label(label=text, xalign=0, margin_top=6, margin_bottom=6)
        row.set_child(label) if four else row.add(label)
        rows.append(row) if four else rows.add(row)
    add(9, 0, rows)
    area = Gtk.TextView()
    area.get_buffer().set_text("line one\nline two สวัสดี")
    frame = Gtk.ScrolledWindow(min_content_height=80, min_content_width=260)
    frame.set_child(area) if four else frame.add(area)
    add(9, 1, frame)
    table = Gtk.ScrolledWindow(min_content_height=150, min_content_width=300)
    listing = columns() if four else tree()
    table.set_child(listing) if four else table.add(listing)
    add(8, 2, table)
    grid.child_set_property(table, "height", 2) if not four else (grid.remove(table), grid.attach(table, 2, 8, 1, 2))
    if four:
        window.set_child(grid)
    else:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.pack_start(menu_bar(), False, False, 0)
        box.pack_start(grid, True, True, 0)
        window.add(box)
    act = Gio.SimpleAction.new("act", None)
    act.connect("activate", lambda *_: None)
    group = Gio.SimpleActionGroup()
    group.add_action(act)
    window.insert_action_group("win", group)
    window.present() if four else window.show_all()
    first.grab_focus()


def columns():
    """A table of GTK 4: only the lines one sees exist."""
    model = Gtk.StringList.new([f"line {i}" for i in range(ROWS)])
    view = Gtk.ColumnView(model=Gtk.SingleSelection.new(model))
    for title in ("File", "Copy"):
        f = Gtk.SignalListItemFactory()
        f.connect("setup", lambda _, i: i.set_child(Gtk.Label(xalign=0)))
        f.connect("bind", lambda _, i: i.get_child().set_text(i.get_item().get_string()))
        view.append_column(Gtk.ColumnViewColumn(title=title, factory=f, expand=True))
    return view


def tree():
    """A table of GTK 3: all lines exist, seen or not."""
    store = Gtk.ListStore(str, str)
    for i in range(ROWS):
        store.append([f"line {i}", f"{i} kB"])
    view = Gtk.TreeView(model=store)
    for i, title in enumerate(("File", "Copy")):
        view.append_column(Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=i))
    return view


def menu_bar():
    bar = Gtk.MenuBar()
    for title, entries in (("_File", ("_New", "_Open…", "_Quit")), ("_Edit", ("_Copy", "_Paste"))):
        head, menu = Gtk.MenuItem.new_with_mnemonic(title), Gtk.Menu()
        for e in entries:
            menu.append(Gtk.MenuItem.new_with_mnemonic(e))
        head.set_submenu(menu)
        bar.append(head)
    return bar


def main() -> None:
    provider = Gtk.CssProvider()
    app = Gtk.Application(application_id=f"test.khubin.gtk{V}", flags=Gio.ApplicationFlags.NON_UNIQUE)

    def begin(app) -> None:
        if V == "4":
            provider.load_from_data(css().decode(), -1)
            Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider, 800)
        else:
            provider.load_from_data(css())
            Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), provider, 800)
        window = Gtk.ApplicationWindow(application=app, title=TITLE, default_width=940, default_height=720)
        app.window = window
        fill(window, menu_bar)

    app.connect("activate", begin)
    app.run([])


if __name__ == "__main__":
    main()
