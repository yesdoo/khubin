"""A window that writes down what reaches it: python -m tests.real.win.window TITLE WxH+X+Y [text]. With "text" it is one large text box."""
from __future__ import annotations

import json
import sys
import threading
import time
import tkinter as tk


def main() -> None:
    from khubin.driver.win.api import user32
    user32.SetProcessDpiAwarenessContext(-4)
    title, place, *kind = sys.argv[1:]
    root = tk.Tk()
    root.title(title)
    root.geometry(place)

    def say(**m) -> None:
        print(json.dumps(m, ensure_ascii=False), flush=True)

    def place_of(w: tk.Widget) -> list[int]:
        return [w.winfo_rootx(), w.winfo_rooty(), w.winfo_width(), w.winfo_height()]

    if kind:
        text = tk.Text(root, font=("Segoe UI", 12))
        text.pack(fill="both", expand=True)
        text.focus_set()
        text.bind("<<Modified>>", lambda e: (text.edit_modified(False), say(text=text.get("1.0", "end-1c"))))
        parts = {"text": text}
    else:
        root.configure(bg="#dde4ee")
        parts = {n: tk.Button(root, text=n, font=("Segoe UI", 14), width=14, command=lambda n=n: say(pressed=n)) for n in ("Save", "Send", "Delete")}
        for i, b in enumerate(parts.values()):
            b.place(x=40, y=40 + 80 * i)
        area = tk.Canvas(root, bg="white", width=260, height=220)
        area.place(x=300, y=40)
        parts["area"] = area
        for event in ("<ButtonPress>", "<ButtonRelease>", "<Double-Button-1>", "<B1-Motion>"):
            area.bind(event, lambda e, what=event: say(event=what, button=e.num, x=e.x_root, y=e.y_root, at=time.time()))
        root.bind("<MouseWheel>", lambda e: say(wheel=e.delta))
        root.bind("<Shift-MouseWheel>", lambda e: say(sideways=e.delta))
        root.bind("<Key>", lambda e: say(key=e.keysym, char=e.char, state=e.state))

    def order(m: dict) -> None:
        if "swap" in m:                                 # something else stands at this place now
            for a, b in zip(("Save", "Send", "Delete"), ("Overwrite everything", "Format disk", "Buy")):
                parts[a].configure(text=b)
        elif "clear" in m:
            parts["text"].delete("1.0", "end")
        elif "menu" in m:
            menu = tk.Menu(root, tearoff=False)
            menu.add_command(label="First", command=lambda: say(pressed="First"))
            menu.post(*m["menu"])

    def hear() -> None:
        for line in sys.stdin:
            root.after(0, order, json.loads(line))

    root.update()
    say(window=int(root.wm_frame(), 16), parts={n: place_of(w) for n, w in parts.items()})
    threading.Thread(target=hear, daemon=True).start()
    root.mainloop()


if __name__ == "__main__":
    main()
