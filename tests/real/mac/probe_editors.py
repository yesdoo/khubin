"""Editors that people meet: does the check of what was typed raise a false alarm? Prints what the driver says and how long it took."""
import json, os, subprocess, sys, time, traceback
from .core import Core
from .probe_arrival import state, under, pid_of
SITES = {"codemirror6": "https://codemirror.net/try/", "codemirror5": "https://codemirror.net/5/", "monaco": "https://microsoft.github.io/monaco-editor/", "quill": "https://quilljs.com/playground/snow",
         "prosemirror": "https://prosemirror.net/", "lexical": "https://playground.lexical.dev/", "tiptap": "https://tiptap.dev/", "excalidraw": "https://excalidraw.com/", "ace": "https://ace.c9.io/build/kitchen-sink.html",
         "draftjs": "https://draftjs.org/", "trix": "https://trix-editor.org/", "ckeditor": "https://ckeditor.com/ckeditor-5/demo/feature-rich/", "wikipedia": "https://www.wikipedia.org/", "duckduckgo": "https://duckduckgo.com/"}
os.makedirs("seen", exist_ok=True)
def say(**k): print(json.dumps(k, ensure_ascii=False, default=str), flush=True)
def find_field(pid):
    from khubin.driver.mac import a11y_api as ax
    todo = [ax.get(ax.app(pid), "AXFocusedWindow")]; best = None; n = 0
    while todo and n < 4000:
        el = todo.pop(0); n += 1
        if el is None: continue
        s = ax.several(el, ("AXRole", "AXPosition", "AXSize", "AXValue"))
        if s.get("AXRole") in ("AXTextArea", "AXTextField", "AXComboBox") and "AXSize" in s:
            (x, y), (w, h) = s["AXPosition"], s["AXSize"]
            if y > 140 and y + 10 < 740 and x > 0 and w > 100 and h > 12 and x + w / 2 < 1000 and (best is None or w * h > best[2] * best[3]): best = (x, y, w, h)
        todo += ax.some(el, "AXChildren", 0, 200) or []
    return best
def main():
    d = Core(); d.cast("awake", on=True); d.act("move", x=5, y=5, frame=None, check=False) if 0 else None
    for browser, id_ in (("Google Chrome", "com.google.Chrome"),):
        for name, url in SITES.items():
            try:
                subprocess.run(["open", "-a", browser, *(["-n", "--args", "--no-first-run", "--no-default-browser-check", f"--user-data-dir=/tmp/ed-{name}", url] if "Chrome" in browser else [url])])
                time.sleep(9); d.new_gen(); d.look(save=f"seen/{browser[:3]}-{name}.jpg"); pid = pid_of(id_)
                try: at = find_field(pid)
                except Exception as e: at = None; say(site=name, tree=repr(e))
                x, y = (at[0] + min(at[2] / 2, 150), at[1] + min(at[3] / 2, 12)) if at else (450, 400)
                out = []
                for text in ("hello there", " 0812 ก็ได้"):
                    refused = d.refusal(lambda: d.act("click", **d.at(x, y))); d.call("settle", gen=d.gen, after="click")
                    before, below = state(pid), under(pid)
                    t = time.monotonic(); r = ""
                    try: d.act("type", text=text)
                    except Exception as e: r = repr(e)
                    took = round(1000 * (time.monotonic() - t)); time.sleep(1); after = state(pid)
                    f = lambda s: [s.get(k) for k in ("role", "sel", "n", "size", "no")] + [str(s.get("v"))[-40:]]
                    out.append({"click": refused, "said": r, "ms": took, "before": f(before), "below": [below.get("AXRole"), below.get("AXSize")], "after": f(after)})
                    d.look()
                d.look(save=f"seen/{browser[:3]}-{name}-typed.jpg")
                say(browser=browser[:3], site=name, field=at, at=(x, y), typed=out)
                if "Chrome" in browser: subprocess.run(["pkill", "-x", browser]); time.sleep(1.5)
            except Exception: traceback.print_exc()
        subprocess.run(["pkill", "-x", browser]); time.sleep(2)
    os._exit(0)
if __name__ == "__main__": main()
