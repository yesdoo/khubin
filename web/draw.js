"use strict";
// Drawings of the AI over the screen: loops, arrows, notes, and the arrowhead that follows its pointer.

const ink = $("#ink"), notes = $("#notes"), marker = $("#marker"), wake = $("#wake path"), tag = $("#tag");
const EDGE = 12;                        // notes keep this far from the sides of the screen
const TAIL = 150;                       // the longest trail behind the arrowhead

let removable = true;                   // not while the AI is at work: its clicks must never find an x to press
let bar = [];                           // where our own bar is, and the sentence below it, so that notes do not hide there
let whole = null;                       // the size of the screen; the page itself learns of a new one only when it is shown again
const wide = () => whole?.w ?? innerWidth, high = () => whole?.h ?? innerHeight;
const drawn = [];                       // {box, parts, button}

// ---------------------------------------------------------------- telling Python

let spots = "", empty = true;

function report() {
  const now = !removable ? [] : drawn.map(({ button }) => {
    const r = button.getBoundingClientRect();
    return { x: r.x - 2, y: r.y - 2, w: r.width + 4, h: r.height + 4 };
  });
  if (JSON.stringify(now) !== spots) {
    spots = JSON.stringify(now);
    T.send("spots", { rects: now });
  }
  const nothing = !drawn.length && !marker.classList.contains("on") && !notes.children.length;
  if (nothing !== empty) {
    empty = nothing;
    T.send("empty", { on: empty });
  }
}

// ---------------------------------------------------------------- loops, arrows, notes

const grow = (r, by) => ({ x: r.x - by, y: r.y - by, w: r.w + 2 * by, h: r.h + 2 * by });
const overlap = (a, b) => Math.max(0, Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x)) * Math.max(0, Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y));

/** The first of the wished places that covers nothing, else one just above or below whatever is in the way, else the one
 *  that covers least. */
function roomFor(size, wishes, clear) {
  let best = null, least = Infinity;
  const aside = wishes.flatMap(([x, y]) => clear.filter((other) => overlap({ x, y, ...size }, other)).flatMap((other) => [[x, other.y + other.h + 6], [x, other.y - size.h - 6]]));
  [...wishes, ...aside].forEach(([x, y], i) => {
    const r = { x: Math.max(EDGE, Math.min(wide() - EDGE - size.w, x)), y: Math.max(EDGE, Math.min(high() - EDGE - size.h, y)), ...size };
    const cost = clear.reduce((sum, other) => sum + overlap(r, other), 0) + (Math.abs(r.x - x) + Math.abs(r.y - y)) * 6 + i;
    if (cost < least) [best, least] = [r, cost];
  });
  return best;
}

function around(box, { w, h }) {
  const [cx, cy] = [box.x + box.w / 2 - w / 2, box.y + box.h / 2 - h / 2], [right, bottom] = [box.x + box.w, box.y + box.h];
  const beside = [[right, cy], [box.x - w, cy]], over = [[cx, bottom], [cx, box.y - h]];
  // What is wide and low is a row of a table or a line of a menu: above and below it are its neighbours, which one wants to read.
  // When several are marked, their notes stand below each other at the side.
  const step = h + 6, stack = [1, -1, 2, -2, 3, -3].map((n) => [right, cy + n * step]);
  const first = box.w > 5 * box.h ? [...beside, ...stack, ...over] : [...over, ...beside];
  return [...first, [right - 20, bottom], [box.x - w + 20, bottom], [right - 20, box.y - h], [box.x - w + 20, box.y - h]];
}

/** Draw lines one after the other, together in `ms`. */
function pen(paths, ms) {
  const g = svg("g");
  ink.append(g);
  const lines = paths.map((d) => ["edge", "line"].map((c) => svg("path", { class: c, d })));
  g.append(...lines.map(([edge]) => edge), ...lines.map(([, line]) => line));
  if (calm.matches) return g;
  const lengths = lines.map(([, line]) => line.getTotalLength()), all = lengths.reduce((a, b) => a + b, 0) || 1;
  let before = 0;
  lines.forEach((pair, i) => {
    const L = lengths[i] + 1, [delay, duration] = [(ms * before) / all, (ms * lengths[i]) / all];
    before += lengths[i];
    for (const p of pair) {
      p.style.strokeDasharray = `${L} ${L}`;
      p.animate([{ strokeDashoffset: L }, { strokeDashoffset: 0 }], { delay, duration, easing: i ? "linear" : "cubic-bezier(.45,.1,.4,1)", fill: "backwards" })
        .finished.then(() => { p.style.strokeDasharray = ""; }, () => {});
    }
  });
  return g;
}

