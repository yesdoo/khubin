"""The text that tells one run of the bench, from which a failure must be understood without running it again."""
from bench import story, tasks

TASK = tasks.load()["mail-send-th"]


def test_every_kind_of_event_becomes_a_line():
    events = [{"t": 0, "e": "person", "what": "types", "text": "ส่งเมล"}, {"t": 0.1, "e": "state", "state": "thinking", "text": "กำลังดู"},
              {"t": 0.1, "e": "state", "state": "thinking", "text": "กำลังดู"}, {"t": 0.2, "e": "state", "state": "acting", "text": "คลิก"},
              {"t": 1.5, "e": "action", "verb": "click", "x": 5, "y": 6, "label": "ส่ง", "ok": False, "err": "stale", "ms": 12},
              {"t": 1.6, "e": "action", "verb": "key", "label": "save", "ok": True, "ms": 3, "line": 'key ctrl+s "save"'},
              {"t": 2, "e": "turn", "n": 1, "look_ms": 100, "first_text_ms": 900, "reply_ms": 1300, "actions": 2, "pictures": 1, "tokens": 4000},
              {"t": 3, "e": "confirm", "kind": "send", "title": "ส่งไหม", "detail": "ถึง: ก\nหัวเรื่อง: ข"}, {"t": 4, "e": "ask", "text": "แน่ใจไหม"},
              {"t": 5, "e": "guide", "x": 1, "y": 2, "r": 30, "label": "ตรงนี้"}, {"t": 6, "e": "say", "text": "ok"},
              {"t": 7, "e": "something_new", "x": 1}, {"t": 8, "e": "task", "result": "done", "text": "เสร็จ", "seconds": 8, "turns": 1, "actions": 2}]
    lines = story.timeline(events)
    assert len(lines) == len(events) - 2                    # the same state twice, and the one that the action tells as well
    text = "\n".join(lines)
    for part in ('click 5 6 "ส่ง"   NOT DONE: stale', 'key ctrl+s "save"   ok', "first word 900", "ถึง: ก | หัวเรื่อง: ข", "แน่ใจไหม", "SHOWS where to click: 1 2", "something_new x=1", "END: done"):
        assert part in text, part


def test_letters_and_scrolling_are_told_once():
    def e(t, event, **data):
        return {"t": t, "page": "form", "event": event, "data": data}
    log = [e(1, "typed", field="name", length=1), e(1.1, "typed", field="name", length=3), e(1.2, "typed", field="name", length=2), e(1.3, "spots", a=1),
           e(2, "typed", field="phone", length=1), e(3, "scrolled", pane="page", y=10), e(3.1, "scrolled", pane="page", y=500), e(4, "press", what="ส่ง")]
    rows = story.websites(log, 1)
    assert len(rows) == 4 and "length=3" in rows[0] and "y=500" in rows[2] and "4.00" not in rows[3] and "3.00  form: press" in rows[3]


def test_a_long_log_keeps_its_beginning_and_its_end():
    log = [{"t": n, "page": "game", "event": "press", "data": {"n": n}} for n in range(500)]
    rows = story.websites(log, 0)
    assert len(rows) == story.MOST + 1 and "n=0" in rows[0] and "n=499" in rows[-1] and "410 more" in "".join(rows)


def test_files_before_and_after(tmp_path):
    docs = tmp_path / "Documents"
    docs.mkdir()
    (docs / "a.txt").write_text("1")
    (docs / "b.txt").write_text("1")
    before = story.listing(tmp_path)
    (docs / "a.txt").unlink()
    (docs / "b.txt").write_text("222")
    (docs / "ใหม่").mkdir()
    (docs / "ใหม่/c.txt").write_text("")
    assert story.changes(before, story.listing(tmp_path)) == ["new      Documents/ใหม่/", "new      Documents/ใหม่/c.txt (0 bytes)", "gone     Documents/a.txt",
                                                             "changed  Documents/b.txt (1 > 3 bytes)"]
    assert story.changes(before, before) == [] and story.listing(tmp_path / "nowhere") == {}


def test_the_whole_story_of_a_failure():
    row = {"repeat": 2, "verdict": "fail", "why": ["0 mails were sent, not 1"], "seconds": 3.2}
    history = [{"asked": "x", "steps": [{"line": "click 1 2", "ok": True, "why": ""}, {"line": "clik 3", "ok": False, "why": "unknown"}]}]
    text = story.tell(TASK, row, [], start=0, site=[], open_windows=[{"app": "Chrome", "title": "Mail", "active": True}], files=["new      x"], history=history,
                      places=["picture of the end: p.jpg"])
    order = [text.index(part) for part in ("mail-send-th #2: FAIL", TASK.says, "0 mails were sent", "THE LINES THE AI WROTE", "NOT DONE  clik 3   (unknown)",
                                           "front     Chrome: Mail", "new      x", "yield from one_mail(w, WICHAI", "p.jpg")]
    assert order == sorted(order)
