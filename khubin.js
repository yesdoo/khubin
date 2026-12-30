"use strict";
// The page can be read, and every file downloaded, without this script. It adds the steps after the click, the button of the film, and Khubin itself, which flies beside the visitor's mouse
// and does on this page what they ask. There is no AI in it: it looks for words. What it says stands in the page (#words), what people may type, in both languages, below in MEANS.
{

const root = document.documentElement;
const $ = (s, from = document) => from.querySelector(s), $$ = (s, from = document) => [...from.querySelectorAll(s)];
const wait = (ms) => new Promise((go) => setTimeout(go, ms));
const clamp = (low, v, high) => Math.max(low, Math.min(high, v));
const calm = matchMedia("(prefers-reduced-motion: reduce)"), wide = matchMedia("(min-width: 66em)"), fine = matchMedia("(pointer: fine)"), hovers = matchMedia("(hover: hover)");
const words = JSON.parse($("#words").textContent);
const make = (name, set = {}, ...inside) => {
  const e = Object.assign(document.createElement(name), set);
  e.append(...inside);
  return e;
};

/** For a screen reader. The same words a second time are only heard if they were gone in between. */
let heard = 0;
function aloud(text) {
  clearTimeout(heard);
  $("#said").textContent = "";
  heard = setTimeout(() => { $("#said").textContent = text; }, 60);
}

/** Thai has spaces only where a phrase ends, and only there may a line end: a browser would also end it in the middle of a word. */
const inPhrases = (text) => text.split(/([ \n]+)/).filter(Boolean).map((part) => (/[ก-๙]/.test(part) ? make("i", { textContent: part }) : part));

// Many people press everything twice. The second time counts for nothing, wherever it lands by then. A computer counts the clicks, a phone calls every tap the first: there the place tells.
let pressed = { at: -1e4 };
for (const kind of ["mousedown", "click"]) addEventListener(kind, (e) => {
  const passed = performance.now() - pressed.at, again = e.detail > 1 ? passed < 1000 : e.detail && passed < 600 && Math.hypot(e.clientX - pressed.x, e.clientY - pressed.y) < 16;
  if (again) { e.preventDefault(); e.stopImmediatePropagation(); }
  else if (kind === "click" && e.detail && e.target.closest("a, button, summary, .film > div")) pressed = { at: performance.now(), x: e.clientX, y: e.clientY };
}, true);

// ---------------------------------------------------------------- the film

// For those without scripts it is an ordinary film with buttons. Here it takes the place of the picture and plays by itself, without a sound.
const screen = $(".film > div"), reel = $("#reel"), get = $("#get"), film = make("template", { innerHTML: $("noscript", screen).textContent }).content.firstElementChild;
film.removeAttribute("poster");
film.controls = false;
for (const s of $$("source[media]", film)) if (!matchMedia(s.media).matches) s.remove();          // Chrome and Firefox before 120 do not look at media here
screen.append(film);
let wanted = !calm.matches, inSight = false;            // whether it should run while it is in sight, and whether it is

const label = () => {
  reel.textContent = film.paused ? reel.dataset.play : reel.dataset.pause;
  screen.classList.toggle("stopped", film.paused && !wanted);          // not when it only rests out of sight
};
/** They see no film: then the picture of how it ends. */
function still() {
  wanted = false;
  film.pause();
  screen.classList.add("still");
  label();
}
function run() {
  screen.classList.remove("still");
  if (inSight) film.play().catch((e) => { if (e.name === "NotAllowedError") still(); });          // a phone that saves power
  label();
}
if (!wanted) still();
for (const e of ["play", "pause"]) film.addEventListener(e, label);
reel.addEventListener("click", () => {
  wanted = film.paused;
  if (wanted) run(); else film.pause();
  if (wanted && !inSight) goTo(scrollY + screen.getBoundingClientRect().top - 12);          // the button can be seen when the film no longer is
});
screen.addEventListener("click", () => {
  reel.click();
  const r = screen.getBoundingClientRect(), below = r.bottom - innerHeight + 12;
  if (film.paused && !wide.matches && below > 0) goTo(scrollY + Math.min(below, r.top - 12));          // on a phone only a strip of it may be in sight, and not the sign that it can go on
});
const covered = () => wide.matches && get.dataset.done;                 // by the steps after the download
new IntersectionObserver(([seen]) => {
  inSight = seen.isIntersecting;
  if (!inSight) film.pause(); else if (wanted && !covered()) run();
}).observe(screen);

// ---------------------------------------------------------------- the download and what comes after it

document.addEventListener("click", (e) => {             // the browser fetches the file, and the block turns into the steps for that system
  const a = e.target.closest("a[data-for]");
  if (!a || e.ctrlKey || e.metaKey || e.shiftKey) return;
  const next = $(`.next[data-for~="${a.dataset.for}"]`, get);
  close();
  get.dataset.done = a.dataset.for;
  if (covered()) film.pause();
  next.focus({ preventScroll: true });
  aloud($("h2", next).textContent);
  const r = get.getBoundingClientRect(), below = r.bottom - innerHeight + 16;
  if (r.top < 0) goTo(scrollY + r.top - 12); else if (below > 0) goTo(scrollY + Math.min(below, r.top - 12));
  if (e.detail && mouse) point($("li", next));
});
function takeBack() {
  if (!get.dataset.done) return;
  delete get.dataset.done;
  if (wanted) run();
}
/** What one presses to get it: the one button for this computer, the one that sends the link, or the list. */
const button = () => (root.dataset.os === "phone" ? $(".send button") : $(`.files a[data-for="${root.dataset.os}"]`) ?? $(".files"));
for (const b of $$(".next button")) b.addEventListener("click", () => {
  close();
  takeBack();
  button().focus({ preventScroll: true });
});
navigator.userAgentData?.getHighEntropyValues?.(["architecture"]).then(({ architecture }) => {          // only Chrome and Edge say it
  if (root.dataset.os === "mac" && architecture === "x86") $('.files li[data-for="mac"] p').replaceChildren(...inPhrases(words.old));
}, () => {});

/** The old way to copy, for browsers inside other apps, which allow neither the new one nor sharing. */
function oldCopy(text) {
  const e = make("textarea", { value: text, readOnly: true }), had = document.activeElement;
  Object.assign(e.style, { position: "fixed", top: 0, opacity: 0 });
  document.body.append(e);
  e.select();
  const ok = document.execCommand("copy");
  e.replaceWith();
  had?.focus({ preventScroll: true });
  return ok;
}
if (/\bLine\//.test(navigator.userAgent)) $(".send .sent").replaceChildren(...inPhrases(words.line));          // the same chat is on their computer, and in it the link
for (const b of $$(".share")) b.addEventListener("click", async () => {
  const url = location.origin + location.pathname, said = $(".sent", b.parentElement), typed = $(".send .typed");
  const tell = (text) => {
    said.replaceChildren(...inPhrases(text), ...(b.closest(".send") ? [] : [" ", typed.cloneNode(true)]));          // in the first block the address stands below
    close();
    state("done");
    openBar();
    say(text.replace(/,$/, ""));
  };
  try {
    if (!navigator.share) throw new Error("there is no way to share");
    await navigator.share({ title: document.title, url });
    tell(words.sent);
  } catch (e) {
    if (e.name === "AbortError") return;                // they closed the sheet
    try { await navigator.clipboard.writeText(url); tell(words.copied); } catch { tell(oldCopy(url) ? words.copied : words.write); }
  }
});

// ---------------------------------------------------------------- the arrowhead: out of the mark, beside the mouse, away on an errand

const svg = (name, set, ...inside) => {
  const e = document.createElementNS("http://www.w3.org/2000/svg", name);
  for (const k in set) e.setAttribute(k, set[k]);
  e.append(...inside);
  return e;
};
const arrow = () => svg("svg", { class: "arrow", viewBox: "-6 -6 28 28", width: 34, height: 34 }, ...["edge", "rim", "tip"].map((c) => svg("path", { class: c, d: "M0 0 12.6 4.7 6.7 6.7 4.7 12.6z" })));

// The same drawing as in the program: 34 px, its tip 15 px right of and 16 px below the pointer. That is how the two stand in our mark.
const TIP = { x: 15.3, y: 16.3 };
const mate = make("div", { id: "mate" }, arrow(), make("span", { textContent: words.name }));
const air = make("div", { id: "air" }, mate), sky = make("div", { id: "sky" });                             // air: in the window. sky: on the page, and scrolls with it
for (const e of [air, sky]) {
  e.setAttribute("aria-hidden", "true");
  document.body.append(e);
}

let mode = "home";                                      // home: it is part of the mark. beside: it follows the mouse. errand: it is on its way for them. there: it stands at what it has shown
let x = 0, y = 0;                                       // the pointer to which it belongs
let mouse = null, resting = false;                      // resting: they have told it to stop, so it stays in the mark until it is asked again
let step = null, roll = null, bound = 0;                // step: how it moves in the next picture. roll: how the page scrolls, and bound: to where
let frame = 0, before = 0, was = null, inked = 0;       // inked: how long the stroke behind it stays, in ms
let tired = 0, met = false;                             // tired: the timer after which it fades while the mouse rests. met: they have seen its name

const seat = () => { const r = $(".mark").getBoundingClientRect(); return { x: r.left, y: r.top - 1 }; };
const seated = () => seat().y > -30;
const ahead = () => (roll ? bound - scrollY : 0);       // how far the page has yet to scroll: it flies to where things will stand when that is over

function become(name) {
  mode = name;
  clearTimeout(tired);
  mate.classList.remove("faint");
  mate.classList.toggle("on", name !== "home");
  root.classList.toggle("out", name !== "home");
  if (name !== "beside") mate.classList.remove("named");
}

/** One picture. Runs only while something moves. */
function tick(now) {
  const passed = before ? Math.min(40, now - before) : 16;
  let moving = Boolean(roll || step);
  before = now;
  roll?.(now);
  if (step) step(now);
  else if (mode === "beside") {
    const pull = 1 - Math.exp(-passed / 60);
    x += (mouse.x - x) * pull;
    y += (mouse.y - y) * pull;
    if (Math.hypot(mouse.x - x, mouse.y - y) > 0.3) moving = true; else ({ x, y } = mouse);
  }
  mate.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px)`;
  mate.classList.toggle("on-orange", onOrange(x + 21, y + 22));
  const here = { x, y: y + scrollY };                   // the stroke lies on the page, not on the glass: it stays where it was drawn when the page scrolls
  if (!was || !inked) was = here;
  else if (Math.hypot(here.x - was.x, here.y - was.y) > 9) { stroke(was, here); was = here; }
  frame = moving || step ? requestAnimationFrame(tick) : 0;
  if (!frame && mode === "beside") {                    // it lies on nobody's words: when the mouse rests, it goes, and comes back with the next move
    clearTimeout(tired);
    tired = setTimeout(() => mate.classList.add("faint"), 2200);
  }
}
const wake = () => { if (!frame) { before = 0; frame = requestAnimationFrame(tick); } };

/** On the orange blocks it draws in white, as its ring does: orange on orange cannot be seen, and wipes the words away. */
const blocks = $$(".get, .again"), onOrange = (px, py) => blocks.some((e) => { const r = e.getBoundingClientRect(); return px > r.left && px < r.right && py > r.top && py < r.bottom; });

/** One piece of the stroke it leaves behind, like the two trails in the sky of the film: thick where it is, and thinner until nothing is left. */
function stroke(a, b, { dx = 21, dy = 22, whose = "", ms = inked, thick = 1 } = {}) {
  const [w, h] = [b.x - a.x, b.y - a.y], piece = make("div", { className: `ink ${whose}${onOrange(a.x + dx, a.y + dy - scrollY) ? " white" : ""}` });
  const lies = `translate(${a.x + dx}px, ${a.y + dy}px) rotate(${Math.atan2(h, w)}rad) scale(${Math.hypot(w, h) + 1}, `;
  sky.prepend(piece);
  piece.animate([{ transform: `${lies}${thick})` }, { transform: lies + "0)" }], ms).finished.then(() => piece.remove(), () => {});
}

const ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - (2 - 2 * t) ** 3 / 2);
const howLong = (to) => clamp(420, 300 + Math.hypot(to.x - x, to.y - y) * 0.5, 900);

/** Fly to a place that may itself be moving, in an arc, always over the top. stays: how long the stroke behind it can be seen. */
const fly = (goal, ms = howLong(goal()), stays = 1000) => new Promise((landed) => {
  const from = { x, y }, begun = performance.now();
  [inked, was] = [stays, null];
  step = (now) => {
    const t = clamp(0, (now - begun) / ms, 1), e = ease(t), to = goal(), [dx, dy] = [to.x - from.x, to.y - from.y];
    const lift = 0.62 * e * (1 - e) * (dx < 0 ? -1 : 1);
    x = from.x + dx * e + dy * lift;
    y = from.y + dy * e - dx * lift;
    if (t === 1) { step = null; inked = 0; landed(); }
  };
  wake();
});

/** Scroll there, unless they do it themselves meanwhile. Tells how long it takes. */
function goTo(top) {
  const from = scrollY, begun = performance.now();
  bound = clamp(0, top, root.scrollHeight - innerHeight);
  const way = bound - from, ms = clamp(320, 260 + Math.abs(way) * 0.4, 850);
  if (calm.matches || Math.abs(way) < 2) { scrollTo(0, bound); return 0; }
  roll = (now) => {
    const t = clamp(0, (now - begun) / ms, 1);
    scrollTo(0, from + way * ease(t));
    if (t === 1) roll = null;
  };
  wake();
  return ms;
}
/** They scroll themselves: it lets go. A second Enter or the first letter of the next question is no wish to scroll. */
const letGo = () => { roll = null; if (diving) close(); };
for (const e of ["wheel", "touchmove"]) addEventListener(e, letGo, { passive: true });
addEventListener("keydown", (e) => { if (/^(Arrow(Up|Down)|Page(Up|Down)|Tab)$/.test(e.key) || (/^(Home|End| )$/.test(e.key) && e.target !== field)) letGo(); });
addEventListener("pointerdown", (e) => { if (e.target === root) letGo(); });          // the scrollbar

function beside() {
  become("beside");
  if (!met) {                                           // once it says who it is
    met = true;
    mate.classList.add("named");
    setTimeout(() => mate.classList.remove("named"), 1800);
  }
  wake();
}
/** The answer lies where the mouse is, so it waits with coming back until the mouse moves. */
function standThere() {
  if (!mouse || resting) return backToThem();
  become("there");
  tired = setTimeout(() => mate.classList.add("faint"), 4000);
}
async function backToThem() {
  if (mouse && !resting) {
    become("errand");
    await fly(() => mouse, 560, 420);
    beside();
  } else {
    if (seated()) await fly(seat, undefined, 420); else step = null;
    become("home");
  }
}

if (!calm.matches) {
  const since = performance.now();
  addEventListener("pointermove", (e) => {
    if (e.pointerType !== "mouse") return;
    mouse = { x: e.clientX, y: e.clientY };
    if (mode === "beside") {
      clearTimeout(tired);
      mate.classList.remove("faint");
      wake();
    } else if (mode === "there") backToThem();
    else if (mode === "home" && !resting && performance.now() - since > 300) {
      ({ x, y } = seated() ? seat() : { x: mouse.x + 60, y: innerHeight + 20 });
      become("errand");
      fly(() => mouse, 780).then(beside);
    }
  }, { passive: true });
  root.addEventListener("mouseleave", () => {
    if (mode !== "beside") return;
    become("errand");
    mouse = null;
    backToThem();
  });
}

/** Show something without a ring: fly there, and stay until the mouse moves. */
async function point(at) {
  const me = ++turn;
  become("errand");
  await fly(() => { const r = at.getBoundingClientRect(); const s = getComputedStyle(at); return { x: r.left + Math.min(26, parseFloat(s.paddingLeft) - 19) - TIP.x, y: r.top + parseFloat(s.paddingTop) + 6 - TIP.y - ahead() }; });
  await wait(1400);
  if (me === turn) standThere();
}

// ---------------------------------------------------------------- what it draws: a ring, as in the program, in one stroke, not quite straight, closed with a little too much. Or a line below the words

const P = 9;                                            // room for the thickness of the stroke
/** What it draws around or below, in the window. */
function boxOf(at, below) {
  const r = at.getBoundingClientRect(), text = getComputedStyle(at).display === "inline", by = text ? 3 : r.width > innerWidth - 20 ? -9 : 7;          // what is as wide as the window is ringed inside
  if (below) return { x: r.left, y: r.bottom + 1, w: Math.min(r.width, innerWidth - 2 * r.left), h: 6 };
  const [top, bottom] = text ? [r.height * 0.11, r.height * 0.09] : [0, 0];                 // the line of a letter is higher than its ink
  return { x: r.left - by, y: r.top + top - by, w: r.width + 2 * by, h: r.height - top - bottom + 2 * by };
}
/** Where the pointer has to be for the tip of the arrowhead to begin. */
const beginOf = (at, below) => { const b = boxOf(at, below); return { x: b.x + (below ? 0 : 18) - TIP.x, y: b.y - TIP.y - ahead() }; };

/** Strips, each a pane before the same drawing. A pane slides open while the drawing stands still: nothing is painted anew. */
function draws(at, below) {
  const box = boxOf(at, below), r = Math.min(13, box.w / 3, box.h / 3), [W, H] = [box.w + 2 * P, box.h + 2 * P];
  let seed = Math.round(box.w * 31 + box.h * 17) || 1;
  const random = () => (seed = (seed * 48271) % 2147483647) / 2147483647, bow = (size) => (random() - 0.5) * Math.min(6, size * 0.03);
  const [l, t, R, B, mx, my] = [P, P, W - P, H - P, W / 2, H / 2];
  // left, top, width and height of the strip, the way the pen goes in it, and what is drawn
  let strips = [[0, 0, W, H, 1, 0, `M${l} ${t + 4}Q${l + box.w * 0.3} ${t - 2} ${l + box.w * 0.62} ${t + 2}T${R} ${t}`]];
  if (!below) {
    const main = `M${l + r * 1.4} ${t - 1.5}Q${mx} ${t + bow(W)} ${R - r} ${t + 1}Q${R} ${t + 0.5} ${R + 0.5} ${t + r}Q${R + bow(H)} ${my} ${R} ${B - r}Q${R} ${B} ${R - r} ${B}`
      + `Q${mx} ${B + bow(W)} ${l + r} ${B + 0.5}Q${l} ${B} ${l} ${B - r}Q${l + bow(H)} ${my} ${l - 0.5} ${t + r}`;
    const end = `M${l - 0.4} ${t + r + 6}L${l - 0.5} ${t + r}Q${l} ${t + 1.5} ${l + r} ${t + 1}L${l + r + Math.min(20, box.w / 4)} ${t + 2}`;
    const c = P + r + 4, from = l + r * 1.4 - 5;
    strips = [[from, 0, W - from, c, 1, 0, main], [W - c, c, c, H - 2 * c, 0, 1, main], [0, H - c, W, c, -1, 0, main], [0, c, c, H - 2 * c, 0, -1, main], [0, 0, l + r + 28, c, 1, 0, end]];
  }
  const ring = make("div", { className: at.closest(".get, .again") ? "ring on-orange" : "ring" });
  const put = (e, left, top, w, h) => Object.assign(e.style, { left: `${left}px`, top: `${top}px`, width: `${w}px`, height: `${h}px` });
  strips = strips.map(([left, top, w, h, dx, dy, d]) => {
    const drawing = svg("svg", { width: W, height: H }, ...["white", "line"].map((c) => svg("path", { class: c, d })));
    const slide = make("div", {}, drawing), pane = make("div", {}, slide), along = (q, way) => (way > 0 ? q : 1 - q);
    put(pane, left, top, w, h);
    put(slide, 0, 0, w, h);
    put(drawing, -left, -top, W, H);
    ring.append(pane);
    return {
      long: dx ? w : h,
      open(q) {
        const [sx, sy] = [dx * (1 - q) * w, dy * (1 - q) * h];
        slide.style.transform = `translate(${-sx}px, ${-sy}px)`;
        drawing.style.transform = `translate(${sx}px, ${sy}px)`;
      },
      pen: (q) => ({ x: left + (dx ? along(q, dx) * w : w / 2 + (left ? 4 : -4)), y: top + (dy ? along(q, dy) * h : below ? P + 1 : h / 2 + (top ? 4 : -4)) }),
    };
  });
  const all = strips.reduce((sum, s) => sum + s.long, 0);
  put(ring, box.x - P + scrollX, box.y - P + scrollY, W, H);
  sky.append(ring);
  return {
    all,
    box() { const r = ring.getBoundingClientRect(); return { x: r.left + P, y: r.top + P, w: box.w, h: box.h }; },
    /** Drawn this far, from 0 to 1. Tells where the pointer is while the tip of the arrowhead is the pen. */
    draw(share) {
      let left = share * all, tip = null;
      for (const s of strips) {
        const q = clamp(0, left / s.long, 1);
        s.open(q);
        if (q > 0 || !tip) tip = s.pen(q);
        left -= s.long;
      }
      const r = ring.getBoundingClientRect();
      return { x: r.left + tip.x - TIP.x, y: r.top + tip.y - TIP.y };
    },
  };
}
let drawing = null;                                     // the step while a ring is being drawn
const drawWithIt = (ring) => new Promise((drawn) => {
  const ms = clamp(380, ring.all * 0.3, 680), begun = performance.now();
  ring.draw(0);
  step = drawing = (now) => {
    const t = clamp(0, (now - begun) / ms, 1);
    ({ x, y } = ring.draw(1 - (1 - t) ** 1.7));
    if (t === 1) { step = null; drawn(); }
  };
  wake();
});

/** A word that sits on the line of the ring, at its upper right. */
function writeOn(ring, text) {
  const tag = make("div", { className: "tag away", textContent: text }), box = ring.box();
  sky.append(tag);
  const [w, h] = [tag.offsetWidth, tag.offsetHeight], top = box.y - h / 2 > 6 ? box.y - h / 2 : box.y + box.h - h / 2;
  Object.assign(tag.style, { left: `${box.x + box.w - w - 18 + scrollX}px`, top: `${top + scrollY}px` });
  tag.offsetWidth;                                      // so that it is seen to come
  tag.classList.remove("away");
}
function wipe() {
  for (const e of [...sky.children]) {
    if (e.classList.contains("ink")) continue;
    e.classList.add("gone");
    setTimeout(() => e.remove(), calm.matches ? 0 : 170);
  }
}

// ---------------------------------------------------------------- the bar

const rail = $("#rail"), bar = $("#bar"), field = $("#field"), line = $("#line"), bubble = $("#bubble"), cells = $(".cells");
let turn = 0, leave = 0, came = null, asked = null, askedBefore = null;          // turn: which request is the present one. came: where the page stood before it. asked: what they pressed, or what was shown to whoever typed. askedBefore: the same, before the sunrise

const state = (name) => { bar.classList.remove("typing", "busy", "done"); if (name) bar.classList.add(name); };
function appear(e) {
  if (!e.hidden && !e.classList.contains("away")) return;
  e.classList.add("away");
  e.hidden = false;
  e.offsetWidth;
  e.classList.remove("away");
}
function vanish(e) {
  e.classList.add("away");
  setTimeout(() => { if (e.classList.contains("away")) e.hidden = true; }, calm.matches ? 0 : 230);
}
/** On a computer the bar takes the place of the phrases, and stays in the window when the page scrolls. On a phone it comes up from below. */
function place() {
  rail.classList.toggle("low", !wide.matches);
  const r = cells.getBoundingClientRect();
  for (const [name, v] of [["--rail-x", r.left + scrollX], ["--rail-y", r.top + scrollY], ["--rail-w", r.width]]) rail.style.setProperty(name, `${v}px`);
}
function openBar() {
  place();
  appear(bar);
  cells.classList.toggle("given", wide.matches);
}
function closeBar() {
  clearTimeout(leave);
  cells.classList.remove("given");
  if (rail.contains(document.activeElement)) focusOn(asked?.isConnected && !rail.contains(asked) ? asked : $("button", cells), false);
  vanish(bar);
  vanish(bubble);
}
function close() {
  turn++;
  roll = null;
  closeBar();
  wipe();
  if (mode === "errand" || mode === "there") backToThem();
}
function leaveSoon(ms) {
  clearTimeout(leave);
  leave = setTimeout(() => {
    const over = (e) => hovers.matches && e.matches(":hover");          // after a tap, :hover stays on what was tapped
    if (bubble.contains(document.activeElement) || over(bubble)) return leaveSoon(3000);
    vanish(bubble);                                     // the answer goes, the bar stays as long as they are in it
    if (rail.matches(":focus-within") || over(bar)) return leaveSoon(3000);
    closeBar();
  }, ms);
}
if (window.visualViewport) for (const e of ["resize", "scroll"]) visualViewport.addEventListener(e, () => {          // a phone whose keyboard is open
  rail.style.setProperty("--keys", `${Math.max(0, Math.round(innerHeight - visualViewport.height - visualViewport.offsetTop))}px`);
});

/** The words appear in the bar as in the film, while the arrowhead is already taking off. */
async function writeInBar(text, busy, over) {
  const some = calm.matches ? text.length : Math.ceil(text.length / 9);
  state("typing");
  openBar();
  for (let n = some; n < text.length + some; n += some) {
    line.value = text.slice(0, n);
    await wait(34);
    if (over()) return;
  }
  await wait(260);
  if (over() || !bar.classList.contains("typing")) return;
  state("busy");
  line.value = busy;
}

/** What it says, with phrases that can be pressed: {free}. */
function say(text) {
  bubble.replaceChildren(...text.split(/(\{\w+\})/).flatMap((part) => {
    if (part[0] !== "{") return inPhrases(part);
    const id = part.slice(1, -1), b = make("button", { type: "button", textContent: words.phrases[id] });
    b.addEventListener("click", (e) => press(b, id, e));
    return b;
  }));
  aloud(text.replace(/\{(\w+)\}/g, (_, id) => words.phrases[id]));
  appear(bubble);
  leaveSoon(clamp(5000, 3000 + text.length * 70, 11000));
}

// ---------------------------------------------------------------- what it can do on this page

// at: what it rings. below: a line under it instead. note: a word on the ring. What is not here is only an answer
const DOES = {
  get: { at: button, note: words.here }, about: { at: "h1", below: true }, free: { at: "#q-free" }, total: { at: "#free", note: words.zero }, ai: { at: "#ai table" }, plus: { at: "#plus" }, gemini: { at: "#free" },
  daily: { at: "#daily" }, own: { at: "#own" }, net: { at: "#q-offline" }, safe: { at: "#q-safe" }, remove: { at: "#q-safe" }, seen: { at: "#sees" }, key: { at: "#key" }, thai: { at: "#q-thai" }, skydive: { at: "#q-skydive" }, privacy: { at: "#q-privacy" }, warning: { at: "#q-warning" },
  systems: { at: "#q-systems" }, preview: { at: "#q-systems" }, europe: { at: "#free" }, intel: { at: "#q-systems" }, phone: { at: "#q-phone" }, cannot: { at: "#q-cannot" }, can: { at: () => $(wide.matches ? "#say" : ".say dl") }, write: { at: ".more" }, name: { at: "#beside" }, film: { at: ".film > div" },
  mic: { at: "#hears" }, halt: { at: "#stops" }, careful: { at: "#asks" }, who: { at: ".links a" }, tongue: { at: ".tongue" },
};
const answerTo = (id) => (id !== "get" ? id : { phone: "send", ubuntu: "guide" }[root.dataset.os] ?? "get");

async function order(text, id, from, { keys = false, typed = false } = {}) {
  const me = ++turn, over = () => me !== turn, moves = !calm.matches, stood = scrollY, { at: what, below, note } = DOES[id] ?? {};
  let answer = answerTo(id);
  roll = step = null;
  clearTimeout(leave);
  wipe();
  vanish(bubble);
  aloud("");
  writeInBar(text, words.busy[id] ?? words.busy.look, over);
  if (moves) {
    await wait(200);
    if (over()) return;
    resting = false;
    if (mode === "home") ({ x, y } = from);             // on a phone it starts from the finger
    become("errand");
  }

  if (id === "get" || id === "film") takeBack();
  if (id === "film") { wanted = true; film.currentTime = 0; run(); }
  if (id === "pause") { wanted = false; film.pause(); label(); }
  const at = typeof what === "function" ? what() : what && $(what);
  if (at) {
    if (at.tagName === "DETAILS") at.open = true;
    const r = boxOf(at, below), low = !wide.matches, [top, bottom] = low ? [16, innerHeight - 150] : [132, innerHeight - 20], seen = r.y > (below ? 0 : top) && r.y + r.h < bottom;
    const ms = seen ? 0 : goTo(scrollY + r.y - Math.max(top, (bottom - r.h) * 0.4));
    if (!seen) came = stood;
    if (moves) await fly(() => beginOf(at, below), Math.max(ms, howLong(beginOf(at, below))));
    if (over()) return;
    const ring = draws(at, below);
    if (moves) await drawWithIt(ring); else ring.draw(1);
    if (over()) return;
    if (note) writeOn(ring, note);
    if (keys) focusOn(at); else if (typed) asked = at;
  } else if (id === "sunrise") {
    came = stood;
    ending.disconnect();
    if (moves) await dive(over); else goTo(atSky());
    if (over()) return;
    $(".dawn").classList.add("up");
    if ((keys || typed) && asked !== besideYou) [askedBefore, asked] = [asked, besideYou];               // after Escape the keyboard goes on from here, not from the top of the page
  } else {
    if (/^(back|up)$/.test(id) && asked === besideYou) asked = askedBefore;          // they have left the sunrise, and the keyboard with them
    const down = clamp(0, stood + innerHeight * 0.8, root.scrollHeight - innerHeight), to = { down, bottom: root.scrollHeight, up: 0, back: came ?? undefined }[id];
    if (id === "back" && came === null) answer = "nowhere";
    if (id === "down" && down - stood < 4) answer = "bottom";
    const ms = to === undefined ? 0 : goTo(to);
    if (ms || scrollY !== stood) came = stood;
    const beBeside = () => { const r = bar.getBoundingClientRect(); return wide.matches ? { x: r.left - 52, y: r.top } : { x: r.left + 24, y: r.top - 118 }; };          // where it covers no word of the answer
    if (moves) await fly(to === undefined ? beBeside : () => ({ x: innerWidth * 0.5, y: innerHeight * (id === "down" ? 0.7 : 0.35) }), Math.max(ms, 500));
    if (over()) return;
    if (moves && id === "else") await mate.firstChild.animate([0, -17, 15, -11, 7, 0].map((v) => ({ transform: `rotate(${v}deg)` })), { duration: 560, easing: "ease-in-out" }).finished.catch(() => {});          // it shakes its head
    if (over()) return;
  }

  state("done");
  say(words.says[answer]);
  if (keys && !at && ($("button", bubble) || document.activeElement === document.body)) ($("button", bubble) ?? field).focus({ preventScroll: true });
  if (typed && fine.matches) field.focus({ preventScroll: true });
  if (!moves) return;
  resting = id === "stop";
  await wait(at ? 750 : 350);
  if (over()) return;
  standThere();
  if (id === "sunrise") mate.classList.add("faint");    // the one in the picture is enough
}
/** Whoever came with the keyboard goes on from the place that was shown. */
function focusOn(at, scrolls = true) {
  const to = at.tagName === "DETAILS" ? $("summary", at) : at;
  if (!to.matches("a, button, summary")) to.tabIndex = -1;
  to.focus({ preventScroll: true });
  if (scrolls) to.scrollIntoView({ block: "nearest" });
}

// ---------------------------------------------------------------- the two fly to the sunrise: a loop, a dive through the whole page, a wide turn, and up into their own picture

/** A smooth way through points: t from 0 to their number less one (Catmull-Rom, centripetal: no corners and no knots). */
function through(p) {
  const far = (a, b) => Math.max(1e-3, Math.hypot(b.x - a.x, b.y - a.y) ** 0.5), mix = (a, b, s, e, t) => ({ x: (a.x * (e - t) + b.x * (t - s)) / (e - s), y: (a.y * (e - t) + b.y * (t - s)) / (e - s) });
  const more = (a, b) => ({ x: 2 * a.x - b.x, y: 2 * a.y - b.y }), q = [more(p[0], p[1]), ...p, more(p[p.length - 1], p[p.length - 2])];
  return (t) => {
    const i = Math.min(p.length - 2, Math.floor(t)), [a, b, c, d] = q.slice(i, i + 4), u1 = far(a, b), u2 = u1 + far(b, c), u3 = u2 + far(c, d), u = u1 + (t - i) * (u2 - u1);
    const [l, m, n] = [mix(a, b, 0, u1, u), mix(b, c, u1, u2, u), mix(c, d, u2, u3, u)];
    return mix(mix(l, m, 0, u2, u), mix(m, n, u1, u3, u), u1, u2, u);
  };
}
const smooth = (t) => { const s = clamp(0, t, 1); return s * s * (3 - 2 * s); };
/** How far they have come at the time t: quickly off, evenly through the page, and long and gently to a stop. */
const WAY = (() => {
  const way = [0];
  for (let i = 0; i < 200; i++) { const t = (i + 0.5) / 200; way.push(way[i] + smooth(t / 0.14) * (1 - smooth((t - 0.5) / 0.5)) + 0.02); }
  return way.map((v) => v / way[200]);
})();
const progress = (t) => { const i = Math.min(199, Math.floor(t * 200)); return WAY[i] + (WAY[i + 1] - WAY[i]) * (t * 200 - i); };

let diving = false;
/** Where the page has to stand so that the whole sky is seen, also in a low window, and above it the line that says what the name means: on a computer below the bar, on a phone, where the bar is at the bottom, from the edge on. */
const atSky = () => {
  const r = $(".dawn").getBoundingClientRect(), room = innerHeight - r.height, line = r.top - $(".means").getBoundingClientRect().top, [above, below] = wide.matches ? [108, 12] : [8, 118];
  return clamp(0, scrollY + r.top - Math.max(8, room / 2, Math.min(room - below, line + above)), root.scrollHeight - innerHeight);
};
async function dive(over) {
  const dawn = $(".dawn"), trails = ["yours", "its"].map((c) => $$(`.trail.${c} path`, dawn)), y0 = scrollY, away = atSky() - y0;
  const scale = trails[0][1].getScreenCTM().a, sight = dawn.getBoundingClientRect(), left = Math.max(0, sight.left), seen = Math.min(innerWidth, sight.right) - left;
  /** A point of a trail in the window: where it is, and where it will be when the page has come to its end. */
  const spot = (i, share, still = 0) => { const path = trails[i][1], m = path.getScreenCTM(), p = path.getPointAtLength(path.getTotalLength() * share); return { x: m.a * p.x + m.e, y: m.d * p.y + m.f - still }; };
  const on = (i, share) => spot(i, share, away);
  let join = 0.05;
  while (join < 0.88 && (on(0, join).x < left + Math.max(seen * 0.16, 130) || on(1, join).y > sight.bottom - away - 16)) join += 0.01;
  const shares = [0, 0.2, 0.4, 0.6, 0.8, 1].map((s) => join + (1 - join) * s), J = on(0, join), tip = { x: x + TIP.x, y: y + TIP.y };

  // The middle between the two. It starts where the arrowhead is, beside their pointer.
  const r = Math.min(120, seen * 0.14), swing = clamp(0.8, innerWidth / 900, 1), out = Math.max(52, tip.x - 118 * swing), turnAt = clamp(24, J.x - r * 1.15, innerWidth);
  const middle = [{ x: tip.x - 8, y: tip.y - 8 }, { x: Math.min(innerWidth - 30, tip.x + 72 * swing), y: tip.y - 78 }, { x: tip.x - 14, y: tip.y - 150 }, { x: out, y: tip.y - 78 },
    { x: out * 0.42 + turnAt * 0.58, y: Math.min(innerHeight * 0.42, Math.max(56, J.y - r * 2.4)) }, { x: turnAt, y: J.y - r * 1.25 }, { x: turnAt + r * 0.42, y: J.y - r * 0.12 }];
  const end = shares.map((s) => { const [a, b] = [on(0, s), on(1, s)]; return { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 }; }), all = [...middle, ...end], center = through(all), knots = all.length - 1;
  const sunk = (knot) => away * smooth((knot - 2.3) / 3.3);            // how far the page has gone: it begins to move when they are over the top of the loop
  const birds = ["yours", "its"].map((whose, i) => {
    const side = i ? 1 : -1, mine = middle.map((p, n) => {
      const m = Math.max(0, n - 1), dx = all[n + 1].x - all[m].x, dy = all[n + 1].y - all[m].y + sunk(n + 0.5) - sunk(n - 0.5), long = Math.hypot(dx, dy) || 1, gap = 15 + n;
      return n ? { x: p.x - dy / long * gap * side, y: p.y + dx / long * gap * side } : { x: p.x + 8 * side, y: p.y + 8 * side };
    });
    const e = make("div", { className: `bird of-${whose}` }, arrow());
    air.append(e);
    return { e, at: through([...mine, ...shares.map((s) => on(i, s))]), turn: 0, last: null, ink: null };
  });
  const lengths = [0];                                  // of the middle, so that they fly evenly
  for (let i = 1, a = center(0); i <= knots * 30; i++) { const b = center(i / 30); lengths.push(lengths[i - 1] + Math.hypot(b.x - a.x, b.y - a.y + 0.3 * (sunk(i / 30) - sunk((i - 1) / 30)))); a = b; }
  const total = lengths[lengths.length - 1], toTrail = lengths[middle.length * 30], ms = clamp(3000, 2100 + away * 0.55, 4600), begun = performance.now(), size = 34 / 28, big = 3.3 * scale;
  diving = true;
  step = null;                                          // it may still have been on its way to their pointer
  mate.classList.remove("on");
  dawn.classList.add("empty");
  sky.style.zIndex = 21;
  try {
    await new Promise((landed) => {
      let then = begun, i = 0;
      const next = (now) => {
        if (over()) return landed();
        const t = clamp(0, (now - begun) / ms, 1), d = progress(t) * total, passed = Math.min(40, now - then);
        then = now;
        while (i < lengths.length - 2 && lengths[i + 1] < d) i++;
        const knot = Math.min(knots, (i + (d - lengths[i]) / (lengths[i + 1] - lengths[i] || 1)) / 30);
        scrollTo(0, y0 + sunk(knot));
        for (const [n, bird] of birds.entries()) {
          const p = bird.at(knot), page = { x: p.x, y: p.y + scrollY }, sure = smooth((d - toTrail) / (total - toTrail) * 1.15), high = p.y > sight.top + y0 - scrollY && p.x > sight.left;
          if (bird.last && passed) {
            const [dx, dy] = [page.x - bird.last.x, page.y - bird.last.y];
            if (Math.hypot(dx, dy) > 0.4) {
              const want = Math.atan2(dy, dx) * 180 / Math.PI + 135, by = ((want - bird.turn + 180) % 360 + 360) % 360 - 180;
              bird.turn += by * (1 - Math.exp(-passed / (t < 0.1 ? 90 : 55)));
            }
          }
          bird.last = page;
          const turned = bird.turn + ((((97 - bird.turn + 180) % 360) + 360) % 360 - 180) * sure, k = (size + (1.75 - size) * smooth(t / 0.2)) * (1 - sure) + big * sure;
          bird.e.style.transform = `translate(${p.x.toFixed(1)}px, ${p.y.toFixed(1)}px) rotate(${turned.toFixed(1)}deg) scale(${k.toFixed(3)})`;
          bird.e.classList.toggle("high", high);
          if (!bird.ink) bird.ink = page;
          else if (!high && Math.hypot(page.x - bird.ink.x, page.y - bird.ink.y) > 12) {
            stroke(bird.ink, page, { dx: 0, dy: 0, whose: `of-${n ? "its" : "yours"}`, ms: 900, thick: 0.8 });
            bird.ink = page;
          }
          const share = join + (1 - join) * clamp(0, (knot - middle.length) / (knots - middle.length), 1);
          if (d > toTrail) for (const path of trails[n]) { path.style.strokeDashoffset = (1.02 - share).toFixed(4); path.parentNode.style.opacity = smooth((d - toTrail) / (total - toTrail) * 2).toFixed(2); }
        }
        if (t < 1) requestAnimationFrame(next); else landed();
      };
      requestAnimationFrame(next);
    });
    if (!over()) { const p = spot(1, 1); [x, y] = [p.x - TIP.x, p.y - TIP.y]; }                // from there it comes back to them, when the mouse moves again
  } finally {
    diving = false;
    dawn.classList.remove("empty");
    sky.style.zIndex = "";
    for (const path of trails.flat()) path.style.strokeDashoffset = path.parentNode.style.opacity = "";
    for (const { e } of birds) { e.classList.add("gone"); setTimeout(() => e.remove(), 260); }
    if (over() && mode !== "home") { mate.classList.add("on"); wake(); }
  }
}

// ---------------------------------------------------------------- what do these words ask for? The first line that fits wins

const MEANS = [
  [/(หยุด|พัก|ปิด|stop|pause).*(คลิป|วิดีโอ|วีดีโอ|วิดิโอ|video|film|clip)|^pause/, "pause"], [/ถึงจะหยุด|หยุดยังไง|หยุดมัน|^ปิดยังไง|(howdoi|howcani|howto)stop(?!pay)|stopit|turnitoff|cancelit|howdoiquit/, "halt"],
  [/ถอนการ|ลบออก|ลบได้|ลบยังไง|ลบโปรแกรม|ลบแอป|เอาออก|เลิกใช้|เลิกเชื่อม|ลบคีย์|คีย์ออก|uninstall|remove|disconnect|howdoidelete/, "remove"], [/areyou(an?)?(ai|real|human|bot)/, "else"], [/^(หยุด|พอแล้ว|พอ |เลิก|stop|esc |cancel)(?!.*(จ่าย|สมาชิก|เติมเงิน|reload|subscri|pay))/, "stop"], [/อาทิตย์|ตะวัน|sunrise|dawn/, "sunrise"],
  [/ปิดแท็บ|ปิดหน้า|closethe|closetab|closethis/, "tab"], [/ล่างสุด|ท้ายสุด|ท้ายหน้า|bottom|totheend/, "bottom"], [/ขึ้นบน|ขึ้นข้างบน|บนสุด|เลื่อนขึ้น|ขึ้นไป|หน้าแรก|เลื่อน.*ข้างบน|scroll.*(up|top)\b|to(the)?top|goup|^top|^up(please)?\b/, "up"], [/ย้อน|กลับที่เดิม|กลับไป|^กลับ|goback|takemeback|^back/, "back"],
  [/คลิป|วิดีโอ|วีดีโอ|วิดิโอ|เดโม|video|film|clip|\bdemo/, "film"], [/ส่งลิงก์|ส่งลิ้ง|sendthelink|sendlink/, "get"], [/intel|อินเทล/, "intel"], [/เห็น.*รหัส|จำรหัส|(see|read|know|steal)(my|the)?password/, "seen"],
  [/ติดต่อ|แจ้งปัญหา|ถามใคร|ถามคน|ไลน์กลุ่ม|กลุ่มไลน์|เพจ|โหลด.{0,6}(ไม่ได้|ไม่มา|ไม่ลง)|ไฟล์ไม่มา|download(does|did|is|will|can)?(n.?t|not)|contact|discord|\bforum|feedback|contribut|report(a|the)|\bbug|canihelp|toahuman|getsupport|your(e-?mail)|^e-?mail|^อีเมล/, "write"],
  [/โอเพ่?นซ|writtenin|programminglang|โค้ด|ซอร์ส|ลิขสิทธิ์|ใคร(ทำ|สร้าง|เป็น|พัฒนา|เขียน)|ของคนไทย|คนไทยทำ|ผู้พัฒนา|บริษัทอะไร|opensource|sourcecode|(the|its|your)code|github|licen[sc]e|whomade|whomakes|whois|whosbehind|behindit|whoare|whowrote|madeby|isitfrom|areyouopenai|developer/, "who"],
  [/ผิด|พลาด|ธนาคาร|โอน(เงิน|ตัง)|จ่าย(บิล|ค่า(ไฟ|น้ำ|บ้าน|เช่า|เน็ต|โทร|เทอม)|เงิน(ให้(?!ใคร)|แทน))|pay.*\b(bills?|rent)\b|payforme|\bbank|ลบไฟล์|ลบรูป|พังไหม|(ซื้อ|ส่ง).{0,6}เอง|mistake|wrong|delete(my|any|it|some)|byitself|accurate/, "careful"],
  [/เตือน|บอกว่า.*(อันตราย|ไวรัส)|(เปิด|ติดตั้ง|ลงโปรแกรม|ลงแล้ว|รัน).{0,12}(ไม่ได้|ไม่ขึ้น|ไม่ติด)|^เปิดยังไง|เปิดไม่ออก|ไม่ให้เปิด|เสียหาย|บล็อ[กค]|smartscreen|defender|warn|windowssa(ys|id)|damaged|block|(won.?t|does(n.?|no)t|cannot|can.?t)(open|start|run|install)|(is|it)signed|protectedyour|suspicious|น่าสงสัย|notopened|verify|unknownpublisher/, "warning"],
  [/ไวรัส|อันตราย|ดูดเงิน|ดูดตัง|แฮ็?[กค]|หลอก|โกง|มิจ|ปลอม|ปลอดภัย|ไว้ใจ|เชื่อถือ|เชื่อได้|virus|malware|spyware|danger|scam|fraud|hack|safe|secur|trust|legit/, "safe"],
  [/(คีย์|กรอก|หา|สรุป|ดึง)ข้อมูล|คีย์งาน|โปรแกรมบัญชี/, "real"],
  [/แอบ|ดูจอ|เห็นจอ|เห็นหน้าจอ|(รูป|ภาพ)(หน้า)?จอ|จอไปไหน|จอของ|ใครเห็น|(เห็น|อ่าน)(ไลน์|แช[ทต]|อีเมล)|ข้อมูล|ส่วนตัว|หลุด|รั่ว|ขโมย|เก็บอะไร|(อัด|บันทึก)(เสียง|หน้าจอ|จอ)|ฟังเสียงตลอด|ตลอดเวลา|privacy|private|\bdata\b|whosees|seemy(screen|files)|storemy|alwayslisten|sendanything|spy|leak|record|listening|allthetime|telemetry|screenshots|myscreen|gdpr|(เห็น|ชื่อ)หน้าต่าง|see(my|all|other|open|covered|hidden|minimi[sz]ed)+windows/, "privacy"],
  [/ไมโครโฟน|microphone/, "mic"], [/tailscale|เทลสเกล|มือถือ|โทรศัพท์|ไอโฟน|แอนดรอย|ไอแพด|แท็บเล็ต|phone|android|ipad|tablet|mobile/, "phone"],
  [/อะไรไม่ได้|ไม่ได้บ้าง|ทำไม่ได้|ข้อจำกัด|รหัสผ่าน|เกม|เร็วไหม|เร็วแค่|ช้าไหม|นานไหม|หลายจอ|สองจอ|otp|cannot|can[’']?t|canitnot|notdo|not(to)?useitfor|limit|password|game|howfast|howslow|isitfast|isitslow|monitors|twoscreens|captcha/, "cannot"],
  [/เน็ต|ออฟไลน์|internet|wi-?fi|offline|online/, "net"], [/ไม่มี.*(chatgpt|ai|คีย์|บัญชี)|without/, "ai"], [/คีย์(?!บอร์ด|ลัด)|\bkey\b|\bapi\b/, "key"], [/skydive.*(thai|ไทย)|(thai|ไทย).*skydive/, "thai"], [/skydive|สกายไดฟ|ต่างจาก|ต่างกัน|เกี่ยวกับopenai|differ|alternative|relatedto|affiliat/, "skydive"],
  [/gemini|เจมิไน|google|กูเกิล|อยากลอง|(ใส่|ผูก|ใช้|มี)บัตร|creditcard|justtry|wanttotry/, "gemini"], [/gpt|จีพีที|plus/, "plus"], [/claude|คล็?อด|โคล้?ด|openai|เติมเงิน|reload|ทุกวัน|everyday/, "daily"], [/ในเครื่อง|ออกจากเครื่อง|ollama|ownmodel|\blocal/, "own"],
  [/แรม|สเปก|สเปค|การ์ดจอ|ชิป|แอดมิน|\bram\b|\bgpu\b|\badmin/, "systems"],
  [/ร้านกาแฟ|youtube|ยูทูบ|excel|เอ็กเซล|\bword\b|ไลน์|\bline\b|facebook|เฟซบุ๊ก|เพลง|จองตั๋ว|netflix|shopee|lazada|พื้นหลัง|wallpaper|แปลภาษา|แปล.*เป็น|translate|(my|read|answer|write|send).*(e-?mail|code)|(ส่ง|ตอบ|อ่าน)(อี)?เมล|^(เปิด|ตอบ|หา(?!รายได้)|ย้าย|เล่น|ซื้อ|สรุป|แปลให้|open(?!router)|find|play|send|write|reply|answer|teach|put|buy|book)/, "real"],
  [/ยุโรป|อยู่(อังกฤษ|เยอรมัน)|europe|germany|\beu\b|\buk\b/, "europe"],
  [/englishversion|^english|(เปลี่ยน|ขอ|ดู|(หน้า|เว็บ)นี้).*เป็นภาษา|^(ขอ|มี)?(หน้า(?!จอ)|เว็บ).{0,8}ภาษา|มี(เป็น)?ภาษาอังกฤษ|เปลี่ยนภาษา|switchto(thai|eng)|inthaiplease|^thai|^ภาษา(ไทย|อังกฤษ)( |$)|thaiversion/, "tongue"], [/ภาษา|พูดไทย|พูดอังกฤษ|ไทยได้|thai|english|อังกฤษ|language|chinese|japanese|spanish|french|german/, "thai"],
  [/รุ่นทด|รุ่นแรก|เบต้า|\bbeta|preview/, "preview"], [/ไมค์|เสียง|ได้ยิน|พูด.*ยังไง|พูดได้|\bmic\b|voice|speak|talk/, "mic"], [/แปลว่า|ชื่อ|\bmeans?\b|\bname/, "name"], [/เริ่มต้น|getstarted|doistart|setup|setitup/, "get"],
  [/(พูด|ทำ|สั่ง|ช่วย)อะไร|ช่วย.*ได้|ตัวอย่าง|ใช้ยังไง|ใช้งานยังไง|วิธีใช้|สอน|คู่มือ|ทำงานยังไง|เริ่มยังไง|ช่วยด้วย|what(it)?can|example|howtouse|howdoiuse|howdoes(it|this)|tutorial|\bdocs?\b|\bhelp\b/, "can"], [/รวม|altogether|total/, "total"], [/ขนาด|ไฟล์ใหญ่|กี่เมก/, "else"],
  [/ฟรี|ราคา|บาท|เท่าไหร่|เท่าไร|แพง|แพ็[กค]เกจ|เสียเงิน|เสียตัง|จ่าย|ค่าใช้|สมัคร|สมาชิก|ล็อกอิน|บัญชี|ทดลองใช้|หมดอายุ|free|price|cost|cheap|howmuch|\bpay|subscri|account|signup|login|signin|trial|expire/, "free"],
  [/ดาวน์?โหลด|โหลด|ติดตั้ง|ลงโปรแกรม|ลงแอป|ลงยังไง|download|install|getit/, "get"],
  [/เครื่องไหน|เครื่องอะไร|(คอม|เครื่อง)(เก่า|แอปเปิ)|รุ่นไหน|โน้?๊?[ตท]บุ๊?[กค]|windows|วินโด|win\d|วิน\d|\bi?mac|แม็?[คก]|\bm\d\b|ubuntu|อูบุนตู|linux|ลินุกซ์|fedora|wayland|chromebook|laptop|notebook|applesilicon|whichcomputer|require/, "systems"],
  [/\bai\b|เอไอ|ตัวไหนดี|เจ้าไหน|copilot|deepseek|openrouter|whichmodel|whatmodel/, "ai"], [/เลื่อน|ลงไป|ลงอีก|ลงหน่อย|ข้างล่าง|scroll|\bdown/, "down"], [/สวัสดี|หวัดดี|hello|^hi |^hey/, "hello"], [/ขอบคุณ|ขอบใจ|thank/, "thanks"],
  [/หน้านี้|พูดถึง|คืออะไร|แอปอะไร|คู่บิน|khubin|whatisthis|whatisit$|whatisit |whatdoes(it|this)do|about/, "about"],
];
/** Words that run together are looked for without the spaces, words between spaces (\b) as they stand. */
function listen(text) {
  const plain = text.toLowerCase().replace(/[?!.,“”"…]+/g, " ").trim(), both = `${plain.replace(/\s+/g, "")} ${plain}`;
  return MEANS.find(([means]) => means.test(both))?.[1] ?? "else";
}
const middle = (e) => { const r = e.getBoundingClientRect(); return { x: r.left + r.width / 2 - TIP.x, y: r.top + r.height / 2 - TIP.y }; };

function press(b, id, e) {
  if (!rail.contains(b)) asked = b;                     // a phrase in the answer goes away with it
  order(b.textContent.replace(/[“”"]/g, ""), id, e.detail ? { x: e.clientX - TIP.x, y: e.clientY - TIP.y } : middle(b), { keys: !e.detail });
}
for (const span of $$(".say span[data-do]")) {          // what this page can do itself, can be pressed
  const b = make("button", { type: "button", textContent: span.textContent });
  b.dataset.do = span.dataset.do;
  span.replaceWith(b);
}
for (const b of $$("button[data-do]")) b.addEventListener("click", (e) => {
  if (b.dataset.do) return press(b, b.dataset.do, e);
  asked = b;                                            // they want to type it themselves
  close();
  state("");
  openBar();
  field.focus({ preventScroll: true });
});
bar.addEventListener("submit", (e) => {
  e.preventDefault();
  const text = field.value.trim();
  if (!text) return;
  field.value = "";
  if (!fine.matches) field.blur();                      // so that the keyboard of a phone goes away
  order(text, listen(text), middle($(".sign")), { typed: true });
});
field.addEventListener("input", () => { clearTimeout(leave); if (bar.classList.contains("done")) { state(""); vanish(bubble); } });
field.addEventListener("blur", () => { if (!field.value && !bar.matches(".busy, .typing, .done") && document.activeElement !== field) leaveSoon(4000); });          // they went on without typing
for (const s of [".shut", ".halt"]) $(s, bar).addEventListener("click", close);

let escaped = 0, width = innerWidth;
addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  close();
  if (performance.now() - escaped < 600 && mode !== "home") { resting = true; backToThem(); }         // twice stops everything, as in the program
  escaped = performance.now();
});
addEventListener("click", (e) => {
  if (e.target.closest('a[href^="#"], summary')) close();                 // they go on by themselves
  else if ((!step || step !== drawing) && !e.target.closest("#rail, button")) wipe();          // no ring is taken away while it is being drawn, nor by the click that asked for it: without motion it is there at once
});
addEventListener("resize", () => {                      // not when a phone or a tablet hides its address bar
  if (innerWidth === width && !(wide.matches && fine.matches)) return;
  width = innerWidth;
  if (mode === "errand") return close();
  wipe();
  if (!bar.hidden && !bar.classList.contains("away")) openBar();
});

// The last line says what the name means: the one who flies beside you. Whoever rests there sees it, once.
const besideYou = $("#beside");
let pause = 0;
const ending = new IntersectionObserver(([seen]) => {
  clearTimeout(pause);
  if (seen.intersectionRatio === 1 && !calm.matches) pause = setTimeout(async () => {
    if (mode === "errand" || resting || !bar.hidden) return;
    ending.disconnect();
    const me = ++turn;
    if (mode === "home") ({ x, y } = { x: innerWidth * 0.3, y: innerHeight + 20 });
    become("errand");
    await fly(() => beginOf(besideYou));
    if (me === turn) await drawWithIt(draws(besideYou));
    await wait(500);
    if (me === turn) backToThem();
  }, 700);
}, { threshold: 1 });
ending.observe(besideYou);

// Whoever comes with a link to one answer sees it.
const linked = () => {
  const at = /^#q-[\w-]+$/.test(location.hash) && $(location.hash);
  if (at) { at.open = true; at.scrollIntoView({ block: "center" }); }
};
linked();
addEventListener("hashchange", () => { close(); linked(); });

}