function noteWith(text, delay) {
  const note = el("div.note", { text });
  notes.append(note);
  if (!calm.matches) note.animate([{ opacity: 0, transform: "scale(.94)" }, { opacity: 1, transform: "none" }], { delay, duration: 140, easing: "cubic-bezier(.2,.8,.3,1)", fill: "backwards" });
  return { note, size: { w: note.offsetWidth, h: note.offsetHeight } };
}

function put(e, r) {
  e.style.left = Math.round(r.x) + "px";
  e.style.top = Math.round(r.y) + "px";
}

function add(op, mouse) {
  const parts = [], clear = [...bar, ...drawn.flatMap((d) => d.boxes), ...mouse], boxes = [];
  let corner;                                               // where the small x goes
  const label = String(op.label ?? "").trim();
  const beside = (box, gap, wishes) => {                    // a note next to what it is about
    if (!label) return;
    const { note, size } = noteWith(label, 200), at = roomFor(size, wishes ?? around(grow(box, gap), size), [...clear, box]);
    put(note, at);
    parts.push(note);
    boxes.push(at);
    corner = { x: at.x + at.w - 4, y: at.y + 4 };
  };
  if (op.op === "circle") {
    const [rx, ry] = [Math.max(14, op.r), Math.max(14, op.ry ?? op.r)], box = { x: op.x - rx, y: op.y - ry, w: 2 * rx, h: 2 * ry };
    parts.push(pen(loopAround(op.x, op.y, rx, ry), 300));
    boxes.push(box);
    corner = { x: op.x + rx * 0.8, y: op.y - ry * 0.8 };
    beside(box, 12);
  } else if (op.op === "box") {
    const box = grow({ x: op.x, y: op.y, w: op.w, h: op.h }, Math.max(2, Math.min(5, op.h / 8)));
    const frame = pen(boxAround(box.x, box.y, box.w, box.h), 300);
    frame.classList.toggle("fine", op.h < 26);                                     // a row of a table: the usual line would lie on the letters of its neighbours
    parts.push(frame);
    boxes.push(box);
    corner = { x: box.x + box.w, y: box.y };
    beside(box, 10);
  } else if (op.op === "arrow") {
    const [dx, dy] = [op.x - op.x2, op.y - op.y2], long = Math.hypot(dx, dy) || 1;
    parts.push(pen(arrowTo(op.x, op.y, op.x2, op.y2), 300));
    boxes.push({ x: Math.min(op.x, op.x2), y: Math.min(op.y, op.y2), w: Math.abs(dx), h: Math.abs(dy) });
    corner = { x: op.x + (dx / long) * 12, y: op.y + (dy / long) * 12 };
    if (label) {                                            // the note sits where the arrow begins
      const { note, size } = noteWith(label, 0);
      const out = Math.min(size.w / 2 / Math.max(0.001, Math.abs(dx / long)), size.h / 2 / Math.max(0.001, Math.abs(dy / long))) + 8;
      const at = roomFor(size, [[op.x + (dx / long) * out - size.w / 2, op.y + (dy / long) * out - size.h / 2]], []);
      put(note, at);
      parts.push(note);
      boxes.push(at);
      corner = { x: at.x + at.w - 4, y: at.y + 4 };
    }
  } else if (op.op === "text") {
    if (!label) return;
    const { note, size } = noteWith(label, 0), step = size.h + 8;
    const at = roomFor(size, [[op.x, op.y], [op.x, op.y + step], [op.x, op.y - step], [op.x + size.w + 8, op.y], [op.x - size.w - 8, op.y]], clear);
    put(note, at);
    parts.push(note);
    boxes.push(at);
    corner = { x: at.x + at.w - 4, y: at.y + 4 };
  } else if (op.op === "draw") {
    const k = op.scale || 1, probe = svg("path", { d: op.path });
    ink.append(probe);
    const [b, long] = [probe.getBBox(), probe.getTotalLength() * k], end = probe.getPointAtLength(1e9);
    probe.remove();
    if (!long) return;                                      // not a path: nothing to show
    const g = pen([op.path], Math.min(900, Math.max(300, long / 2.5)));
    g.setAttribute("transform", `scale(${k})`);
    for (const p of g.children) p.style.strokeWidth = `${(p.classList.contains("edge") ? 7 : 4) / k}px`;
    const box = grow({ x: b.x * k, y: b.y * k, w: b.width * k, h: b.height * k }, 5);
    parts.push(g);
    boxes.push(box);
    corner = { x: end.x * k + 14, y: end.y * k - 8 };        // where the pen was lifted
    beside(box, 10);
  } else {
    throw new Error(`nobody knows how to draw ${op.op}`);
  }
  const button = el("button.off-button", { type: "button", tip: t("remove_note") }, icon("close"));
  put(button, { x: Math.max(2, Math.min(wide() - 24, corner.x - 11)), y: Math.max(2, Math.min(high() - 25, corner.y - 11)) });
  notes.append(button);
  parts.push(button);
  const item = { boxes, parts, button };
  button.addEventListener("click", () => {
    drawn.splice(drawn.indexOf(item), 1);
    vanish(parts);
  });
  drawn.push(item);
}

