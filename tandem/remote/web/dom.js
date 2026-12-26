// Small helpers for building the page, its icons and the mark. The icons and the mark are the ones of the bar on the
// desktop: a grid of 20, one line of 1.6 with round ends.

export const $ = (selector, root = document) => root.querySelector(selector);

/** A text that may need several lines. Thai has spaces between phrases, not between words, and reads best when its lines end at
 *  one (.phrases in the style sheet). Only a phrase that may be longer than a line has to be broken between its words: measured,
 *  26 letters without the marks above and below them fit into every place we have, down to the title of a card on a phone. */
export function lay(element, text) {
  element.textContent = text;
  element.classList.toggle("phrases", text.split(/\s+/).every((phrase) => phrase.replace(/\p{M}/gu, "").length <= 26));
}

/** el("button.round", {text, label, on: {click}}, child, ...): text is always text, never markup. `lines` instead of `text`
 *  when it may need more than one. */
export function el(what, props = {}, ...children) {
  const [tag, ...classes] = what.split(".");
  const e = document.createElement(tag || "div");
  if (classes.length) e.className = classes.join(" ");
  for (const [k, v] of Object.entries(props)) {
    if (k === "text") e.textContent = v;
    else if (k === "lines") lay(e, v);
    else if (k === "label") label(e, v);
    else if (k === "on") for (const [name, act] of Object.entries(v)) e.addEventListener(name, act);
    else if (v === true) e.setAttribute(k, "");
    else if (v !== false && v != null) e.setAttribute(k, v);
  }
  e.append(...children.filter((c) => c != null));
  return e;
}

/** What a button without words is called: for screen readers, and as a tooltip where there is a mouse. */
export function label(element, text) {
  element.setAttribute("aria-label", text);
  element.title = text;
}

function svg(tag, props = {}, ...children) {
  const e = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(props)) e.setAttribute(k, v);
  e.append(...children);
  return e;
}

