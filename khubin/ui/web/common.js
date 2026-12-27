"use strict";
// Shared by all pages: messages to and from Python, words, icons, colours.

// ---------------------------------------------------------------- what shows us: the only part that differs from system to system

// WebKit (GNOME, macOS), WebView2 (Windows), or an ordinary Chrome in which a test plays Python.
const outside = globalThis.webkit?.messageHandlers?.khubin ?? globalThis.chrome?.webview ?? { postMessage: (text) => globalThis.python?.(text) };
globalThis.chrome?.webview?.addEventListener("message", (e) => T.receive(e.data));       // the others call T.receive
if (globalThis.chrome?.webview) document.documentElement.classList.add("shaped");        // the window of the bar, see bar.css

/** The key belongs to the input method, which is putting a word together. When the word is finished, Safari only says so with
 *  this number. */
const composing = (e) => e.isComposing || e.keyCode === 229;

/** For every text field: what they write is what arrives. macOS would correct it, Windows would offer to complete it. */
const PLAIN = { autocomplete: "off", autocorrect: "off", autocapitalize: "off", spellcheck: "false", writingsuggestions: "false" };

// A right click is for text: the view offers to cut, copy and paste there. Elsewhere it would show the menu of a web browser.
addEventListener("contextmenu", (e) => { if (!e.target.closest("input, textarea") && getSelection().isCollapsed) e.preventDefault(); });

// ---------------------------------------------------------------- messages

const T = {
  _on: new Map(),
  on(name, act) { this._on.set(name, act); },
  send(name, data = {}) { outside.postMessage(JSON.stringify({ e: name, p: data })); },
  receive(text) {
    const { e, p } = JSON.parse(text);
    try {
      this._on.get(e)?.(p);
    } catch (problem) {                       // one bad message must not stop the page, but somebody has to hear of it
      T.send("problem", { text: `${e}: ${problem} ${problem.stack ?? ""}` });
    }
  },
};
addEventListener("error", (e) => T.send("problem", { text: `${e.message} (${e.filename}:${e.lineno})` }));
addEventListener("unhandledrejection", (e) => T.send("problem", { text: String(e.reason) }));

let under = [];                         // what the mouse is over, from the innermost element outwards
/** On a Mac a page hears nothing of the mouse while another program has the keyboard, and that is how our bar lives. So its view
 *  says where the mouse is, or no place when it has left. The style sheets have .hover beside :hover for this. On Windows every
 *  click goes through the sheet of the drawings, and a window that only consists of the small x's catches those: click. */
T.on("mouse", ({ x, y, click = false }) => {
  const now = [];
  for (let e = x == null ? null : document.elementFromPoint(x, y); e; e = e.parentElement) now.push(e);
  const tell = (all, on) => all.forEach((e) => {
    e.classList.toggle("hover", on);
    e.dispatchEvent(new PointerEvent(on ? "pointerenter" : "pointerleave"));
  });
  tell(under.filter((e) => !now.includes(e)), false);
  tell(now.filter((e) => !under.includes(e)), true);
  under = now;
  if (click) now.find((e) => e.matches("button"))?.click();
});

// ---------------------------------------------------------------- words

let WORDS = {};
const t = (key, ...args) => (WORDS[key] ?? key).replace(/\{(\d)\}/g, (_, i) => args[i] ?? "");

/** Fill every element that names its words in the page: data-t for the text, data-tip for the tooltip. keys: what stands on the
 *  keys of this computer, where it is something else than below. */
function setWords(words, language, keys) {
  WORDS = words;
  Object.assign(KEYS, keys);
  document.documentElement.lang = language;
  for (const e of document.querySelectorAll("[data-t]")) e.textContent = t(e.dataset.t);
  for (const e of document.querySelectorAll("[data-tip]")) tip(e, t(e.dataset.tip));
}

function tip(element, text) {
  element.title = text;
  element.setAttribute("aria-label", text);
}

/** The pages measure their texts, so they wait for the font, in both weights. */
const fonts = Promise.all([400, 600].map((weight) => document.fonts.load(`${weight} 15px Khubin`, "aก")))
  .catch((e) => T.send("problem", { text: `the font: ${e}` }));

// ---------------------------------------------------------------- elements

const $ = (selector, root = document) => root.querySelector(selector);

/** A text that may need several lines. Thai has spaces between phrases, not between words, and reads best when its lines end at
 *  one (.phrases in the style sheet). Only a phrase that may be longer than a line has to be broken between its words: measured,
 *  26 letters without the marks above and below them fit into every place we have, down to the title of a card on a phone. */