function vanish(parts) {
  for (const p of parts) p.classList.add("leaving");
  setTimeout(() => {
    for (const p of parts) p.remove();
    report();
  }, calm.matches ? 0 : 130);
  report();
}

T.on("mark", ({ ops, mouse }) => {
  const arrow = mouse ? [{ x: mouse.x - 2, y: mouse.y - 2, w: 20, h: 26 }] : [];       // a note under the pointer cannot be read
  for (const op of ops) add(op, arrow);
  report();
});
T.on("unmark", () => vanish(drawn.splice(0).flatMap((d) => d.parts)));
T.on("avoid", ({ rects }) => { bar = rects; });
T.on("size", (size) => { whole = size; });

// ---------------------------------------------------------------- the arrowhead that follows the pointer

marker.append(svg("svg", { viewBox: "-6 -6 28 28", width: 34, height: 34 }, ...["edge", "rim", "head"].map((c) => svg("path", { class: c, d: HEAD }))));

const at = { x: 0, y: 0 }, to = { x: 0, y: 0 };             // where the arrowhead is, and where the pointer is
let goal = null, path = [], frame = 0, before = 0, tagLater = 0;

/** One picture of the flight. Runs only while something moves. */
function fly(now) {
  const passed = Math.min(40, now - before || 16);
  before = now;
  const pull = calm.matches ? 1 : 1 - Math.exp(-passed / 26);
  at.x += (to.x - at.x) * pull;
  at.y += (to.y - at.y) * pull;
  const still = Math.hypot(to.x - at.x, to.y - at.y) < 0.4;
  if (still) Object.assign(at, to);
  marker.style.transform = `translate(${n1(at.x)}px, ${n1(at.y)}px)`;
  path.unshift([at.x + 14, at.y + 14, now]);
  path = path.filter(([, , when]) => now - when < 130);
  const tail = shorten(path, TAIL), long = path.length > 1 ? Math.hypot(tail[0][0] - tail.at(-1)[0], tail[0][1] - tail.at(-1)[1]) : 0;
  wake.setAttribute("d", long > 8 && !calm.matches ? comet(tail) : "");
  if (still && long < 1) {
    frame = 0;
    path = [];
    wake.setAttribute("d", "");
    if (goal) arrive();
    return;
  }
  if (goal && Math.hypot(goal.x - to.x, goal.y - to.y) < 2) arrive();
  frame = requestAnimationFrame(fly);
}

/** The first part of a way, at most this long. */
function shorten(points, most) {
  for (let i = 1, sum = 0; i < points.length; i++) {
    const [a, b] = [points[i - 1], points[i]], step = Math.hypot(b[0] - a[0], b[1] - a[1]), share = (most - sum) / step;
    if (share <= 1) return [...points.slice(0, i), [a[0] + (b[0] - a[0]) * share, a[1] + (b[1] - a[1]) * share]];
    sum += step;
  }
  return points;
}