const ROUND = "M3 10a7 7 0 1 0 14 0 7 7 0 1 0-14 0z";
const ICONS = {
  mic: "M10 2.8a2.7 2.7 0 0 1 2.7 2.7v4a2.7 2.7 0 0 1-5.4 0v-4A2.7 2.7 0 0 1 10 2.8zM4.8 9.7a5.2 5.2 0 0 0 10.4 0M10 14.9v2.3",
  micoff: "M12.7 7.6V5.5a2.7 2.7 0 0 0-5.1-1.2M7.3 7.8v1.7a2.7 2.7 0 0 0 4 2.4M4.8 9.7a5.2 5.2 0 0 0 7.8 4.5M15.2 9.7c0 .8-.2 1.6-.5 2.3M10 14.9v2.3M3.6 3.2l12.8 13",
  send: "M10 15.8V4.6M5.2 9.2 10 4.4l4.8 4.8",
  play: "M7.2 5v10l8-5z",
  pause: "M7.4 5.4v9.2M12.6 5.4v9.2",
  again: "M16 9.2A6.2 6.2 0 1 0 15.4 13M16.4 4.8v4.4H12",
  close: "M5.8 5.8l8.4 8.4M14.2 5.8l-8.4 8.4",
  menu: "M10 4.8h.01M10 10h.01M10 15.2h.01",
  check: "M4.6 10.6l3.5 3.5 7.3-7.9",
  alert: "M10 3.6 17.2 16H2.8zM10 8.2v3.3M10 13.6h.01",
  down: "M5.6 8l4.4 4.4L14.4 8",
  power: "M10 2.9v6.2M6.2 5.3a6.3 6.3 0 1 0 7.6 0",
  plane: "M16.8 3.2 8.9 11.1M16.8 3.2l-5 13.4-2.9-5.5-5.5-2.9z",
  trash: "M3.6 5.6h12.8M8 5.6V3.7h4v1.9M5.3 5.6l.8 10.8h7.8l.8-10.8M8.5 8.8v4.4M11.5 8.8v4.4",
  card: "M4.4 4.6h11.2a1.9 1.9 0 0 1 1.9 1.9v7a1.9 1.9 0 0 1-1.9 1.9H4.4a1.9 1.9 0 0 1-1.9-1.9v-7a1.9 1.9 0 0 1 1.9-1.9zM2.5 8.5h15M5.6 12.3h2.8",
  command: "M4.6 3.7h10.8a2 2 0 0 1 2 2v8.6a2 2 0 0 1-2 2H4.6a2 2 0 0 1-2-2V5.7a2 2 0 0 1 2-2zM6 7.6 8.4 10 6 12.4M10.6 12.6h3.4",
  person: "M7 6.8a3 3 0 1 0 6 0 3 3 0 1 0-6 0zM4 16.6c.5-3 2.8-4.7 6-4.7s5.5 1.7 6 4.7",
  copy: "M7 7V4.6a1.4 1.4 0 0 1 1.4-1.4h7A1.4 1.4 0 0 1 16.8 4.6v7a1.4 1.4 0 0 1-1.4 1.4H13M4.6 7h7A1.4 1.4 0 0 1 13 8.4v7a1.4 1.4 0 0 1-1.4 1.4h-7a1.4 1.4 0 0 1-1.4-1.4v-7A1.4 1.4 0 0 1 4.6 7z",
  globe: `${ROUND}M3 10h14M10 3c2.2 2 3.2 4.4 3.2 7s-1 5-3.2 7c-2.2-2-3.2-4.4-3.2-7s1-5 3.2-7z`,
  forbid: `${ROUND}M5.1 5.1l9.8 9.8`,
  clock: `${ROUND}M10 6v4.2l2.7 1.7`,
  question: `${ROUND}M8 8.2a2 2 0 1 1 2.9 1.8c-.6.3-.9.7-.9 1.4M10 13.7h.01`,
  phone: "M7.4 2.7h5.2a1.8 1.8 0 0 1 1.8 1.8v11a1.8 1.8 0 0 1-1.8 1.8H7.4a1.8 1.8 0 0 1-1.8-1.8v-11a1.8 1.8 0 0 1 1.8-1.8zM9.2 14.6h1.6",
  shield: "M10 2.8 16 5v4.6c0 3.6-2.4 6.2-6 7.6-3.6-1.4-6-4-6-7.6V5zM7.4 9.9l1.9 1.9 3.4-3.7",
  lock: "M5.6 9h8.8a1.4 1.4 0 0 1 1.4 1.4v4.8a1.4 1.4 0 0 1-1.4 1.4H5.6a1.4 1.4 0 0 1-1.4-1.4v-4.8A1.4 1.4 0 0 1 5.6 9zM6.8 9V6.4a3.2 3.2 0 0 1 6.4 0V9",
  moon: "M16.2 11.9A6.7 6.7 0 0 1 8.1 3.8a6.7 6.7 0 1 0 8.1 8.1z",
  offline: "M3 3l14 14M10 15.6h.01M7.3 12.8a3.8 3.8 0 0 1 3.4-1.1M4.7 9.9a7.6 7.6 0 0 1 3-1.8M11.6 7.7a7.6 7.6 0 0 1 3.7 2.2M2.3 7a11 11 0 0 1 2.9-2M8.6 4.1A11 11 0 0 1 17.7 7",
  wifi: "M10 15.6h.01M7.3 12.8a3.8 3.8 0 0 1 5.4 0M4.7 9.9a7.5 7.5 0 0 1 10.6 0M2.3 7a11 11 0 0 1 15.4 0",
  fit: "M3.4 7.2V4.8a1.4 1.4 0 0 1 1.4-1.4h2.4M12.8 3.4h2.4a1.4 1.4 0 0 1 1.4 1.4v2.4M16.6 12.8v2.4a1.4 1.4 0 0 1-1.4 1.4h-2.4M7.2 16.6H4.8a1.4 1.4 0 0 1-1.4-1.4v-2.4",
  follow: "M3.4 7V4.8a1.4 1.4 0 0 1 1.4-1.4H7M13 3.4h2.2a1.4 1.4 0 0 1 1.4 1.4V7M16.6 13v2.2a1.4 1.4 0 0 1-1.4 1.4H13M7 16.6H4.8a1.4 1.4 0 0 1-1.4-1.4V13M7.3 7.3l6.3 2.3-3 1-1 3z",
  expand: "M11.8 3.4h4.8v4.8M16.4 3.6l-5 5M8.2 16.6H3.4v-4.8M3.6 16.4l5-5",
  shrink: "M16.4 8.4h-4.8V3.6M11.8 8.2l4.6-4.6M3.6 11.6h4.8v4.8M8.2 11.8l-4.6 4.6",
  turn: "M4.4 6h4.4a1.4 1.4 0 0 1 1.4 1.4v7.8a1.4 1.4 0 0 1-1.4 1.4H4.4A1.4 1.4 0 0 1 3 15.2V7.4A1.4 1.4 0 0 1 4.4 6zM11 3.4a5.2 5.2 0 0 1 5.2 5.2M13.9 7l2.3 2.2L18.3 7",
  speaker: "M3.4 8v4h2.8l3.6 3V5L6.2 8zM12.6 7.6a3.4 3.4 0 0 1 0 4.8M14.8 5.6a6.2 6.2 0 0 1 0 8.8",
  share: "M10 12V3.4M7 6.2l3-3 3 3M6 8.8H5.2a1.4 1.4 0 0 0-1.4 1.4v5a1.4 1.4 0 0 0 1.4 1.4h9.6a1.4 1.4 0 0 0 1.4-1.4v-5a1.4 1.4 0 0 0-1.4-1.4H14",
  keyboard: "M3.6 5.2h12.8a1.4 1.4 0 0 1 1.4 1.4v6.8a1.4 1.4 0 0 1-1.4 1.4H3.6a1.4 1.4 0 0 1-1.4-1.4V6.6a1.4 1.4 0 0 1 1.4-1.4zM5.4 8.4h.01M8.4 8.4h.01M11.5 8.4h.01M14.6 8.4h.01M6.8 11.6h6.4",
};
const SOLID = { stop: "M7 5.4h6a1.6 1.6 0 0 1 1.6 1.6v6a1.6 1.6 0 0 1-1.6 1.6H7A1.6 1.6 0 0 1 5.4 13V7A1.6 1.6 0 0 1 7 5.4z" };

