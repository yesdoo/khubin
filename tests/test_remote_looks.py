"""Rules of the design that can be measured, in every state, on every size, in both themes and languages: Stop can always be
pressed, everything can be hit with a thumb, everything can be read, nothing runs out of the screen."""
import asyncio
import contextlib
import re

import pytest

from khubin.remote import access
from khubin.remote.server import WEB
from tests.remote_pages.browser import PHONE, SIZES, browser, tab
from tests.remote_pages.kit import at_rest, calm, FakeHub, page_server, picture, until

MEASURE = r"""() => {
  const wrong = [], $ = (s) => document.querySelector(s);
  const canvas = new OffscreenCanvas(1, 1).getContext("2d", { willReadFrequently: true });
  const rgba = (colour) => { canvas.clearRect(0, 0, 1, 1); canvas.fillStyle = colour; canvas.fillRect(0, 0, 1, 1); const [r, g, b, a] = canvas.getImageData(0, 0, 1, 1).data; return [r, g, b, a / 255] };
  const over = (top, below) => [0, 1, 2].map((i) => top[i] * top[3] + below[i] * (1 - top[3])).concat(1);
  const light = (c) => c.slice(0, 3).map((v) => (v /= 255) <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4).reduce((s, v, i) => s + v * [.2126, .7152, .0722][i], 0);
  const name = (e) => e.tagName.toLowerCase() + (e.id ? "#" + e.id : "") + (e.className?.baseVal === undefined && e.className ? "." + e.className : "") + " “" + (e.textContent || "").trim().slice(0, 30) + "”";
  const seen = (e) => e.checkVisibility({ opacityProperty: true, visibilityProperty: true }) && e.getBoundingClientRect().width > 1;
  const at = (x, y) => document.elementFromPoint(x, y);
  const turned = $("#app").classList.contains("turned");

  // Stop: on top, whole, large
  const pairing = seen($("#pairing"));
  if (!pairing) {
    const r = $("#stop").getBoundingClientRect(), [x, y] = [r.x + r.width / 2, r.y + r.height / 2];
    if (!seen($("#stop"))) wrong.push("Stop cannot be seen");
    if (r.x < 0 || r.y < 0 || r.right > innerWidth + .5 || r.bottom > (visualViewport.height + visualViewport.offsetTop) + .5) wrong.push(`Stop is outside: ${JSON.stringify(r)}`);
    if (r.width < 48 || r.height < 48) wrong.push(`Stop is small: ${r.width} x ${r.height}`);
    for (const [dx, dy] of [[0, 0], [-r.width / 3, 0], [r.width / 3, 0], [0, -r.height / 3], [0, r.height / 3]]) if (!at(x + dx, y + dy)?.closest("#stop")) wrong.push("something lies on Stop: " + name(at(x + dx, y + dy) ?? document.body));
  }
  // buttons: 48 px each way, unless something else lies on them right now
  for (const b of document.querySelectorAll("button, input[type=checkbox]")) {
    if (!seen(b) || b.disabled) continue;
    const target = b.closest("label") ?? b, r = target.getBoundingClientRect(), [x, y] = [r.x + r.width / 2, r.y + r.height / 2];
    const box = b.closest("#story, #sheet, #card, .thing")?.getBoundingClientRect();
    const end = b.closest("#card") && !b.closest(".choices") && $("#card .choices")?.getBoundingClientRect().top || box?.bottom;    // the answers stay in view
    if (box && (y - 24 < box.top || y + 24 > end)) continue;                    // scrolled half away
    if (!target.contains(at(x, y))) continue;
    for (const [dx, dy] of [[23, 0], [-23, 0], [0, 23], [0, -23]]) {
      const [px, py] = [x + dx, y + dy];
      if (px < 0 || py < 0 || px >= innerWidth || py >= innerHeight) { wrong.push(`${name(b)} is at the edge`); break }
      if (!target.contains(at(px, py))) { wrong.push(`${name(b)} is smaller than 48 px (${Math.round(r.width)} x ${Math.round(r.height)})`); break }
    }
  }
  // text: contrast, and nothing cut off without a sign
  for (const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT); walker.nextNode();) {
    const e = walker.currentNode.parentElement;
    if (!walker.currentNode.textContent.trim() || !seen(e) || e.closest("noscript, [disabled], .waiting, .answered") || (pairing && !e.closest("#pairing"))) continue;
    const style = getComputedStyle(e);
    let below = [], faint = 1, unseen = false;
    for (let p = e; p; p = p.parentElement) unseen ||= getComputedStyle(p).clipPath !== "none";
    if (unseen) continue;                                                               // only for screen readers
    for (let p = e; p; p = p.parentElement) { const s = getComputedStyle(p); faint *= +s.opacity; below.push(rgba(s.backgroundColor)); if (below.at(-1)[3] === 1) break }
    const ground = below.reverse().reduce((g, c) => over(c, g), [0, 0, 0, 1]);
    const c = rgba(style.color); c[3] *= faint;
    const [a, b] = [light(over(c, ground)), light(ground)].sort((p, q) => q - p), contrast = (a + .05) / (b + .05);
    const size = parseFloat(style.fontSize), large = size >= 24 || (size >= 18.66 && +style.fontWeight >= 600);
    if (contrast < (large ? 3 : 4.5)) wrong.push(`${name(e)} has a contrast of ${contrast.toFixed(2)}`);
    if (size < 13) wrong.push(`${name(e)} is only ${size} px`);
    if (e.scrollWidth > e.clientWidth + 1 && style.overflow === "hidden" && style.textOverflow !== "ellipsis" && style.webkitLineClamp === "none") wrong.push(`${name(e)} is cut off`);
    const range = document.createRange(); range.selectNodeContents(walker.currentNode); const r = range.getBoundingClientRect();
    if (!turned && style.textOverflow !== "ellipsis" && (r.left < -1 || r.right > innerWidth + 1)) wrong.push(`${name(e)} runs out of the screen`);
  }
  // a question: whole, or with "Read on" where the yes was; and its answers in view
  if (seen($("#card"))) {
    for (const e of document.querySelectorAll("#card, #card *")) if (e.scrollHeight > e.clientHeight + 6 && /auto|scroll|hidden/.test(getComputedStyle(e).overflowY) && !e.closest(".more") && !e.querySelector(":scope > .more")) wrong.push(`${name(e)} is cut off without a sign`);
    const answers = $("#card .choices")?.getBoundingClientRect();
    if (answers && !at(answers.x + answers.width / 4, answers.y + answers.height / 2)?.closest(".choices")) wrong.push("the answers are out of sight");
  }
  if (document.documentElement.scrollWidth > innerWidth || document.documentElement.scrollHeight > innerHeight + 1) wrong.push("the page itself can be scrolled");
  for (const f of document.querySelectorAll("textarea, input[type=text]")) if (parseFloat(getComputedStyle(f).fontSize) < 16) wrong.push("an iPhone would enlarge the page for " + name(f));
  return wrong;
}"""