/** The trail: a wedge from the arrowhead back along its way. */
function comet(points) {
  const sides = [[], []];
  points.forEach(([x, y], i) => {
    const [a, b] = [points[Math.max(0, i - 1)], points[Math.min(points.length - 1, i + 1)]];
    const [dx, dy] = [b[0] - a[0], b[1] - a[1]], long = Math.hypot(dx, dy) || 1, half = 5 * (1 - i / (points.length - 1));
    sides[0].push(`${n1(x - (dy / long) * half)} ${n1(y + (dx / long) * half)}`);
    sides[1].unshift(`${n1(x + (dy / long) * half)} ${n1(y - (dx / long) * half)}`);
  });
  return `M${sides[0].join("L")}L${sides[1].join("L")}Z`;
}

function arrive() {
  if (Math.hypot(goal.x - to.x, goal.y - to.y) >= 2) return;           // the pointer is not there yet
  const { x, y, kind, label } = goal;
  goal = null;
  if (kind === "click") {
    const ring = el("div.ripple");
    put(ring, { x, y });
    notes.append(ring);
    fade(ring, [{ transform: "scale(.25)", opacity: 1 }, { transform: "scale(1)", opacity: 0 }], 280);
  } else if (kind === "scroll" || kind === "type") {
    const d = kind === "scroll" ? "M5 8l5-5 5 5M5 18l5 5 5-5" : "M10 3v20M6.5 3h7M6.5 23h7";
    const deed = el("div.deed", {}, svg("svg", { viewBox: "0 0 20 26", width: 20, height: 26 }, svg("path", { class: "edge", d }), svg("path", { d })));
    put(deed, { x, y });
    notes.append(deed);
    fade(deed, [{ opacity: 1 }, { opacity: 1, offset: 0.7 }, { opacity: 0 }], 420);
  } else if (kind === "move" && label) {                                // it points at something: say what that is
    tag.textContent = label;
    put(tag, roomFor({ w: tag.offsetWidth, h: tag.offsetHeight }, [[x + 40, y + 10], [x - tag.offsetWidth - 12, y + 10], [x + 12, y - tag.offsetHeight - 10]], bar));
    tag.classList.add("on");
    clearTimeout(tagLater);
    tagLater = setTimeout(() => tag.classList.remove("on"), 2500);
  }
}

function fade(e, how, ms) {
  e.animate(how, { duration: ms, easing: "ease-out", fill: "forwards" }).finished.then(() => { e.remove(); report(); });
}

const wakeUp = () => { frame ||= requestAnimationFrame((now) => { before = 0; fly(now); }); };

/** The AI is about to do something there. */
T.on("pointer", (p) => {
  goal = p;
  tag.classList.remove("on");
  if (!marker.classList.contains("on")) {
    path = [];
    marker.classList.add("on");
    at.x = NaN;                                                         // set by the first place we hear of
  }
  report();
});

/** Where the real pointer is now. */
T.on("at", ({ x, y }) => {
  Object.assign(to, { x, y });
  if (Number.isNaN(at.x)) {
    Object.assign(at, to);
    marker.style.transform = `translate(${x}px, ${y}px)`;
  }
  wakeUp();
});

T.on("mode", (mode) => {
  removable = mode.removable;
  document.body.classList.toggle("removable", removable);
  if (!mode.moving) {
    goal = null;
    marker.classList.remove("on");
    tag.classList.remove("on");
  }
  report();
});

/** Windows: the glass itself never takes the mouse. A window of its own lies over the small x's and says what happens there. */
const isAt = (e, x, y) => { const r = e.getBoundingClientRect(); return x >= r.left - 2 && x < r.right + 2 && y >= r.top - 2 && y < r.bottom + 2; };
T.on("press", ({ x, y }) => { if (removable) drawn.findLast(({ button }) => isAt(button, x, y))?.button.click(); });
T.on("mouse", ({ x = -1, y = -1 }) => { for (const { button } of drawn) button.classList.toggle("over", isAt(button, x, y)); });

T.on("words", ({ words, language }) => setWords(words, language));
T.on("colours", (theme) => setColours(theme));
fonts.then(() => T.send("ready"));
