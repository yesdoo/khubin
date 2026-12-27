// Whatever waits for the person, always in the same place above the dock: a risky step (yes or no), something the AI
// wants to know, a spot to click by hand, a pause, a problem.

import { el, icon } from "./dom.js";
import { t } from "./words.js";

const DEAD_YES = 700;               // ms in which a new question cannot be answered with yes ...
const DEAD_NO = 250;                // ... or no: a tap that was meant for something else must not answer it
const LAST = 20;                    // seconds: from then on it says how much time is left
const TRY_AGAIN = 2000;             // ms: when nothing has changed by then, "go on" can be pressed once more

const KINDS = {                     // what each kind of risky step looks like; the same as on the desktop
  send: ["plane", ""], publish: ["globe", ""], account: ["person", ""], long: ["clock", ""], step: ["alert", "careful"],
  delete: ["trash", "careful"], pay: ["card", "careful"], command: ["command", "careful"], answer: ["command", "careful"], cancel: ["forbid", "careful"],
  discard: ["alert", "careful"], overwrite: ["copy", "careful"], power: ["power", "careful"],
};

export class Cards {
  open = null;                      // the question that waits, as the computer sent it
  left = false;                     // on a phone on its side: which half of the picture it covers
  #box;
  #on;
  #clock = 0;
  #left = null;                     // the line that says how much time there is
  #answered = null;                 // the last question that was answered here

  /** on: {decide(card, word) -> promise of whether it was sent, goOn(), changed(), touched(), doIt(): the AI shall do what it
   *  wanted to show, dismissed(title of the problem), again(): this question has been answered, but that got lost,
   *  room(yes): the rest of the page makes room -> whether hardly anything is left of the picture without that,
   *  keyboard(): put the phone's keyboard away -> whether it was open} */
  constructor(box, on) {
    this.#box = box;
    this.#on = on;
    box.addEventListener("scroll", () => {
      this.#look?.();
      this.#more();
    }, { passive: true });
    for (const what of ["pointerdown", "wheel", "keydown"]) box.addEventListener(what, on.touched, { passive: true });
    // An answer must not take the focus: the phone's keyboard would go, and the button move away below the finger.
    box.addEventListener("pointerdown", (e) => e.target.closest("button, label") && e.preventDefault());
  }

