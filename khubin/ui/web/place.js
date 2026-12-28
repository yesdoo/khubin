"use strict";
// Where the capsule and its sheets are, how big they are, and which parts of the window take the mouse.

const TOP = 10, GAP = 8, EDGE = 12, HIGH = 44, TALL = 54, WIDEST = 460, SHEET = 420, MENU = 256, FOLD = 28;
const SOME = 69, DOTS = 21;             // two lines of a remark; the dots behind words that are still being worked on

let calmWidth = 0, narrowed = 0;        // while steps fly by, the capsule grows at once but shrinks only after a while
let cardAt = 0;                         // where the card was, 0 when there was none

function place(now, side) {
  body.style.setProperty("--anchor", S.anchor);
  capsule.style.setProperty("--buttons", side + "px");
  let w = 300, h = HIGH;
  if (now === "badge") w = h = TALL;
  else if (now === "field") {
    const room = side + 60;
    w = Math.min(WIDEST, Math.max(300, widthOf(field.text || field.box.placeholder) + 3 + room));
    h = HIGH + (field.fit(w - room) - 1) * LINE;
  } else if (now === "line") {
    const c = write();
    const need = 60 + side + Math.max(c.width, widthOf(c.sub, 13));
    capsule.classList.toggle("cut", need > WIDEST);
    w = Math.min(WIDEST, Math.max(S.mic && !BUSY.has(S.state) ? 300 : 0, need, quoting() ? S.heard.wide : 0));
    if (S.heard?.waits) S.heard.wide = w;
    if (c.sub) h = TALL;
    w = steady(w);
  }
  if (now !== "line") calmWidth = 0;
  if (now !== "away") {
    capsule.style.setProperty("--w", w + "px");
    capsule.style.setProperty("--h", h + "px");
    capsule.style.setProperty("--foot", (now === "field" ? 6 : (h - 32) / 2) + "px");
    capsule.style.borderRadius = Math.min(27, h / 2, now === "field" ? 22 : 27) + "px";
    $("#sign").style.top = (now === "field" || now === "badge" ? 8 : (h - 28) / 2) + "px";
  }
  const left = (width) => EDGE + S.anchor * (innerWidth - 2 * EDGE - width);
  const rects = now === "away" ? [] : [{ x: left(w), y: TOP, w, h, r: h > HIGH && now !== "field" ? 27 : 22 }];

  const open = now !== "away" && now !== "badge";
  const foldable = open && S.hover && !(S.card && S.card.id !== "error");
  fold.classList.toggle("on", foldable);
  if (open) {
    const right = S.anchor <= 0.9;
    fold.style.left = (right ? left(w) + w + GAP : left(w) - GAP - FOLD) + "px";
    // the way from the capsule to the small x belongs to us too, so that the x does not vanish under the pointer
    if (foldable) rects.push({ x: right ? left(w) + w - 22 : left(w) - GAP - FOLD, y: TOP + 8, w: 22 + GAP + FOLD, h: FOLD, r: 14 });
  }

  let top = TOP + h + GAP;
  const sheet = (e, on, width, below = 0) => {
    e.classList.toggle("on", on);
    if (!on) return;
    e.style.maxHeight = innerHeight - top - 24 - below + "px";
    if (e === card) S.card.placed?.();                          // it fills itself in now, and may grow
    const size = { w: width ?? e.offsetWidth, h: e.offsetHeight };
    e.style.setProperty("--w", size.w + "px");
    e.style.top = top + "px";
    rects.push({ x: left(size.w), y: top, ...size, r: 22 });
    top += size.h + GAP;
  };
  const asks = open && S.card !== null, says = now !== "away" && S.bubble !== "";
  if (asks && says) card.style.maxHeight = innerHeight - top - 24 - GAP - SOME + "px";
  sheet(bubble, says, undefined, asks ? card.offsetHeight + GAP : 0);         // a long remark scrolls: the question has to be there in full
  if (asks && cardAt && cardAt !== top) S.card.guard?.arm();    // it moves: a click on its way to something else may now hit a button
  cardAt = asks ? top : 0;
  sheet(card, asks, SHEET);
  menu.classList.toggle("on", open && S.menu);
  if (open && S.menu) {
    const x = Math.max(left(w), left(w) + w - MENU), y = TOP + h + GAP;
    menu.style.left = x + "px";
    menu.style.top = y + "px";
    rects.push({ x, y, w: MENU, h: menu.offsetHeight, r: 18 });
  }
  report(rects);
}

/** Put the words into the capsule. Returns their width and the second line. */
function write() {
  if (quoting()) {
    const { text, settled, waits } = S.heard, width = widthOf(text) + 1 + (waits ? DOTS : 0);
    const short = width <= WIDEST - 60 - parseInt(capsule.style.getPropertyValue("--buttons")), now = JSON.stringify([text, settled, waits, short]);
    if (words.dataset.now !== now) {                            // else the dots would come anew whenever the mouse does
      words.replaceChildren(el(`span.tail${short ? ".short" : ""}`, {}, el("bdi", { text: text.slice(0, settled) }),
        el("bdi.open", { text: text.slice(settled) }), waits ? el("bdi.more", {}, el("i"), el("i"), el("i")) : null));
      words.dataset.now = now;
    }
    $("#step").textContent = $("#sub").textContent = "";
    return { width, sub: "" };
  }
  const c = caption();
  if (words.dataset.now !== c.text) {
    words.replaceChildren(el("span.new", { text: c.text, title: c.text }));
    words.dataset.now = c.text;
  }
  $("#step").textContent = c.step ?? "";
  $("#sub").textContent = c.sub ?? "";
  return { width: widthOf(c.text) + 1 + (c.step ? widthOf(c.step, 13) + 10 : 0), sub: c.sub ?? "" };
}

function steady(w) {
  const flying = S.state === "thinking" || S.state === "acting";
  clearTimeout(narrowed);
  if (flying && w < calmWidth) {
    narrowed = setTimeout(() => { calmWidth = 0; render(); }, 900);
    return calmWidth;
  }
  calmWidth = flying ? w : 0;
  return w;
}

let known = [], told = "", settled = 0;

/** Tell Python which parts take the mouse. While a shape is still changing, the old and the new one both do. */
function report(rects) {
  const text = JSON.stringify(rects);
  if (text === told) return;
  told = text;
  clearTimeout(settled);
  if (rects.length && !calm.matches) {
    T.send("shape", { rects: [...known, ...rects] });
    settled = setTimeout(() => T.send("shape", { rects }), 260);
  } else {
    T.send("shape", { rects });
  }
  known = rects;
}

let leaving = 0, onScreen = false;      // onScreen: Python shows the window
let opening = 0;                        // which opening this is: Python ignores a "gone" that belongs to an earlier one
function gone() {
  clearTimeout(leaving);
  leaving = setTimeout(() => {
    if (view() !== "away") return;
    onScreen = false;
    T.send("gone", { opening });
  }, calm.matches ? 0 : 140);
}