function lay(element, text) {
  element.textContent = text;
  element.classList.toggle("phrases", text.split(/\s+/).every((phrase) => phrase.replace(/\p{M}/gu, "").length <= 26));
}

/** el("button.round.quiet", {text, title, on: {click}}, child, ...): text is always text, never markup. `lines` instead of
 *  `text` when it may need more than one. */
function el(what, props = {}, ...children) {
  const [tag, ...classes] = what.split(".");
  const e = document.createElement(tag || "div");
  if (classes.length) e.className = classes.join(" ");
  for (const [k, v] of Object.entries(props)) {
    if (k === "text") e.textContent = v;
    else if (k === "lines") lay(e, v);
    else if (k === "on") for (const [name, act] of Object.entries(v)) e.addEventListener(name, act);
    else if (k === "tip") tip(e, v);
    else if (v === true) e.setAttribute(k, "");
    else if (v !== false && v != null) e.setAttribute(k, v);
  }
  e.append(...children.filter((c) => c != null));
  return e;
}

function svg(tag, props = {}, ...children) {
  const e = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(props)) e.setAttribute(k, v);
  e.append(...children);
  return e;
}

// ---------------------------------------------------------------- icons: one 20 px grid, one line of 1.6 px, round ends

const ICONS = {
  mic: "M10 2.8a2.7 2.7 0 0 1 2.7 2.7v4a2.7 2.7 0 0 1-5.4 0v-4A2.7 2.7 0 0 1 10 2.8zM4.8 9.7a5.2 5.2 0 0 0 10.4 0M10 14.9v2.3",
  micoff: "M12.7 7.6V5.5a2.7 2.7 0 0 0-5.1-1.2M7.3 7.8v1.7a2.7 2.7 0 0 0 4 2.4M4.8 9.7a5.2 5.2 0 0 0 7.8 4.5M15.2 9.7c0 .8-.2 1.6-.5 2.3M10 14.9v2.3M3.6 3.2l12.8 13",
  send: "M10 15.8V4.6M5.2 9.2 10 4.4l4.8 4.8",
  play: "M7.2 5v10l8-5z",
  close: "M5.8 5.8l8.4 8.4M14.2 5.8l-8.4 8.4",
  menu: "M10 4.8h.01M10 10h.01M10 15.2h.01",
  check: "M4.6 10.6l3.5 3.5 7.3-7.9",
  alert: "M10 3.6 17.2 16H2.8zM10 8.2v3.3M10 13.6h.01",
  settings: "M3 6.4h7.2M14.8 6.4H17M3 13.6h2.2M9.8 13.6H17M10.2 6.4a2.3 2.3 0 1 0 4.6 0 2.3 2.3 0 1 0-4.6 0zM5.2 13.6a2.3 2.3 0 1 0 4.6 0 2.3 2.3 0 1 0-4.6 0z",
  hide: "M5 11.8l5-5 5 5",
  down: "M5.6 8l4.4 4.4L14.4 8",
  get: "M10 3.4v8.8M6.1 8.5 10 12.4l3.9-3.9M4.2 16.3h11.6",
  power: "M10 2.9v6.2M6.2 5.3a6.3 6.3 0 1 0 7.6 0",
  plane: "M16.8 3.2 8.9 11.1M16.8 3.2l-5 13.4-2.9-5.5-5.5-2.9z",
  trash: "M3.6 5.6h12.8M8 5.6V3.7h4v1.9M5.3 5.6l.8 10.8h7.8l.8-10.8M8.5 8.8v4.4M11.5 8.8v4.4",
  card: "M4.4 4.6h11.2a1.9 1.9 0 0 1 1.9 1.9v7a1.9 1.9 0 0 1-1.9 1.9H4.4a1.9 1.9 0 0 1-1.9-1.9v-7a1.9 1.9 0 0 1 1.9-1.9zM2.5 8.5h15M5.6 12.3h2.8",
  command: "M4.6 3.7h10.8a2 2 0 0 1 2 2v8.6a2 2 0 0 1-2 2H4.6a2 2 0 0 1-2-2V5.7a2 2 0 0 1 2-2zM6 7.6 8.4 10 6 12.4M10.6 12.6h3.4",
  globe: "M3 10a7 7 0 1 0 14 0 7 7 0 1 0-14 0zM3 10h14M10 3c2.2 2 3.2 4.4 3.2 7s-1 5-3.2 7c-2.2-2-3.2-4.4-3.2-7s1-5 3.2-7z",
  person: "M7 6.8a3 3 0 1 0 6 0 3 3 0 1 0-6 0zM4 16.6c.5-3 2.8-4.7 6-4.7s5.5 1.7 6 4.7",
  forbid: "M3 10a7 7 0 1 0 14 0 7 7 0 1 0-14 0zM5.1 5.1l9.8 9.8",
  copy: "M7 7V4.6a1.4 1.4 0 0 1 1.4-1.4h7A1.4 1.4 0 0 1 16.8 4.6v7a1.4 1.4 0 0 1-1.4 1.4H13M4.6 7h7A1.4 1.4 0 0 1 13 8.4v7a1.4 1.4 0 0 1-1.4 1.4h-7a1.4 1.4 0 0 1-1.4-1.4v-7A1.4 1.4 0 0 1 4.6 7z",
  clock: "M3 10a7 7 0 1 0 14 0 7 7 0 1 0-14 0zM10 6v4.2l2.7 1.7",
  question: "M3 10a7 7 0 1 0 14 0 7 7 0 1 0-14 0zM8 8.2a2 2 0 1 1 2.9 1.8c-.6.3-.9.7-.9 1.4M10 13.7h.01",
  phone: "M7.4 2.7h5.2a1.8 1.8 0 0 1 1.8 1.8v11a1.8 1.8 0 0 1-1.8 1.8H7.4a1.8 1.8 0 0 1-1.8-1.8v-11a1.8 1.8 0 0 1 1.8-1.8zM9.2 14.6h1.6",
  laptop: "M5.2 4.6h9.6A1.4 1.4 0 0 1 16.2 6v6.4H3.8V6a1.4 1.4 0 0 1 1.4-1.4zM2.2 15.4h15.6",
  list: "M7 5h10M7 10h10M7 15h10M3.4 5h.01M3.4 10h.01M3.4 15h.01",
  shield: "M10 2.8 16 5v4.6c0 3.6-2.4 6.2-6 7.6-3.6-1.4-6-4-6-7.6V5zM7.4 9.9l1.9 1.9 3.4-3.7",
  spark: "M10 3c.8 4.2 2.8 6.2 7 7-4.2.8-6.2 2.8-7 7-.8-4.2-2.8-6.2-7-7 4.2-.8 6.2-2.8 7-7z",
  again: "M15.8 8.2A6.3 6.3 0 1 0 16.2 11.4M16.4 4.2v4.2h-4.2",
  flag: "M5 17.2V3.4M5 4.2h9.6l-2 3.4 2 3.4H5",
  gauge: "M4 15.4a7.2 7.2 0 1 1 12 0M10 11.4l3.1-3.6",
  info: "M3 10a7 7 0 1 0 14 0 7 7 0 1 0-14 0zM10 9.4v4M10 6.7h.01",
  plus: "M10 4.4v11.2M4.4 10h11.2",
  minus: "M4.4 10h11.2",
};
const SOLID = {
  stop: "M7 5.4h6a1.6 1.6 0 0 1 1.6 1.6v6a1.6 1.6 0 0 1-1.6 1.6H7A1.6 1.6 0 0 1 5.4 13V7A1.6 1.6 0 0 1 7 5.4z",
};

