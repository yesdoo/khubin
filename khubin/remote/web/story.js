// The conversation: what the person said, what the AI answered and what it did, the newest at the bottom.

import { el, head, icon } from "./dom.js";
import { language, t } from "./words.js";

const KEPT = 200;                   // items, as many as the computer keeps
const NEAR = 60;                    // px from the end: whoever is that close wants to stay at the end
const PAUSE = 600;                  // seconds without anything: then say what time it is
const FEW = 2;                      // so many steps are simply shown; more are folded into one line

export class Story {
  run = null;                       // which life of the computer's program the numbers belong to
  #list;
  #latest;
  #choose;
  #items = [];
  #steps = null;                    // the group that new steps go into
  #onCard = null;                   // the newest question or problem: while a card shows it, it need not stand here too
  #at = 0;
  #end = true;                      // the person sees the newest line, and wants to go on seeing it
  #live;
  #words = "";                      // that stand in #live ...
  #wait = false;                    // ... with dots behind them
  #waiting = new Map();             // what was typed and is not confirmed yet: id -> element

  /** choose(text): somebody tapped an example. */
  constructor(list, latest, choose) {
    this.#list = list;
    this.#latest = latest;
    this.#choose = choose;
    this.#live = el("li.you.live", { hidden: true });
    const box = list.parentElement;
    let touched = -Infinity;
    for (const what of ["touchmove", "wheel", "pointerdown", "keydown"]) box.addEventListener(what, () => { touched = performance.now(); }, { passive: true });
    box.addEventListener("scroll", () => {
      const near = box.scrollHeight - box.scrollTop - box.clientHeight < NEAR;
      if (near) latest.hidden = this.#end = true;
      else if (performance.now() - touched < 300) this.#end = false;                    // otherwise it is us who scroll
    }, { passive: true });
    // Whatever changes, a card that takes the room or a line that is added: who was at the end stays there.
    const stay = new ResizeObserver(() => { if (this.#end) this.#toEnd(false); });
    stay.observe(box);
    stay.observe(list);
    latest.addEventListener("click", () => this.#toEnd(true));
    this.redraw();
  }

  /** Number of the newest item that came from the computer. */
  get newest() { return this.#items.at(-1)?.n ?? 0; }

  get empty() { return this.#items.length === 0 && this.#waiting.size === 0; }

  /** What the computer tells. Returns what was typed here but never arrived there. */
  take({ items, run = this.run, whole = false, missed = false }) {
    const stay = this.#end;
    this.run = run;
    if (whole) this.clear();
    if (items.length && this.empty) this.#list.replaceChildren(this.#live);
    for (const item of items) {
      this.#items.push(item);
      this.#draw(item);
    }
    this.#items.splice(0, this.#items.length - KEPT);
    while (this.#list.childElementCount > 3 * KEPT) this.#list.firstElementChild.remove();
    let lost = [];
    if (missed) {
      lost = [...this.#waiting.values()].map((e) => e.textContent);
      for (const e of this.#waiting.values()) e.remove();
      this.#waiting.clear();
      if (this.empty) this.redraw();
    }
    if (stay || missed) this.#toEnd(false);
    else if (items.length) this.#latest.hidden = false;
    return lost;
  }

  /** Something typed here, shown at once. `id` comes back with the computer's answer. */
  typed(text, id) {
    if (this.empty) this.#list.replaceChildren(this.#live);
    const e = el("li.you.waiting", { text });
    this.#waiting.set(id, e);
    this.#live.before(e);
    this.#toEnd(true);
  }

  /** What was typed was not accepted. Takes it away again and returns it. */
  untyped(id) {
    const e = this.#waiting.get(id);
    this.#waiting.delete(id);
    e?.remove();
    if (this.empty) this.redraw();
    return e?.textContent ?? "";
  }

  /** The words while they are being spoken: those that no longer change are bright. `hint` stands there until they come. `wait`: they have
   *  finished, but a slower recogniser is still at work on the sentence. Three dots behind it say so, as on the desktop. */
  words(text, hint = "", wait = false) {
    const before = this.#words;
    if (text === before && wait === this.#wait && this.#live.hidden === !(text || hint)) return;
    const stay = this.#end;
    this.#words = text;
    this.#wait = wait;
    if ((text || hint) && this.empty) this.#list.replaceChildren(this.#live);
    let same = 0;
    while (same < text.length && (wait || text[same] === before[same])) same += 1;
    while (same > 0 && /\p{M}/u.test(text[same] ?? "")) same -= 1;          // never between a letter and its marks
    this.#live.replaceChildren(el("bdi", { text: text.slice(0, same) }), el("bdi.open", { text: text.slice(same) || (text ? "" : hint) }),
      ...(wait ? [el("bdi.more", {}, el("i"), el("i"), el("i"))] : []));
    this.#live.hidden = !text && !hint;
    if (this.#live.hidden && this.empty) this.redraw();
    if (stay) this.#toEnd(false);
  }

  /** A card with the newest question or problem was opened or closed. */
  asking(yes) {
    if (this.#onCard) this.#onCard.hidden = yes;
  }

  clear() {
    this.#items = [];
    this.#waiting.clear();
    this.redraw();
  }

  /** From the beginning, also in another language. */
  redraw() {
    this.#at = 0;
    this.#steps = this.#onCard = null;
    this.#latest.hidden = true;
    if (this.empty) {
      this.#list.replaceChildren(el("li.examples", {}, el("h2", { text: t("examples") }),
        ...["example_1", "example_2", "example_3"].map((key) => el("button", { type: "button", text: t(key), on: { click: () => this.#choose(t(key)) } }))), this.#live);
      return;
    }
    this.#list.replaceChildren(...this.#waiting.values(), this.#live);
    const waiting = this.#list.firstElementChild;
    for (const item of this.#items) this.#draw(item, waiting);
    this.#toEnd(false);
  }

  // ---------------------------------------------------------------- drawing

  #draw(item, before = this.#live) {
    const put = (...elements) => { for (const e of elements) before.before(e); };
    if (item.at - this.#at > PAUSE) (this.#waiting.get(item.by) ?? before).before(el("li.time", { text: clock(item.at) }));
    this.#at = item.at;
    if (item.kind === "step") {
      if (!this.#steps) {
        this.#steps = new Steps(() => { this.#end = false; });      // they want to read those, not what comes next
        put(this.#steps.element);
      }
      this.#steps.add(item);
      return;
    }
    if (item.kind === "end") {
      const failed = item.result === "fail";
      if (item.text && !failed) put(answer(item.text));
      if (item.text || item.steps > 1 || item.result !== "done") {
        const line = end(item);
        put(line);
        if (failed) this.#onCard = line;
      }
    } else if (item.kind === "you") {
      const typed = this.#waiting.get(item.by);
      if (typed) {
        this.#waiting.delete(item.by);
        typed.classList.remove("waiting");
      } else put(el("li.you", { text: item.text }));
    } else if (item.kind === "ask") {
      this.#onCard = el("li.ai.question", {}, icon("question", 18), el("div", {}, el("p", { text: item.text }), item.detail ? el("p.detail", { text: item.detail }) : null));
      put(this.#onCard);
    } else {
      put(answer(item.text));
    }
    this.#steps?.fold();
    this.#steps = null;
  }

  // ---------------------------------------------------------------- staying at the end

  #toEnd(glide) {
    const box = this.#list.parentElement;
    this.#end = true;
    box.scrollTo({ top: box.scrollHeight, behavior: glide ? "smooth" : "auto" });
    this.#latest.hidden = true;
  }
}

/** The steps of one stretch of work. While it goes on the last ones can be read; afterwards one line stands for all. */
class Steps {
  #lines = el("ol");
  #count = el("span");
  #more = el("button", { type: "button", "aria-expanded": "false", hidden: true, on: { click: () => this.#toggle() } }, this.#count, icon("down", 16));
  #opened;
  element = el("li.steps.now", {}, this.#more, this.#lines);

  constructor(opened) {
    this.#opened = opened;
  }

  add({ text, ok }) {
    this.#lines.append(el(ok ? "li" : "li.not", { text }));
    const n = this.#lines.childElementCount;
    this.#count.textContent = t("steps", n);
    this.#more.hidden = n <= FEW;
    this.element.classList.toggle("few", n <= FEW);
  }

  fold() {
    this.element.classList.remove("now");
  }

  #toggle() {
    const all = this.element.classList.toggle("all");
    this.#more.setAttribute("aria-expanded", String(all));
    if (all) this.#opened();
  }
}

const answer = (text) => el("li.ai", {}, head(13), el("p", { text }));

const ENDS = { done: ["check", "done"], fail: ["alert", "failed"], stopped: ["stop", "stopped"] };

function end({ result, seconds, text }) {
  const [name, key] = ENDS[result] ?? ENDS.done;
  const took = seconds < 1.5 ? "" : seconds < 90 ? t("seconds", Math.round(seconds)) : t("minutes", Math.round(seconds / 60));
  return el(`li.end.${result}`, {}, icon(name, 16), el("span", { text: [(result === "fail" && text) || t(key), took].filter(Boolean).join(" · ") }));
}

function clock(at) {
  const day = 86400000;
  const today = new Date(at * 1000).toDateString() === new Date().toDateString();
  const how = { hour: "2-digit", minute: "2-digit", ...(today ? {} : Date.now() - at * 1000 < 6 * day ? { weekday: "short" } : { day: "numeric", month: "short" }) };
  return new Date(at * 1000).toLocaleString(language() === "th" ? "th-TH" : "en-GB", how);
}
