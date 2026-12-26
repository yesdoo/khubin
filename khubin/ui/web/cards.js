"use strict";
// What comes out below the capsule and wants an answer: a risky step, a question, a problem, and the menu.

const GUARD = 350;                      // ms in which a new card ignores the mouse and the keyboard

const KINDS = {                         // what each kind of risky step looks like
  send: ["plane", ""], publish: ["globe", ""], account: ["person", ""], long: ["clock", ""],
  delete: ["trash", "careful"], pay: ["card", "careful"], command: ["command", "careful"], answer: ["command", "careful"], cancel: ["forbid", "careful"],
  discard: ["alert", "careful"], overwrite: ["copy", "careful"], power: ["power", "careful"], step: ["alert", "careful"],
};

const round = (name, key, act, extra = "") => el(`button.round${extra}`, { type: "button", tip: t(key), on: { click: act } }, icon(name));

const head = (name, tone, title, weight = "b") => el(`div.head${tone && "." + tone}`, {}, el("span.badge-icon", {}, icon(name)), el(weight, { lines: title }));

/** Ignore everything for a moment, so that a click or a key meant for something else cannot answer. */
function guarded(card) {
  let until = 0;
  const arm = () => {
    until = performance.now() + GUARD;
    card.classList.add("fresh");
    setTimeout(() => performance.now() >= until - 5 && card.classList.remove("fresh"), GUARD);
  };
  arm();
  return { arm, open: () => performance.now() >= until };
}

/** A button that counts only when it was pressed down and let go on the button itself, after the guard. */
function answerButton(what, words, hint, guard, act) {
  let down = false;
  const b = el(`button.word${what}`, { type: "button" }, el("span", { text: words }), el("kbd", { text: hint }));
  b.addEventListener("pointerdown", (e) => { down = e.button === 0 && guard.open(); });
  b.addEventListener("click", (e) => {
    const real = e.detail === 0 ? guard.open() : down;         // detail 0: pressed with the keyboard
    down = false;
    if (real) act();
  });
  return b;
}

// Characters that are invisible or reorder the line could make a command look like another one, so they are shown. In a command
// that goes for everything that only looks like a space, too. Two of them are at home in an emoji.
const HIDDEN = /(?![ \t\n])[\p{Cc}\p{Default_Ignorable_Code_Point}\u2028\u2029\u2800]/gu;
const HIDDEN_IN_COMMAND = /(?![ \t\n])[\s\p{Cc}\p{Default_Ignorable_Code_Point}\u2800]/gu;
/** Only the character before it is looked at, instead of the text up to there with a "$": Chrome 156 finds no emoji in front of one. */
const inEmoji = (text, at) => /[\ufe0f\u200d]/.test(text[at])
  && /[\p{Extended_Pictographic}\p{Emoji_Modifier}\ufe0f]/u.test([...text.slice(Math.max(0, at - 2), at)].at(-1) ?? "");

function exactly(text, hidden = HIDDEN) {
  const out = [];
  let last = 0;
  for (const m of text.matchAll(hidden)) {
    if (inEmoji(text, m.index)) continue;
    out.push(text.slice(last, m.index), el("mark", { text: "U+" + m[0].codePointAt(0).toString(16).toUpperCase().padStart(4, "0") }));
    last = m.index + m[0].length;
  }
  return [...out, text.slice(last)];
}

/** Every word of a command stays in one piece: broken at its hyphen, "-delete" would read like two things. */
const wholeWords = (line) => line.split(/( +)/).map((w) => (/[^ ]/.test(w) ? el("span", {}, ...exactly(w, HIDDEN_IN_COMMAND)) : w));

/** The exact thing a yes is about: a command, or the button on the first line and below it what was typed. It scrolls
 *  when it is long, and says so. */
function thing(text, code) {
  const lines = text.split("\n");
  const inside = el(code && lines.length > 1 ? "div.many" : "div", { tabindex: -1 });
  if (code) inside.append(...lines.map((l) => el("p", {}, ...wholeWords(l))));
  else if (lines.length > 1) inside.append(el("div.where", {}, ...exactly(lines[0])), ...exactly(lines.slice(1).join("\n")));
  else inside.append(...exactly(text));
  const more = el("button.below", { type: "button", hidden: true, on: { click: () => inside.scrollBy({ top: inside.clientHeight - 30, behavior: calm.matches ? "auto" : "smooth" }) } });
  const box = el(`div.thing${code ? ".code" : ""}`, {}, inside, more);
  const look = () => {
    const seen = inside.scrollTop + inside.clientHeight;
    const rest = code && lines.length > 1 ? [...inside.children].filter((p) => p.offsetTop + p.offsetHeight > seen + 4).length      // as they are numbered
      : Math.round((inside.scrollHeight - seen - 9) / (code ? 20 : 22));
    more.hidden = rest < 1;
    more.textContent = t("more_lines", rest);
    box.classList.toggle("more", rest > 0);
  };
  inside.addEventListener("scroll", look);
  return { box, look };
}