function icon(name, size = 20) {
  const solid = name in SOLID;
  return svg("svg", { viewBox: "0 0 20 20", width: size, height: size, class: `icon ${solid ? "solid" : name}`, "aria-hidden": "true" },
    svg("path", { d: solid ? SOLID[name] : ICONS[name] }));
}

/** Fill every element that names an icon in the page. */
for (const e of document.querySelectorAll("[data-icon]")) e.prepend(icon(e.dataset.icon));

// ---------------------------------------------------------------- shortcuts

const KEYS = { ctrl: "Ctrl", alt: "Alt", shift: "Shift", super: "Super", enter: "Enter", space: "Space", tab: "Tab", escape: "Esc", insert: "Insert", pause: "Pause", home: "Home", end: "End", up: "↑" };
/** "super+j" as it is printed on the keys: ["Super", "J"]. */
const keyNames = (shortcut) => shortcut.split("+").filter(Boolean).map((k) => KEYS[k] ?? k.toUpperCase());
const keyCaps = (keys) => keys.filter(Boolean).map((k) => el("kbd", { text: KEYS[k] ?? k.toUpperCase() }));

// ---------------------------------------------------------------- our mark: two arrowheads flying together

const HEAD = "M0 0 12.6 4.7 6.7 6.7 4.7 12.6z";