export function icon(name, size = 20) {
  const solid = name in SOLID;
  return svg("svg", { viewBox: "0 0 20 20", width: size, height: size, class: `icon ${solid ? "solid" : name}`, "aria-hidden": "true" },
    svg("path", { d: solid ? SOLID[name] : ICONS[name] }));
}

const HEAD = "M0 0 12.6 4.7 6.7 6.7 4.7 12.6z";

/** Two arrowheads flying together: the front one is the person, the one behind it the AI. Drawn like ui/icons/tandem.svg. */
export function mark(size) {
  return svg("svg", { viewBox: "0 0 24 24", width: size, height: size, class: "mark", "aria-hidden": "true" },
    svg("g", { class: "back" }, svg("path", { d: HEAD, transform: "translate(10.9 10.9) scale(.86)" })),
    svg("g", { class: "front" }, svg("path", { d: HEAD, transform: "translate(1.7 1.7)" })));
}

/** The AI's arrowhead alone. */
export const head = (size) => svg("svg", { viewBox: "0 0 12.6 12.6", width: size, height: size, class: "head", "aria-hidden": "true" },
  svg("path", { d: HEAD }));

/** Show the icon of every element that names one in the page. */
export function fillIcons(root = document) {
  for (const e of root.querySelectorAll("[data-icon]")) e.prepend(icon(e.dataset.icon, Number(e.dataset.size) || 22));
}