LONG = "ช่วยเปิดไฟล์ใบเสนอราคาของลูกค้าที่ส่งมาเมื่อวานนี้แล้วตรวจยอดรวมภาษีมูลค่าเพิ่มกับเงื่อนไขการชำระเงินให้ครบทุกบรรทัดก่อนที่จะส่งกลับไปให้ฝ่ายบัญชี"
WEBSITE = "https://very-long-name-of-a-website.example.com/" + "a" * 90


async def measured(t, what, found):
    await asyncio.sleep(0.45)                       # until everything has come to rest, and what is still fading is measured once more
    await calm(t.page)
    found += [f"{what}: {w}" for w in await at_rest(lambda: t.page.evaluate(MEASURE))]


def confirm(r, **more):
    r.event("state", state="confirm", text="จะส่งแล้ว ให้ส่งเลยไหม?", sub="")
    r.event("confirm", **({"id": "c1", "title": "จะส่งแล้ว ให้ส่งเลยไหม?", "detail": "กด “ส่ง” ใน Gmail\nถึง: a@b.example", "note": "AI: ส่งเมลใบเสนอราคาถึง a@b.example", "kind": "send", "seconds": None, "offer_all": True} | more))


async def through_all_states(r, t, found):
    r.frame(picture(1), (1920, 1080))
    await measured(t, "ready", found)
    r.event("transcript", text=LONG, final=False)
    await measured(t, "words", found)
    r.event("transcript", text=LONG, final=True)
    r.event("state", state="acting", text="คลิก " + LONG, sub="12")
    for i in range(6):
        r.event("action", n=i, verb="click", label=LONG if i % 2 else WEBSITE, x=700, y=400, ok=i != 4, err="")
    r.event("say", text=LONG + "\n" + WEBSITE)
    await measured(t, "acting", found)
    confirm(r)
    await measured(t, "confirm", found)
    r.event("close_card", id="c1")
    confirm(r, id="c1b", note=f"AI: {LONG[:200]}\nเทอร์มินัล: malee@server: ~/Documents\nคู่บิน มองไม่เห็นคำสั่งนี้ทั้งบรรทัด ดูในเทอร์มินัลก่อนตอบ", detail=f"กด “ส่ง” ใน {LONG}\n{WEBSITE}\n{LONG}")
    await measured(t, "confirm, as long as it can be", found)
    r.event("close_card", id="c1b")
    confirm(r, id="c2", kind="command", title="จะรันคำสั่งนี้ในเทอร์มินัล รันเลยไหม?", seconds=20, detail="\n".join([f"tar czf ~/backup/{i}.tar.gz {WEBSITE}" for i in range(20)]))
    await measured(t, "long command", found)
    r.event("close_card", id="c2")
    r.event("state", state="ask", text=LONG, sub="")
    r.event("ask", id="c3", text=LONG)
    await measured(t, "question", found)
    r.event("close_card", id="c3")
    r.event("state", state="paused", text="หยุดให้คุณก่อน", sub="กด ▶ หรือบอก “ทำต่อ” เมื่อพร้อม")
    await measured(t, "paused", found)
    r.event("state", state="error", text="ใช้โควตา Claude ครบแล้ว", sub="ใช้ได้อีกครั้ง 21:30")
    await measured(t, "error", found)
    r.event("task", result="done", text=LONG, seconds=100, actions=6)
    r.event("state", state="done", text=LONG, sub="")
    r.event("usage", used=0.93, resets_at=1798200000, warning=True)
    await measured(t, "done", found)
    await t.page.click("#more")
    await measured(t, "menu", found)
    await t.page.click(".risky")
    await measured(t, "menu, sure", found)
    await t.page.click("#more")


