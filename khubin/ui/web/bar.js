"use strict";
// The bar: what is going on, the text field, and what the person does with them. place.js puts it all on the screen.

const BUSY = new Set(["thinking", "acting", "paused", "confirm", "ask"]);
const WAITING = new Set(["paused", "confirm", "ask"]);

const S = {
  open: false,                          // the person wants to see the bar, not just the small badge
  state: "idle", text: "", sub: "",
  mic: false, from: "", ears: true, focused: false,     // from: a "phone" or a "laptop", when it is their microphone. ears: there is one here that can be used
  typing: false,                        // the field is in use, whatever else is going on
  aside: false,                         // but nothing is written: it makes room for the steps of a request that they have said
  heard: null,                          // what was said last: {text, settled, waits, wide}, see "transcript"
  bubble: "", until: "", card: null, menu: false, hover: false,      // until: "mic" when the bubble says why nobody listens
  anchor: 0.5, usage: null, speech: null, update: null, hotkey: "",
};

const { body } = document;
const capsule = $("#capsule"), words = $("#words"), bubble = $("#bubble"), card = $("#card"), menu = $("#menu"), fold = $("#fold");
const buttons = Object.fromEntries(["go", "mic", "more", "send", "stop"].map((n) => [n, $("#" + n)]));
$("#sign").append(mark(24), icon("check", 22), icon("phone", 12), icon("laptop", 12));

const asked = [];                       // earlier requests, for the up arrow; kept only while the program runs
const field = new Field($("#field"), { most: 6, past: asked, send: submit, leave, change: () => { drafting(field.text !== ""); renderSoon(); } });

// ---------------------------------------------------------------- what to show

const running = () => BUSY.has(S.state) || S.mic || S.heard?.waits;
const wordOnly = () => !S.text || S.text === t("done") || S.text === t("stopped");
/** It is the person's turn: to answer, to go on, or to click the spot that has a circle around it. Not any more while we work on what they said. */
const theirs = () => !S.heard?.waits && (WAITING.has(S.state) || S.sub === t("waiting_you"));
/** Their words are shown, and not ours. When it is their turn ours say so, but not once they have said something that we still work on. */
const quoting = () => S.heard !== null && (S.heard.waits || S.heard.wide > 0 || !WAITING.has(S.state));

function view() {
  if (!S.open) return running() || S.bubble ? "badge" : "away";
  if (S.typing && (field.text || !S.aside && !quoting())) return "field";
  if (S.heard || S.mic || BUSY.has(S.state) || (S.state === "done" && wordOnly())) return "line";
  return "field";
}

/** Who speaks into another device of theirs has to see that it is not the microphone of this computer that is open. */
const hears = () => t(S.from ? "listening_" + S.from : "listening");

function caption() {
  if (S.state === "confirm" || S.state === "ask") return { text: t("your_turn") };
  if (S.state === "error" || (S.state === "done" && !wordOnly())) return { text: hears() };             // the sentence is below
  if (S.state === "done") return { text: S.text || t("done") };
  if (S.state === "listening" || !BUSY.has(S.state)) return { text: (!S.from && S.text) || hears() };
  const step = /^\d+$/.test(S.sub) ? t("step_n", S.sub) : "";
  return { text: S.text || t("working"), step, sub: step || S.sub === S.text ? "" : S.sub };
}

let due = 0, shownView = "away";

/** At most once per picture: remote-desktop tools type a whole sentence within a few milliseconds. */
function renderSoon() {
  due ||= requestAnimationFrame(() => { due = 0; render(); });
}

function render() {
  const now = view(), busy = BUSY.has(S.state), draft = field.text !== "";
  const arriving = shownView === "away" && now !== "away";       // then everything has to be in its place at once
  shownView = now;
  body.className = Object.entries({
    [now]: true, arriving, busy: (S.heard?.waits || S.state === "thinking" || S.state === "acting") && !theirs(), waiting: theirs(), hearing: S.mic,
    good: S.state === "done" && S.text !== t("stopped"), bad: S.state === "error",
    typing: S.typing, focused: S.focused, draft: draft && S.typing, menu: S.menu, warned: S.usage?.warning, newer: S.update?.possible && S.update.state === "new",
    [S.from]: S.from,                                           // whose microphone it is
  }).filter(([, on]) => on).map(([name]) => name).join(" ");
  const inField = now === "field";
  if (inField) field.box.placeholder = S.from && !busy ? hears() : t(busy ? "placeholder_more" : "placeholder");
  const shown = {
    go: S.state === "paused" && !inField,
    mic: inField ? !draft && (!busy || S.mic) : S.mic || S.state === "listening",
    more: inField && !draft && !busy,
    send: inField && draft,
    stop: busy || (!inField && (S.mic || S.heard?.waits)),
  };
  for (const [name, b] of Object.entries(buttons)) b.classList.toggle("off", !shown[name]);
  buttons.mic.classList.toggle("on", S.mic);
  buttons.mic.classList.toggle("deaf", !S.mic && !S.ears);
  capsule.title = now === "badge" ? [S.from && hears(), t("show_bar")].filter(Boolean).join(" · ") : "";
  const picture = S.from || (S.mic || S.ears ? "mic" : "micoff");
  if (!$("." + picture, buttons.mic)) buttons.mic.replaceChildren(icon(picture));        // only then: a click may be on its way
  tip(buttons.mic, t(S.from ? "mic_off_" + S.from : S.mic ? "mic_off" : S.ears ? "mic_on" : "no_mic"));
  const widths = Object.keys(shown).filter((n) => shown[n]).map((n) => (n === "more" ? 26 : 32));
  place(now, widths.reduce((sum, w) => sum + w, 4 * Math.max(0, widths.length - 1)));
  if (arriving) {
    void capsule.offsetWidth;                                   // take the new shape without a transition
    body.classList.remove("arriving");
  }
  if (now === "away") gone();
  else if (!onScreen) {
    onScreen = true;
    T.send("here");
  }
}

