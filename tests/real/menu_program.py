"""A program with a list and a menu of the system for each of its rows: python menu_program.py LOG WISHES. One line of JSON into LOG for each thing
that happens; WISHES is a file into which others write what is to change, one line of Python each. Without anything of ours, so it can be started by any Python."""
import json
import os
import sys
import time

LOG = open(sys.argv[1], "a", buffering=1)
X, Y, WIDE, ROW, LEFT = 90, 330, 560, 34, 30
rows = [f"Invoice {n}  {who}" for n, who in ((1041, "Suan Mali"), (1042, "Baan Rim Nam"), (1043, "Khao Hom"), (1044, "Doi Chang"), (1045, "Talay Sai"))]
ALL = 6                                         # in this line stands a button with a menu for all of them
ENTRIES = ["Open", "Rename", "Delete for good"]
state = {"at": None, "wishes": 0, "entries": ENTRIES, "also": [], "on_close": ""}


def say(**what):
    LOG.write(json.dumps({"t": time.time(), **what}) + "\n")


def chosen(entry, row):
    say(chosen=entry, row=row)
    if entry == "Delete for good" and row in rows:
        rows.remove(row)
        state["at"] = None
        draw()


def asked_for(button, i):
    """For which row the menu is to open."""
    return "all" if button == 1 and i == ALL else rows[i] if button == 3 and i is not None and i < len(rows) else None


def closed():
    say(menu="closed")
    if state["on_close"]:                       # another row has come in the very moment in which they said yes
        exec(state["on_close"], globals())
        state["on_close"] = ""
        draw()


def wishes():
    """What others want of us: rows.insert(0, "...") and the like."""
    try:
        lines = open(sys.argv[2]).read().splitlines()
    except OSError:
        return
    for line in lines[state["wishes"]:]:
        state["wishes"] += 1
        exec(line, globals())
        draw()
        say(did=line)


def row_at(y):
    i = int(y // ROW)
    return i if 0 <= i < len(rows) or i == ALL else None


if sys.platform.startswith("linux"):
    import gi
    gi.require_version("Gdk", "3.0")
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gdk, GLib, Gtk
    window = Gtk.Window(title="Invoices")
    area, lines = Gtk.EventBox(), Gtk.Fixed()
    area.set_size_request(WIDE, 7 * ROW)
    area.set_above_child(True)
    area.add(lines)
    window.add(area)

    shown = []
    for i in range(7):
        line, label = Gtk.EventBox(visible_window=True), Gtk.Label(xalign=0, margin_start=LEFT)
        line.set_size_request(WIDE, ROW)
        line.add(label)
        lines.put(line, 0, i * ROW)
        shown.append((line, label))

    def draw():
        for i, (line, label) in enumerate(shown):
            text, on = GLib.markup_escape_text(rows[i]) if i < len(rows) else "Actions" if i == ALL else "", i == state["at"] or i in state["also"]
            label.set_markup(f"<span foreground='{'white' if on else '#1a1a1a'}'>{text}</span>")
            line.override_background_color(Gtk.StateFlags.NORMAL, Gdk.RGBA(0.2, 0.45, 0.85, 1) if on else Gdk.RGBA(1, 1, 1, 1))

    def on_press(_a, e):
        i = row_at(e.y_root - area.get_window().get_origin()[2])
        state["at"] = state["at"] if i == ALL else i
        draw()
        row = asked_for(e.button, i)
        say(pressed=e.button, row=row)
        if not row:
            return
        menu = state["menu"] = Gtk.Menu()
        for entry in state["entries"]:
            item = Gtk.MenuItem(label=entry)
            item.connect("activate", lambda _i, entry=entry, row=row: chosen(entry, row))
            menu.append(item)
        menu.connect("deactivate", lambda _m: closed())
        menu.connect("map-event", lambda *_: GLib.timeout_add(100, opened, menu) and False)
        menu.show_all()
        menu.popup_at_pointer(e)

    def opened(menu):
        where, k = {}, window.get_scale_factor()
        for item in menu.get_children():
            _, x, y = item.get_window().get_origin()
            a = item.get_allocation()
            where[item.get_label()] = [(x + a.x + a.width // 2) * k, (y + a.y + a.height // 2) * k]
        say(menu="open", where=where)
        return False
    draw()
    area.connect("button-press-event", on_press)
    window.connect("destroy", Gtk.main_quit)
    window.move(X, Y)
    window.show_all()

    def placed():
        _, x, y = area.get_window().get_origin()
        k = window.get_scale_factor()
        say(place=[x * k, y * k], row=ROW * k)
        return False
    GLib.timeout_add(1500, placed)
    GLib.timeout_add(50, lambda: wishes() or True)
    Gtk.main()
else:
    import tkinter as tk
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    root = tk.Tk()
    root.title("Invoices")
    root.geometry(f"{WIDE}x{7 * ROW}+{X}+{Y}")
    canvas = tk.Canvas(root, bg="white", highlightthickness=0)
    canvas.pack(fill="both", expand=True)

    def draw():
        canvas.delete("all")
        canvas.create_text(LEFT, ALL * ROW + ROW // 2, text="Actions", anchor="w", fill="#1a1a1a", font=("Helvetica", 12 if os.name == "nt" else 15))
        for i, r in enumerate(rows):
            on = i == state["at"] or i in state["also"]
            if on:
                canvas.create_rectangle(0, i * ROW, WIDE, (i + 1) * ROW, fill="#3373d9", width=0)
            canvas.create_text(LEFT, i * ROW + ROW // 2, text=r, anchor="w", fill="white" if on else "#1a1a1a", font=("Helvetica", 12 if os.name == "nt" else 15))

    def on_press(e):
        i = row_at(e.y)
        state["at"] = state["at"] if i == ALL else i
        draw()
        root.update_idletasks()
        number = 3 if e.num != 1 else 1
        row = asked_for(number, i)
        say(pressed=number, row=row)
        if not row:
            return
        menu = state["menu"] = tk.Menu(root, tearoff=0)
        for entry in state["entries"]:
            menu.add_command(label=entry, command=lambda entry=entry, row=row: chosen(entry, row))
        say(menu="opens", at=[e.x_root, e.y_root])
        try:
            menu.tk_popup(e.x_root, e.y_root)           # on Windows and on a Mac it returns when the menu has closed
        finally:
            menu.grab_release()
            closed()

    def look_in():
        wishes()
        root.after(50, look_in)
    draw()
    for button in ("<Button-1>", "<Button-2>", "<Button-3>"):
        canvas.bind(button, on_press)
    root.after(1500, lambda: (root.lift(), root.focus_force(), say(place=[canvas.winfo_rootx(), canvas.winfo_rooty()], row=ROW)))
    root.after(50, look_in)
    root.mainloop()