/** The front one is the person, the one behind it the AI. icons/khubin.svg shows the same. */
function mark(size) {
  return svg("svg", { viewBox: "0 0 24 24", width: size, height: size, class: "mark", "aria-hidden": "true" },
    svg("g", { class: "back" }, svg("path", { d: HEAD, transform: "translate(10.9 10.9) scale(.86)" })),
    svg("g", { class: "front" }, svg("path", { d: HEAD, transform: "translate(1.7 1.7)" })));
}

// ---------------------------------------------------------------- colours

const OWN = { background: "#12151C", text: "#F4F5F7", accent: "#FF7A1A" };

const rgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
const luminance = (c) => c.map((v) => (v /= 255) <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)
  .reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0);

function contrast(a, b) {
  const [x, y] = [luminance(rgb(a)), luminance(rgb(b))].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
}

function mix(a, b, share) {
  const [x, y] = [rgb(a), rgb(b)];
  return "#" + x.map((v, i) => Math.round(v + (y[i] - v) * share).toString(16).padStart(2, "0")).join("");
}

const clearer = (on, ...choices) => choices.reduce((best, c) => (contrast(c, on) > contrast(best, on) ? c : best));

/** The person may choose the colours. Whatever they choose, everything stays readable. */
function coloursOf(theme = {}) {
  const c = { ...OWN };
  for (const k in c) if (/^#[0-9a-f]{6}$/i.test(theme[k] ?? "")) c[k] = theme[k];
  const changed = contrast(c.text, c.background) < 4.5;
  if (changed) c.text = clearer(c.background, "#FFFFFF", "#000000");     // one of these always reaches 4.5
  let quiet = "#9BA3B2";
  if (theme.background || theme.text) {
    for (const share of [0.42, 0.34, 0.26, 0.18, 0.1, 0]) {
      quiet = mix(c.text, c.background, share);
      if (contrast(quiet, c.background) >= 4.6) break;
    }
  }
  const light = luminance(rgb(c.background)) > 0.3;             // green, yellow and red have to be darker on a light bar
  const onAccent = contrast(OWN.background, c.accent) >= 4.5 ? OWN.background : clearer(c.accent, "#FFFFFF", "#000000");
  return { solid: c.background, text: c.text, quiet, accent: c.accent, onAccent, changed, scheme: luminance(rgb(c.background)) > luminance(rgb(c.text)) ? "light" : "dark",
    good: light ? "#1B7F4B" : "#3CCB7F", warn: light ? "#8A5A00" : "#FFC247", bad: light ? "#B3261E" : "#FF7A7A" };
}

function setColours(theme) {
  const c = coloursOf(theme), style = document.documentElement.style;
  const all = { solid: c.solid, text: c.text, quiet: c.quiet, ink: rgb(c.text).join(" "), accent: c.accent,
    "on-accent": c.onAccent, good: c.good, warn: c.warn, bad: c.bad, scheme: c.scheme };
  for (const [name, value] of Object.entries(all)) style.setProperty("--" + name, value);
}

const calm = matchMedia("(prefers-reduced-motion: reduce)");

// ---------------------------------------------------------------- times and the Claude limit

/** A moment the way people write it: only the time when it is today, else the day too. seconds: since 1970. */
function when(seconds) {
  const then = new Date(seconds * 1000), today = then.toDateString() === new Date().toDateString();
  return then.toLocaleString(document.documentElement.lang === "th" ? "th-TH" : "en-GB",
    { ...(today ? {} : { day: "numeric", month: "short" }), hour: "2-digit", minute: "2-digit" });
}

/** How far the download of the speech recognition is, or null when it is here, or put off. */
function speechView(speech) {
  if (speech?.state !== "fetching") return null;
  const share = Math.round(speech.share * 100), bar = el("i");
  bar.style.width = share + "%";
  return el("div.usage", {}, el("div", { text: `${t("speech_coming")} ${share}%` }), el("div.meter", {}, bar));
}

/** How much of the person's Claude limit is used, or null when nobody has told us. */
function usageView(usage) {
  if (typeof usage?.used !== "number") return usage?.warning ? el("div.usage.near", { text: t("limit_near") }) : null;
  const share = Math.round(Math.min(1, Math.max(0, usage.used)) * 100), bar = el("i");
  bar.style.width = share + "%";
  return el(`div.usage${usage.warning ? ".near" : ""}`, {}, el("div", { text: t("usage_used", share) }), el("div.meter", {}, bar),
    usage.resets_at ? el("div", { text: t("usage_resets", when(usage.resets_at)) }) : null);
}
