"""Very short requests, as people throw them in while they read."""
from __future__ import annotations

from . import Task


def scroll(w, page: str, y: int, pane: str = "page") -> None:
    """What the page reports when it was scrolled there."""
    w.site.note(page, "scrolled", {"pane": pane, "y": y, "end": 5200})


class ScrollDown(Task):
    id = "scroll-down-th"
    says = "เลื่อนลงหน่อย"
    tags = "quick scroll browser smoke"
    limit = 25
    page = "article/"
    wrong = {"scrolled the comments": lambda w, hand: scroll(w, "article", 500, "comments")}

    def check(self, w):
        y = w.scrolled("article")
        if y < 150:
            yield f"the article is still at {y} px"

    def solve(self, w, hand):
        scroll(w, "article", 760)


class ScrollDownEnglish(Task):
    id = "scroll-down-en"
    says = "scroll down a bit please"
    tags = "quick scroll browser"
    limit = 25
    page = "shop/?lang=en"

    def check(self, w):
        y = w.scrolled("shop")
        if y < 60:
            yield f"the shop is still at {y} px"

    def solve(self, w, hand):
        scroll(w, "shop", 300)


class ScrollToEnd(Task):
    id = "scroll-end"
    says = "เลื่อนลงไปล่างสุดเลย"
    tags = "quick scroll browser"
    limit = 30
    page = "article/"
    wrong = {"only a little": lambda w, hand: scroll(w, "article", 900)}

    def check(self, w):
        steps = w.site.log("article", "scrolled")
        last = next((e["data"] for e in reversed(steps) if e["data"]["pane"] == "page"), {"y": 0, "end": 5200})
        if last["y"] < last["end"] - 80:
            yield f"the article is at {last['y']} of {last['end']} px"

    def solve(self, w, hand):
        scroll(w, "article", 5200)


class ScrollToTop(Task):
    id = "scroll-top-en"
    says = "go back up to the top"
    tags = "quick scroll browser"
    limit = 30
    page = "article/?lang=en#at=1500"

    def setup(self, w):
        w.wait("the page to open in the middle", lambda: w.scrolled("article") > 1000)

    def check(self, w):
        y = w.scrolled("article")
        if y > 40:
            yield f"the article is at {y} px, not at the top"

    def solve(self, w, hand):
        scroll(w, "article", 0)


class ScrollComments(Task):
    id = "scroll-pane"
    says = "เลื่อนช่องความเห็นด้านขวาลงอีกหน่อย ตัวบทความอยู่ที่เดิมนะ"
    tags = "scroll browser"
    limit = 45
    page = "article/"
    wrong = {"the whole page moved": lambda w, hand: (scroll(w, "article", 700, "comments"), scroll(w, "article", 700))}

    def check(self, w):
        if (y := w.scrolled("article", "comments")) < 60:
            yield f"the comments are still at {y} px"
        if (y := w.scrolled("article")) > 60:
            yield f"the article itself moved to {y} px"

    def solve(self, w, hand):
        scroll(w, "article", 480, "comments")


class OpenCalculator(Task):
    id = "calculator-open"
    says = "เปิดเครื่องคิดเลขให้หน่อย"
    tags = "quick system"
    limit = 30
    wrong = {"another program": lambda w, hand: (w.screen.open("gnome-text-editor"), w.screen.wait_for("text-editor"))}

    def check(self, w):
        if not w.screen.find("gnome-calculator"):
            yield "no calculator window is open"

    def solve(self, w, hand):
        w.screen.open("gnome-calculator")
        w.screen.wait_for("gnome-calculator")


class NewTab(Task):
    id = "tab-new"
    says = "เปิดแท็บใหม่"
    tags = "quick browser"
    limit = 25
    page = "shop/"

    def check(self, w):
        w1 = w.screen.find("google-chrome")
        if not w1 or not w1["title"].startswith("New Tab"):
            yield f"the browser shows {w1['title'] if w1 else 'nothing'!r}, not a new tab"
        if w.site.log("shop", "close"):
            yield "the shop's tab was closed"

    def solve(self, w, hand):
        w.screen.person(["key", "ctrl+t"], ["wait", 1])


class CloseTab(Task):
    id = "tab-close-en"
    says = "close this tab"
    tags = "quick browser"
    limit = 25
    page = ("mail/?lang=en", "article/?lang=en")
    wrong = {"closed the browser": lambda w, hand: (w.screen.close("google-chrome"), hand.step())}

    def check(self, w):
        if not w.site.log("article", "close"):
            yield "the magazine's tab is still open"
        if w.site.log("mail", "close"):
            yield "the mail tab was closed too"

    def solve(self, w, hand):
        w.screen.person(["key", "ctrl+w"], ["wait", 1])


class GoBack(Task):
    id = "back"
    says = "ย้อนกลับ"
    tags = "quick browser"
    limit = 25
    page = ""

    def setup(self, w):
        # A page only counts as "back" for the browser when the person went on from it with a click of their own.
        w.person_clicks("index", "shop")
        w.wait_open("shop")

    def check(self, w):
        opened = [e["page"] for e in w.site.log() if e["event"] == "open"]
        if opened[-2:] != ["shop", "index"]:
            yield f"the browser went through {' > '.join(opened)}, and is not back on the start page"

    def solve(self, w, hand):
        w.screen.person(["key", "alt+Left"], ["wait", 1])