  /** `left`: what it is about is on the right. The same question again only has another time; then false. But when it has been
   *  answered already, that answer never arrived. */
  show(card, left = false) {
    card.since ??= performance.now();
    const lost = card.id === this.#answered;
    if (this.open && !lost && ["id", "card", "kind", "title", "detail", "note", "all"].every((k) => this.open[k] === card[k]) && this.open !== card) {
      this.open = card;
      this.#left?.replaceWith(this.#time(card));
      return false;
    }
    this.close();
    this.open = card;
    this.left = left;
    this.#box.className = left ? "left" : "";
    this.#box.setAttribute("aria-label", card.title);
    this.#box.replaceChildren(...{
      confirm: () => this.#confirm(card),
      ask: () => [title("question", "", card.title), el("p.hint", { lines: t("answer_hint") })],
      guide: () => [title("follow", "", card.title), el("p.hint", { lines: t("guide_text") }),
        this.#goOn("", "guide_done", other("guide_do", () => this.#on.doIt()))],
      paused: () => [title("pause", "", card.title), el("p.hint", { lines: card.detail }), this.#goOn("play", "go_on")],
      error: () => [title("alert", "wrong", card.title), card.detail ? el("p.hint", { lines: card.detail }) : null,
        this.#goOn("again", "again", other("close", () => {
          this.#on.dismissed(card.title);
          this.close();
        }))],
    }[card.card]().filter(Boolean));
    this.#box.hidden = false;
    this.#box.scrollTop = 0;
    this.#on.changed();
    this.settle();
    this.#answered = null;
    if (lost) this.#on.again();
    return true;
  }

  /** `id`: only if this is the one that is open. */
  close(id = this.open?.id) {
    if (!this.open || id !== this.open.id) return;
    this.#on.room(false);
    clearInterval(this.#clock);
    this.open = this.#left = null;
    this.#look = null;
    this.#box.hidden = true;
    this.#box.replaceChildren();
    this.#on.changed();
  }

  /** The space for it has changed. Where there is little, and the question does not fit, everything but Stop makes room. */
  settle() {
    if (!this.open) return;
    const squeezed = this.#on.room(false);
    const cut = (e) => e && e.scrollHeight - e.clientHeight > 6;
    if (squeezed || cut(this.#box) || cut(this.#box.querySelector(".read > div"))) this.#on.room(true);
    this.#look?.();
    this.#more();
  }

  /** A long question of the AI may be higher than the card can be. */
  #more() {
    const { scrollHeight: high, clientHeight: seen, scrollTop: from } = this.#box;
    this.#box.classList.toggle("more", high - seen - from > 6);
  }

  #look = null;

  #confirm(card) {
    const born = performance.now();
    const [name, tone] = KINDS[card.kind] ?? ["question", ""];
    const about = el("div", { tabindex: 0 },            // first what the AI says, then the facts
      ...(card.note ? card.note.split("\n") : []).map((line) => exactly("p.note", line)),
      card.detail ? exact(card.detail, card.kind === "command") : null);
    const read = el("div.read", {}, about);
    const all = el("input", { type: "checkbox" });
    const [stop, go] = card.kind === "long" ? [t("stop"), t("go_on")] : [t("no"), t("yes")];       // "keep going?" is no question of doing it or not
    const no = el("button.word", { type: "button", text: stop });
    const yes = el("button.word.accent.fresh", { type: "button", text: go });
    const choices = el("div.choices", {}, no, yes);
    let ripe = born + DEAD_YES;     // when a yes begins to count
    let unread = false;

    const ripen = () => {
      ripe = performance.now() + DEAD_YES;
      yes.classList.remove("fresh");
      yes.getBoundingClientRect();  // so that the filling begins again
      yes.classList.add("fresh");
    };
    /** So much of what it is about lies behind the answers, because even the card has too little room. */
    const behind = () => {
      const { scrollHeight: high, clientHeight: seen, scrollTop: from } = this.#box;
      return about.isConnected && high - seen > 6 ? read.offsetTop + read.offsetHeight - from - (seen - choices.offsetHeight) : 0;
    };
    // What will happen has to have been on the screen to its end before it can be allowed.
    this.#look = () => {
      const { scrollHeight: high, clientHeight: seen, scrollTop: from } = about;
      const was = unread;
      if (!was && performance.now() - born > DEAD_YES) return;                  // it has been read once
      unread = !this.#box.clientHeight || high - seen - from > 6 || behind() > 2;        // the first: there is no room for it at all yet
      if (was === unread) return;
      read.classList.toggle("more", unread);
      yes.classList.toggle("accent", !unread);
      yes.replaceChildren(...(unread ? [t("read_on"), icon("down", 18)] : [go]));
      if (unread) yes.classList.remove("fresh");
      else ripen();
    };
    about.addEventListener("scroll", () => this.#look?.(), { passive: true });

    const say = async (word) => {
      no.disabled = yes.disabled = true;
      if (await this.#on.decide(card, word)) {
        this.#box.classList.add("answered");
        this.#answered = card.id;
      } else no.disabled = yes.disabled = false;
    };
    const readOn = () => {
      if (this.#on.keyboard()) return;                                          // put away: that shows more than any scrolling
      if (behind() > 2) this.#box.scrollBy({ top: behind() + 12, behavior: "smooth" });
      else about.scrollBy({ top: 0.8 * about.clientHeight, behavior: "smooth" });
    };
    // When the finger did it, not when a page that was busy heard of it: that tap was meant for what stood here before.
    no.addEventListener("click", (e) => e.timeStamp - born > DEAD_NO && say("false"));
    yes.addEventListener("click", (e) => {
      if (unread) readOn();
      else if (e.timeStamp >= ripe) say(all.checked ? "all" : "true");
    });

    return [
      title(name, tone, card.title),
      about.childElementCount ? read : null,
      card.all ? el("label.tick", {}, all, el("span", { text: t("yes_all") })) : null,
      this.#time(card),
      choices,
    ].filter(Boolean);
  }

  /** The time that is left: from the start when it goes ahead by itself, otherwise only near the end. */
  #time({ seconds, goes_ahead: goesAhead, since }) {
    if (seconds == null) return null;
    const words = el("span");
    const left = el("i");
    const row = el("div.time", { role: "timer" }, el("span.run", {}, left), words);
    const end = since + seconds * 1000;
    const tell = () => {
      const now = Math.max(0, (end - performance.now()) / 1000);
      row.hidden = !goesAhead && now > LAST;
      words.textContent = t(goesAhead ? "goes_ahead" : "answer_within", Math.ceil(now));
      left.style.transform = `scaleX(${now / (goesAhead ? seconds : LAST)})`;
      if (!now) clearInterval(this.#clock);
    };
    clearInterval(this.#clock);
    this.#clock = setInterval(tell, 200);
    this.#left = row;
    tell();
    return row;
  }

  /** The button of a card that only waits for "go on", and perhaps another one beside it. */
  #goOn(name, key, beside = null) {
    const press = () => {
      go.disabled = true;
      setTimeout(() => { go.disabled = false; }, TRY_AGAIN);
      this.#on.goOn();
    };
    const go = el("button.word.accent", { type: "button", on: { click: press } }, name && icon(name, 18), t(key));
    return el("div.choices", {}, beside, go);
  }
}

const other = (key, act) => el("button.word", { type: "button", text: t(key), on: { click: act } });

const title = (name, tone, text) => el(`div.title${tone && "." + tone}`, {}, el("span.sign", {}, icon(name, 20)), exactly("h2", text));

/** An element with this text, tricks made visible, its lines ending where they read best. */
function exactly(what, text) {
  const e = el(what, { lines: text });
  e.replaceChildren(...shown(text));
  return e;
}

/** The exact thing a yes is about. */
function exact(text, code) {
  const lines = text.split("\n");
  // Every word of a command stays in one piece: broken at its hyphen, "-delete" would read like two things.
  const words = (line) => line.split(/( +)/).map((w) => (w.trim() ? el("span", {}, ...shown(w, true)) : w));
  return el(`div.thing${code ? ".code" : ""}${code && lines.length > 1 ? ".many" : ""}`, {},
    ...lines.map((line, i) => el(!code && !i && lines.length > 1 ? "p.where" : "p", {}, ...(code ? words(line) : shown(line)))));
}

const signs = (...spans) => spans.map((span) => span.map((c) => String.fromCodePoint(c)).join("-")).join("");
// Characters without a shape. Thai pages use them between words; in a command they could make one thing look like another.
const INVISIBLE = signs([0xad], [0x200b, 0x200d], [0x2060], [0xfeff]);
// Control characters, and those that turn the order of a line around: those are never meant for a reader.
const TRICKS = signs([0, 8], [0x0b, 0x1f], [0x7f, 0x9f], [0x61c], [0x115f, 0x1160], [0x180e], [0x200e, 0x200f], [0x2028, 0x202e],
  [0x2061, 0x206f], [0x3164], [0xffa0], [0xe0000, 0xe007f]);
const NAMED = new RegExp(`[${TRICKS}]`, "gu");
const NAMED_IN_CODE = new RegExp(`[${TRICKS}${INVISIBLE}]`, "gu");

/** The text with every trick made visible. */
function shown(text, code = false) {
  const out = [];
  let last = 0;
  for (const m of text.matchAll(code ? NAMED_IN_CODE : NAMED)) {
    out.push(text.slice(last, m.index), el("mark", { text: `U+${m[0].codePointAt(0).toString(16).toUpperCase().padStart(4, "0")}` }));
    last = m.index + m[0].length;
  }
  return [...out, text.slice(last)];
}