// ---------------------------------------------------------------- the text field and the keyboard

const PAUSE = 30000;                    // ms that somebody may look for the next word
let drafted = 0;                        // when the core last heard that somebody is writing; 0: it thinks nobody is
let wrote = 0, pausing = 0;             // the last real edit, and the timer that goes on telling

/** While somebody writes, the core keeps the AI's hands still, or its next step would take the keyboard away and the rest of the
 *  sentence would land in the program. It hears of the first moment while the AI is at work, of real edits that leave some
 *  text, now and then while they pause in the middle, and at once when nobody writes any more. */
function drafting(on) {
  wrote = performance.now();
  clearInterval(pausing);
  if (on) {
    pausing = setInterval(() => {
      if (S.typing && S.focused && field.text && performance.now() - wrote < PAUSE) tellDrafting(true);
      else clearInterval(pausing);
    }, 2500);
  }
  tellDrafting(on);
}

function tellDrafting(on) {
  const now = performance.now();
  if (on ? drafted && now - drafted < 1000 : !drafted) return;
  drafted = on ? now : 0;
  T.send("drafting", { on });
}

/** Use the field: the keyboard comes to the bar, wherever it was. age: they wanted that so many seconds ago, and may have gone
 *  on with something else. Then it stays with them. */
function useField(age = 0) {
  S.typing = true;
  S.aside = false;
  T.send("want_focus", { age });
  if (BUSY.has(S.state)) drafting(true);
  render();
  field.box.focus();
}

/** Done with the keyboard: it goes back to the program in front. The draft stays. */
function leave() {
  S.typing = false;
  document.activeElement.blur();
  T.send("drop_focus");
  drafting(false);
  render();
}

function submit(text) {
  T.send("submit", { text });
  S.card?.guard?.arm();                                          // a second Enter is no answer to it
  S.bubble = "";
  leave();
}

/** back: GNOME has borrowed the keyboard, for instance to switch the layout. What is being written goes on after that. */
T.on("focused", ({ on, back = false }) => {
  S.focused = on;
  if (on && !S.typing && !S.card) return leave();                // it comes back, but in the meantime there is nothing left to write
  if (on && S.typing) field.box.focus();
  if (!on && !back && (S.typing || document.activeElement !== body)) {
    S.typing = false;
    document.activeElement.blur();
    drafting(false);
  }
  render();
});

addEventListener("keydown", (e) => {
  if (composing(e)) return;
  const at = document.activeElement, answering = S.card?.field?.box === at, writing = at === field.box;
  const pressed = at.matches("button") && (e.key === "Enter" || e.key === " ");         // meant for the button that has the ring around it
  if (S.menu && e.key === "Escape") toggleMenu(false);
  else if (S.card && !pressed && !answering && !(S.typing && field.text) && S.card.key(e)) { /* the card took it */ }
  else if (e.key === "Escape" && !writing && !answering) leave();
  else {
    // The bar has the keyboard, so what is written now is meant for it: the field takes it, beginning with this letter.
    const letter = e.key.length === 1 && !e.ctrlKey && !e.altKey && !e.metaKey;
    if (letter && S.open && S.focused && !pressed && !writing && !answering) beginWriting();
    return;
  }
  e.preventDefault();
  e.stopPropagation();
}, true);

const beginWriting = () => (S.card?.field ? beginAnswer() : useField());

// ---------------------------------------------------------------- the mouse

let press = null;