@pytest.mark.parametrize("size", list(SIZES))
@pytest.mark.parametrize("theme, language", [("dark", "th"), ("light", "en")])
async def test_every_state_on_every_size(size, theme, language):
    hub, found = FakeHub(), []
    hub.state["language"] = language
    async with page_server(hub) as r, browser("chrome") as b, tab(b, r, SIZES[size], color_scheme=theme) as t:
        r.story.language = language
        await t.open()
        await t.shows("#pairing")
        await measured(t, "pairing", found)
        await t.pair()
        await through_all_states(r, t, found)
        if await t.page.is_visible("#large"):
            await t.page.click("#large")
            await measured(t, "large", found)
            confirm(r, id="c9", note=f"AI: {LONG[:200]}")
            await measured(t, "large, confirm", found)
            r.event("close_card", id="c9")
            r.event("state", state="idle", text="", sub="")
            if await t.page.is_visible("#turn"):
                await t.page.click("#turn")
                await measured(t, "turned", found)
                confirm(r, id="c10")
                await measured(t, "turned, confirm", found)
                r.event("close_card", id="c10")
                await t.page.click("#turn")
            await t.page.click("#large")
        for code, why, name in ((access.IDLE, "idle", "locked"), (access.TAKEN, "iPhone ของใครสักคนที่ชื่อยาวมาก", "taken"), (access.TOO_MANY, "wait", "blocked")):
            r._page.end(code, why)
            await until(lambda: not r.connected)
            await measured(t, name, found)
            await t.page.click("#again")
            await until(lambda: r.connected)
        await r.stop()
        await measured(t, "closed", found)
        await t.page.click("#stop")
        await measured(t, "stop waits", found)
    assert not found, "\n".join(found)


async def test_with_the_keyboard_of_the_phone_open():
    """The keyboard takes the lower half without telling the page's style sheet; Playwright cannot show one, so the window
    gets that much smaller while somebody writes."""
    found = []
    async with page_server(FakeHub()) as r, browser("chrome") as b, tab(b, r, PHONE) as t:
        await t.pair()
        r.frame(picture(1), (1920, 1080))
        await t.page.tap("#text")
        await t.page.set_viewport_size({"width": 390, "height": 664 - 291})
        await t.shows("#app.keyboard")
        await measured(t, "keyboard", found)
        assert not await t.page.is_visible("#talk"), "there is no room, and nobody talks while typing"
        await t.page.fill("#text", LONG * 4)
        await measured(t, "keyboard, long text", found)
        r.event("ask", id="c3", text=LONG)
        await measured(t, "keyboard, question", found)
        box = await t.page.locator("#card h2").bounding_box()
        assert box["y"] >= 0, "the question can be read while answering"
        await t.page.set_viewport_size({"width": 390, "height": 664})
        await t.page.evaluate("document.activeElement.blur()")
        await t.shows("#talk")
    assert not found, "\n".join(found)


# ---------------------------------------------------------------- words

def test_every_word_exists_in_both_languages_and_is_used():
    source = (WEB / "words.js").read_text()
    words = dict(re.findall(r'^  (\w+): \[(.*?)\],$', source.replace(',\n    "', ', "'), re.M | re.S))
    assert len(words) > 100
    for key, both in words.items():
        th, en = re.findall(r'"((?:[^"\\]|\\.)*)"', both)
        assert th and en and th != en, key
        assert set(re.findall(r"\{\d\}", th)) == set(re.findall(r"\{\d\}", en)), key
        assert not re.search("[฀-๿]", en), key
    code = "\n".join(f.read_text() for f in [*WEB.glob("*.js"), WEB / "index.html"] if f.name != "words.js") + (WEB.parent / "page.py").read_text()
    unused = [k for k in words if not re.search(rf'["`]{k}["`]', code)]
    assert unused == ["pair_wrong", "pair_full", "pair_removed", "pair_unknown", "mic_none", "mic_busy", "mic_failed"], "these are put together from two parts"