/** A command that the person has to run: to read, and to take along with one click. */
function toCopy(command) {
  const copy = round("copy", "copy", () => {
    T.send("copy", { text: command });
    copy.replaceChildren(icon("check"));
    tip(copy, t("copied"));
  });
  return el("div.thing.code", {}, el("div", { text: command }), copy);
}

function countdown(seconds) {
  const left = svg("circle", { class: "left", cx: 10, cy: 10, r: 8, pathLength: 1 });
  const words = el("span");
  const row = el("div.count", {}, svg("svg", { viewBox: "0 0 20 20", width: 20, height: 20 }, svg("circle", { cx: 10, cy: 10, r: 8 }), left), words);
  const end = performance.now() + seconds * 1000;
  const tell = () => {
    const now = Math.max(0, Math.ceil((end - performance.now()) / 1000 - 0.05));
    words.textContent = t("ask_countdown", now);
    left.style.strokeDashoffset = 1 - Math.max(0, now - 1) / seconds;
    if (!now) clearInterval(timer);
  };
  const timer = setInterval(tell, 1000);
  requestAnimationFrame(tell);
  words.textContent = t("ask_countdown", Math.ceil(seconds));
  return { row, stop: () => clearInterval(timer) };
}

function confirmCard({ id, title, detail, note, kind, seconds, offer_all: offerAll }, { answer }) {
  const card = $("#card");
  const [name, tone] = KINDS[kind] ?? ["question", ""];
  const [no, yes] = kind === "long" ? ["stop", "continue"] : ["no", "yes"];              // "keep going?" is no question of doing it or not
  const guard = guarded(card);
  const all = el("input", { type: "checkbox" });
  const say = (yes) => answer({ id, yes, all: yes && all.checked });
  const exact = detail ? thing(detail, kind === "command") : null;
  const clock = seconds ? countdown(seconds) : null;
  return {
    id, guard,
    parts: [
      head(name, tone, title),
      ...(note ? note.split("\n").map((line) => el("div.note", {}, ...exactly(line))) : []),       // what the AI says; the facts are in the box
      exact?.box,
      offerAll ? el("label.tick", {}, all, el("span", { text: t("yes_all") })) : null,
      clock?.row,
      el("div.choices", {}, answerButton("", t(no), "Esc", guard, () => say(false)), answerButton(".accent", t(yes), "Enter", guard, () => say(true))),
    ],
    placed: () => exact?.look(),
    key: (e) => {
      if (e.repeat || !guard.open() || (e.key !== "Enter" && e.key !== "Escape")) return false;
      say(e.key === "Enter");
      return true;
    },
    gone: () => clock?.stop(),
  };
}

function askCard({ id, text }, { reply, leave, layout }) {
  const box = el("textarea", { ...PLAIN, rows: 1, placeholder: t("answer_here") });
  const send = round("send", "send", () => field.give(), ".accent");
  const change = () => {
    send.disabled = !field.text.trim();
    layout();
  };
  const field = new Field(box, { most: 6, send: (answer) => reply({ id, text: answer }), leave, change });
  send.disabled = true;
  return {
    id, field,
    parts: [head("question", "", text, "div"), el("div.answer", {}, box, send)],
    placed: () => field.fit(box.clientWidth || 330),
    key: () => false,
  };
}

function errorCard({ text, sub }, { again, close }) {
  const guard = guarded($("#card"));
  const [todo, command] = sub.split(": ");                      // what has to be typed stands behind a colon, see core/texts.py
  return {
    id: "error", guard,
    parts: [
      head("alert", "wrong", text),
      sub ? el("div.hint", { lines: todo }) : null,
      command ? toCopy(command) : null,
      el("div.choices", {}, answerButton("", t("close"), "Esc", guard, close), answerButton(".accent", t("retry"), "Enter", guard, again)),
    ],
    key: (e) => {
      if (e.repeat || !guard.open() || (e.key !== "Enter" && e.key !== "Escape")) return false;
      (e.key === "Enter" ? again : close)();
      return true;
    },
  };
}

function menuParts(usage, hotkey, update, { settings, hide, quit, again, report, renew, speech }) {
  const item = (name, key, act, hint) => el("button", { type: "button", role: "menuitem", on: { click: act } }, icon(name), el("span", { text: t(...[key].flat()) }), hint ? el("small", { text: hint }) : null);
  const newer = update?.possible && update.state === "new" ? item("get", ["update_to", update.version], renew) : null;
  return [newer, item("settings", "settings", settings), item("hide", "hide_bar", hide, keyNames(hotkey).join("+")), item("again", "start_again", again), item("flag", "report", report), item("power", "quit", quit),
    speechView(speech), usageView(usage)].filter(Boolean);
}