capsule.addEventListener("pointerdown", (e) => {
  if (e.button !== 0 || e.target.closest("button")) return;
  if (S.typing && e.target === field.box) return;               // place the caret, select text
  e.preventDefault();
  press = { x: e.clientX, there: e.screenX, grip: e.clientX - capsule.getBoundingClientRect().left, id: e.pointerId };
  capsule.setPointerCapture(e.pointerId);
});
capsule.addEventListener("pointermove", (e) => {
  // In the window and on the screen: when the window has just moved, one of the two may change although the hand keeps still.
  if (!press || Math.min(Math.abs(e.clientX - press.x), Math.abs(e.screenX - press.there)) < 6) return;
  T.send("drag", { grip: press.grip, width: capsule.offsetWidth });         // Python follows the mouse from here
  press = null;
});
capsule.addEventListener("pointerup", () => {
  if (!press) return;
  press = null;
  if (view() === "badge") {
    S.open = true;
    T.send("open");
    render();
  } else beginWriting();                                        // also while a step waits for a yes: they may want something else
});
for (const other of ["pointercancel", "contextmenu"]) capsule.addEventListener(other, () => { press = null; });        // on a Mac a click with Ctrl begins like any other

/** A question is there to be answered: a click anywhere on it begins the answer. */
function beginAnswer() {
  T.send("want_focus");
  S.card.field.box.focus();
}
card.addEventListener("pointerdown", (e) => {
  if (e.button !== 0 || !S.card?.field || e.target.closest("button")) return;
  if (e.target !== S.card.field.box) e.preventDefault();        // in the field itself: place the caret, select text
  beginAnswer();
});

const act = (button, does) => button.addEventListener("click", does);
act(buttons.send, () => { field.give(); });
act(buttons.go, () => T.send("resume"));
act(buttons.stop, () => {
  if (S.mic && !BUSY.has(S.state)) setMic(false);
  T.send("stop");
});
act(buttons.mic, () => { setMic(!S.mic); });
act(buttons.more, () => toggleMenu(!S.menu));
act(fold, close);
bubble.addEventListener("click", () => { S.bubble = ""; render(); });

function setMic(on) {
  T.send("mic", { on });
  if (on && !S.ears) return;                        // the core answers with what to do instead
  S.mic = on;
  S.from = "";
  if (!on) {
    S.heard = null;
    if (S.state === "listening") S.state = "idle";
  } else if (!BUSY.has(S.state)) Object.assign(S, { state: "listening", text: "", typing: false });
  render();
}

function close() {
  T.send("close");
  shut();
}

function shut() {
  S.open = S.menu = S.typing = S.hover = false;
  document.activeElement.blur();
  T.send("drop_focus");
  render();
}

let away = 0;
document.documentElement.addEventListener("pointerenter", () => {
  clearTimeout(away);
  S.hover = true;
  render();
});
document.documentElement.addEventListener("pointerleave", () => {
  clearTimeout(away);
  away = setTimeout(() => {
    S.hover = S.menu = false;
    render();
  }, S.menu ? 1200 : 350);
});

function toggleMenu(on) {
  S.menu = on;
  if (on) {
    menu.replaceChildren(...menuParts(S.usage, S.hotkey, S.update, {
      settings: () => { toggleMenu(false); T.send("open_settings"); },
      hide: close,
      quit: () => T.send("quit"),
      again: () => { toggleMenu(false); T.send("start_again"); },
      report: () => { toggleMenu(false); T.send("report"); },
      speech: S.speech,
      renew: () => { toggleMenu(false); T.send("update", { do: "install" }); },
    }));
  }
  render();
}

// ---------------------------------------------------------------- bubble and cards

let folding = 0, saidAt = -Infinity;    // when Python has said something that is no answer

/** Long enough to read: six seconds, and more for a text of many words. */
const readingTime = (text) => Math.min(25000, Math.max(6000, 2000 + 60 * text.length));

function tell(text, until = "") {
  S.bubble = text;
  S.until = until;
  bubble.textContent = text;
  bubble.scrollTop = 0;
  foldLater(readingTime(text));
}

function foldLater(ms) {
  clearTimeout(folding);
  folding = setTimeout(() => {
    if (bubble.matches(":is(:hover, .hover)")) return foldLater(1500);       // still being read
    S.bubble = "";
    render();
  }, ms);
}

function openCard(made) {
  closeCard();
  S.card = made;
  S.menu = false;
  card.replaceChildren(...made.parts.filter(Boolean));
  card.scrollTop = 0;
}

function closeCard() {
  S.card?.gone?.();
  S.card = null;
}

/** The question was answered elsewhere, by voice or on the phone, or it is over. Unless they write something, nobody needs
 *  the keyboard here any more. */
function cardIsOver() {
  closeCard();
  if (S.focused && !S.typing) leave();
}

const answerWith = (event) => (p) => {
  T.send(event, p);
  closeCard();
  if (S.focused) leave();
  render();
};

// ---------------------------------------------------------------- what Python tells us

T.on("words", ({ words: all, language, keys }) => {
  setWords(all, language, keys);
  widthOf(Object.values(all).join(" "));            // finds the fonts for every sign now, while nothing moves (it takes 70 ms)
  render();
});
T.on("colours", (theme) => setColours(theme));
T.on("anchor", ({ at }) => { S.anchor = at; render(); });
T.on("usage", (usage) => { S.usage = usage; render(); });
T.on("speech", (speech) => { S.speech = speech; });
T.on("update", (update) => { S.update = update; render(); });
T.on("hotkey", ({ text }) => { S.hotkey = text; });
// In silence the disc is as large as the mark: any smaller, it looks like a stain between the arrowheads.
T.on("level", ({ v }) => capsule.style.setProperty("--level", (1 + 0.3 * Math.min(1, Math.max(0, v))).toFixed(3)));

T.on("open", ({ focus, age = 0, opening: number = 0 }) => {
  S.open = onScreen = true;             // Python shows the window before it tells us
  opening = number;
  if (!focus) return render();
  if (!S.card || S.card.id === "error") return useField(age);
  T.send("want_focus", { age });        // the keyboard answers the card
  render();
  S.card.field?.box.focus();
});
T.on("shut", shut);

T.on("state", ({ state, text = "", sub = "" }) => {
  const begins = BUSY.has(state) && !BUSY.has(S.state);
  Object.assign(S, { state, text, sub: String(sub ?? "") });
  if (state === "listening") S.mic = true;
  if (state === "idle") Object.assign(S, { mic: false, from: "" });
  if (begins) S.aside = !field.text;                  // said here or into a phone. The keyboard stays with the field, so that a letter brings it back
  else if (!BUSY.has(state) && state !== "done") S.aside = false;
  // Not what was said a moment ago: that somebody whom they have chosen does not listen is found out just when the sentence goes on without them
  if (begins && performance.now() - saidAt > 1000 || state === "error" || (state === "done" && text === t("stopped"))) S.bubble = "";
  if (begins && S.heard) forget(1200);                // time to see what was understood, before the steps take its place
  else if (WAITING.has(state) || (!BUSY.has(state) && state !== "listening")) S.heard = null;
  if (S.card && (S.card.id === "error" ? state !== "error" : !BUSY.has(state))) cardIsOver();
  if (state === "done" && !wordOnly()) tell(text);
  if (state === "error") {
    openCard(errorCard({ text: text || t("unknown"), sub: S.sub }, {
      again: () => { T.send("resume"); closeCard(); if (S.focused) leave(); render(); },
      close: () => { S.state = "idle"; closeCard(); if (S.focused) leave(); render(); },
    }));
  }
  if (state === "error" || state === "confirm" || state === "ask") comeBack();
  render();
});

/** The bar was minimised, but now the person is needed. */
function comeBack() {
  if (S.open) return;
  S.open = true;
  T.send("open");
}

T.on("mic", ({ on, available = true, from = "" }) => {
  Object.assign(S, { mic: on, from, ears: available });
  if (on && S.until === "mic") S.bubble = "";                    // they have pressed the button again at once
  if (!on && S.state === "listening") S.state = "idle";
  render();
});

let forgetting = 0;
function forget(ms) {
  clearTimeout(forgetting);
  forgetting = setTimeout(() => {
    S.heard = null;
    calmWidth = 0;
    render();
  }, ms);
}

const LATE = 10000;                     // ms: by then it is over, even if nobody has told us

/** wait: they have finished, but a slower recogniser is still at work on the sentence and may find other words. Three dots behind it say so.
 *  heard.wide: how wide the capsule was meanwhile. It stays so for the words that count in the end. */
T.on("transcript", ({ text, final, wait = false }) => {
  let same = 0;
  const before = S.heard;
  if (final || wait) same = text.length;
  else while (same < text.length && text[same] === before?.text[same]) same++;
  while (same > 0 && /\p{M}/u.test(text[same] ?? "")) same--;             // never between a letter and its marks
  S.heard = text ? { text, settled: same, waits: wait, wide: before?.waits ? before.wide : 0 } : null;
  forget(wait ? LATE : final || BUSY.has(S.state) ? 1600 : 6000);
  render();
});

T.on("say", ({ text, until }) => { saidAt = performance.now(); tell(text, until); render(); });
T.on("confirm", (p) => { openCard(confirmCard(p, { answer: answerWith("answer") })); comeBack(); render(); });
T.on("ask", (p) => { openCard(askCard(p, { reply: answerWith("reply"), leave, layout: () => { drafting(S.card.field.text !== ""); renderSoon(); } })); comeBack(); render(); });
T.on("close_card", ({ id }) => {
  if (S.card?.id !== id) return;
  cardIsOver();
  render();
});

addEventListener("resize", render);
fonts.then(() => { render(); T.send("ready"); });
