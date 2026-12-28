// The page: here everything comes together. What the computer tells, what the person does, and what is shown of both.

import { Awake } from "./awake.js";
import { Cards } from "./cards.js";
import { $, el, fillIcons, icon, label, lay } from "./dom.js";
import { Field } from "./field.js";
import { Layout } from "./layout.js";
import { Link } from "./link.js";
import { menuParts, micHelp, Sheet } from "./menu.js";
import { BUSY, Now, TROUBLES } from "./now.js";
import { codeIn, Pairing } from "./pairing.js";
import { Screen } from "./screen.js";
import { Stage } from "./stage.js";
import { Story } from "./story.js";
import { Talk } from "./talk.js";
import { Voice } from "./voice.js";
import { language, setLanguage, t } from "./words.js";

const TOUCHED = 120;                // seconds after the last touch in which the phone's screen stays on
const HERE = 20000;                 // ms between two signs to the computer that somebody is at the page
const ESC_ESC = 600;                // ms
const SEEN = 300;                   // ms: nobody answers a question sooner after it has appeared

const app = $("#app");
const S = {
  phase: "connecting", detail: "",  // of the line, see link.js
  state: "idle", text: "", sub: "", // of the AI, see core/session.py
  words: "", wait: false, said: "", // what is being spoken right now, or has been said but is still being worked on, and what the AI said last
  device: "", idle: 600, usage: {}, // idle: seconds without a sign of the person, after which the page locks
};

// ---------------------------------------------------------------- what the person chose; the browser remembers it

const wishes = {
  get(name) {
    try { return localStorage.getItem(name) === "yes"; } catch { return false; }
  },
  set(name, yes) {
    try { localStorage.setItem(name, yes ? "yes" : "no"); } catch { /* a private window forgets it, that is its purpose */ }
  },
};
let follow = wishes.get("follow");

// ---------------------------------------------------------------- the parts

const link = new Link({ phase, live, message, quiet, picture: (data) => screen.picture(data), unsaved: () => note("pair_private"),
  broken: () => talk.cut("mic_line"), unheard: () => note("mic_line"), unstopped: () => note("stop_waits") });
const now = new Now($("#now"));
const stage = new Stage($("#stage"), $("#film"), $("#spot"), {
  zoomed: (yes) => app.classList.toggle("zoomed", yes),
  touched: here,
  settled: () => screen.shown && !layout.keyboard,
});
const screen = new Screen($("#film"), {
  painted: (n) => link.send("ack", { n }),
  lost: () => link.send("key"),
  hopeless: () => link.retry(),                                     // a new line begins with JPEG
  size: (w, h) => {
    app.style.setProperty("--ratio", w / h);
    stage.size(w, h);
    cover();
  },
});
const story = new Story($("#story > ol"), $("#latest"), (text) => field.put(text, matchMedia("(pointer: fine)").matches));
const cards = new Cards($("#card"), {
  decide: async (card, word) => (await link.decide(card, word).catch(() => false)) || note("not_sent"),
  goOn: () => link.send("resume"),
  doIt: () => request(t("guide_do")),
  dismissed: (title) => { dismissed = title; },
  again: () => note("answer_lost"),
  touched: wait,
  room: (yes) => {
    app.classList.toggle("tight", yes && layout.short);
    return $("#stage").clientHeight < 40;
  },
  keyboard: () => {
    if (!layout.keyboard) return false;
    $("#text").blur();
    return true;
  },
  changed: () => {
    const { card } = cards.open ?? {};
    story.asking(card !== undefined);
    app.classList.toggle("asking", card !== undefined);
    field.settle();
    if (card) sheet.close();                                        // it would look out from behind the question
    // The whole picture, because the button in question has a ring around it; beside the card where that lies on the picture.
    if (card === "confirm") stage.fit(true, layout.name !== "flat" ? 0.5 : cards.left ? 1 : 0);
    else if (!card && app.classList.contains("large")) stage.fill();
    else if (!card) stage.straighten();
    render();
  },
});
const voice = new Voice({ talking: (yes) => talk.mute(yes) });
const talk = new Talk($("#talk"), link, { changed: talkChanged, level: hear, note, refused: noMicrophone });
const sheet = new Sheet($("#sheet"), $("#more"));
const pairing = new Pairing($("#pairing"), (code) => link.pair(code));
const awake = new Awake();
const layout = new Layout(app, $("#dock"), () => {
  cards.settle();
  render();
});
const field = new Field($("#text"), $("#send"), { send: request });

// ---------------------------------------------------------------- what the computer tells

function live(welcome) {
  Object.assign(S, { device: welcome.device, idle: welcome.idle_s, usage: welcome.usage });
  speak(welcome.language);
  pairing.hide();
  screen.startOver();
  link.send("start", { video: screen.useJpeg ? "jpeg" : "h264", run: story.run, since: story.newest });
  render();
  keepPage();
}

/** From now on the page also opens when the computer does not answer, see sw.js. The one script address that this page
 *  may ever put together is that one: the browser makes sure of it (Trusted Types). */
let kept = false;
function keepPage() {
  if (kept || !navigator.serviceWorker) return;
  kept = true;
  const policy = window.trustedTypes?.createPolicy("khubin", { createScriptURL: () => "/sw.js" });
  navigator.serviceWorker.register(policy ? policy.createScriptURL("") : "/sw.js").catch((e) => console.info("the page is not kept", e));
}

let dismissed = "";                 // the problem that they have closed
function message(m) {
  switch (m.t) {
    case "state":
      Object.assign(S, { state: m.state, text: m.text, sub: String(m.sub ?? "") });
      if (m.state === "thinking") S.said = "";
      if (m.state !== "error") dismissed = "";
      if (m.state === "error" && m.text === dismissed) break;       // they have closed it; it comes again with every new line
      if (m.state === "paused" || m.state === "error") {
        cards.show({ card: m.state, id: m.state, title: m.text, detail: S.sub });
        if (m.state === "error") voice.say(`${m.text}. ${S.sub}`);
      } else {
        cards.close("paused");
        cards.close("error");
      }
      break;
    case "words":
      Object.assign(S, { words: m.text, wait: m.wait });
      if (m.text) signAt = Date.now();
      break;
    case "story":
      told(m);
      break;
    case "pointer":
      stage.point(m.x, m.y, follow);
      return;
    case "card":
      if (!cards.show(m, stage.onTheRight)) return;
      if (layout.keyboard) wait();  // they are writing something, and may not even see it
      voice.say([m.title, m.card === "confirm" ? m.detail.split("\n")[0] : ""].join(" "));
      requestAnimationFrame(() => setTimeout(() => { if (cards.open?.id === m.id) link.sendInOrder("seen", { id: m.id }); }, SEEN));
      break;
    case "close":
      cards.close(m.id);
      break;
    case "mic":
      talk.cut(m.why === "no_sound" ? "mic_no_sound" : "");           // otherwise the core says why
      break;
    case "usage":
      S.usage = m;
      return;
    case "language":
      speak(m.code);
      break;
    case "hint":
      if (m.by) field.put(story.untyped(m.by));
      note(m.key);
      return;
    case "stopped":
      over("stop_waits");
      return;
    default:                        // from a newer Khubin, and the page is about to load itself again
      return;
  }
  render();
}

function told(m) {
  const lost = story.take(m);
  if (cards.open) story.asking(true);
  if (lost.length) {                // typed just before the line broke: it never arrived
    if (!field.text) field.put(lost.at(-1));
    note("not_sent");
  }
  if (m.missed) return;
  for (const { kind, text } of m.items) {
    if (!text || (kind !== "say" && kind !== "end")) continue;
    voice.say(text);
    S.said = text;
  }
}

/** The line is in another state. Only when it is live can anything be asked of the computer. */
function phase(name, detail) {
  if (name === "live" && S.phase !== "live") over("not_sent", "stop_waits");
  Object.assign(S, { phase: name, detail });
  if (name !== "live") {
    cards.close();
    sheet.close();
    Object.assign(S, { words: "", wait: false });
    if (!TROUBLES[name]?.keep) {    // somebody else may be looking at this screen now: leave nothing on it
      screen.clear();
      story.clear();
      Object.assign(S, { state: "idle", text: "", sub: "", said: "" });
    }
  }
  if (name === "unpaired") pairing.show(detail);
  else if (name === "connecting" || name === "live") pairing.waiting(name === "connecting");
  else pairing.hide();
  render();
}

// ---------------------------------------------------------------- what the person does

/** Something written: a request, or the answer to a question. Returns whether it is on its way. */
function request(text) {
  const by = crypto.randomUUID();
  const { card, id } = cards.open ?? {};
  if (!(card === "ask" ? link.send("reply", { id, text, by }) : link.send("submit", { text, by }))) {
    note("not_sent");
    return false;
  }
  story.typed(text, by);
  voice.hush();
  if (navigator.maxTouchPoints > 0) $("#text").blur();              // the keyboard would cover what happens now
  return true;
}

/** They begin to say or write something, or to read what is about to go ahead by itself: it has to wait for them. */
function wait() {
  const { open } = cards;
  if (open?.goes_ahead && !open.waits) open.waits = link.send("draft");
}

for (const what of ["focus", "input"]) $("#text").addEventListener(what, wait);

function stop() {
  const sent = link.stop();         // before anything else
  voice.hush();
  talk.cut();
  if (!sent) note("stop_waits");
  $("#stop").classList.add("pressed");
  setTimeout(() => $("#stop").classList.remove("pressed"), 180);
}

let toldAt = 0;
let signAt = Date.now();            // the last sign of somebody at the page; other clocks stand still while a phone sleeps
/** Somebody is at the page. Without such a sign it locks itself after a while. */
function here() {
  signAt = Date.now();
  if (signAt - toldAt < HERE || !link.send("here")) return;
  toldAt = signAt;
  render();
}

/** Seconds since the last of these signs. */
function quiet() { return (Date.now() - signAt) / 1000; }

// While there is a line, the computer locks the page when nobody is there. Otherwise what it shows would stay readable.
setInterval(() => { if (TROUBLES[S.phase]?.keep && quiet() > S.idle) link.lock(); }, 1000);

$("#stop").addEventListener("pointerdown", (e) => {                 // not first when the finger is lifted
  if (e.button === 0) stop();
});
$("#stop").addEventListener("click", (e) => { if (e.detail === 0) stop(); });       // a keyboard or a screen reader
$("#again").addEventListener("click", () => link.retry());
$("#more").addEventListener("click", () => (sheet.open === "menu" ? sheet.close() : openMenu()));
$("#note").addEventListener("click", () => { $("#note").hidden = true; });

document.addEventListener("pointerdown", here, true);
document.addEventListener("keydown", here, true);
document.addEventListener("click", (e) => {
  voice.unlock();
  if (e.detail > 0) document.activeElement?.closest("button")?.blur();              // the space bar is for talking, not for pressing it again
});
document.addEventListener("gesturestart", (e) => e.preventDefault());               // Safari: only the picture can be enlarged
document.addEventListener("visibilitychange", () => {
  if (document.hidden) {
    talk.leave();
    voice.hush();
    link.left();
    return;
  }
  if (quiet() > S.idle) link.lock();                                // nothing of what it showed then stays on the screen
  here();
  if (S.phase === "locked") link.retry();
  else link.cameBack();
});

// ---- the picture

$("#fit").addEventListener("click", () => stage.fit());
$("#follow").addEventListener("click", () => setWish("follow", !follow));
$("#large").addEventListener("click", () => {
  const large = app.classList.toggle("large");
  layout.measure();
  if (large) stage.fill();
  else stage.fit(false);
});
$("#turn").addEventListener("click", () => {
  layout.turn(!layout.turned);
  stage.fit(false);
});
$("#write").addEventListener("click", () => {
  if (layout.turned) layout.turn(false);                            // the phone's keyboard comes the other way up
  else app.classList.add("writing");
  $("#text").focus();
});
$("#text").addEventListener("blur", () => app.classList.remove("writing"));

function setWish(name, yes) {
  wishes.set(name, yes);
  if (name === "follow") follow = yes;
  else {
    voice.on = yes;
    talk.keepOpen = !yes;           // an open microphone makes iPhones play everything else quietly
    if (yes) {
      voice.unlock();
      voice.say(t("speak_sample"));
      if (language() === "th" && !voice.has("th")) note("speak_no_thai");
    }
  }
  render();
}

function openMenu() {
  sheet.show("menu", menuParts({
    speak: voice.on, speakPossible: voice.possible, follow, usage: S.usage, rtt: link.rtt, device: S.device, set: setWish,
    forget: () => {
      sheet.close();
      link.send("forget");
    },
  }));
}

// ---- the keyboard of a Mac

let escapedAt = -Infinity;
let space = false;
document.addEventListener("keydown", (e) => {
  if (e.isComposing || S.phase !== "live") return;
  const busy = document.activeElement?.matches("textarea, input, button, [tabindex]");
  if (e.key === "Escape") {
    if (performance.now() - escapedAt < ESC_ESC) stop();
    escapedAt = performance.now();
  } else if (e.code === "Space" && !busy && !e.repeat) {
    space = true;
    talk.down();
  } else if (e.key.length === 1 && e.code !== "Space" && !busy && !e.metaKey && !e.ctrlKey && !e.altKey) {
    $("#text").focus();             // the letter itself still arrives there
  }
  if (e.code === "Space" && !busy) e.preventDefault();
});
const letGo = (e) => {
  if (!space || (e.type === "keyup" && e.code !== "Space")) return;
  space = false;
  talk.up();
};
document.addEventListener("keyup", letGo);
addEventListener("blur", letGo);    // in another window nobody tells us when the key goes up

// ---------------------------------------------------------------- the microphone

function talkChanged() {
  if (talk.state === "opening") {
    voice.hush();
    wait();
  }
  if (talk.state === "off") levels.fill(0);
  render();
}

function noMicrophone(why) {
  if (why === "refused") sheet.show("help", micHelp(() => sheet.close()));
  else note(why === "insecure" ? "insecure" : `mic_${why}`);
}

const BARS = 5;
const levels = Array(BARS).fill(0);
let heardAt = 0;
/** How loud it is, about 50 times a second. The middle bar is this moment; the others follow it outwards. */
function hear(v) {
  if (talk.state !== "on") return;  // the last moment after the button was let go
  levels[0] = Math.max(v, levels[0]);
  if (performance.now() - heardAt < 70) return;
  heardAt = performance.now();
  const bars = $("#talk .wave").children;
  for (let i = 0; i < BARS; i += 1) bars[i].style.setProperty("--v", (0.14 + 0.86 * levels[Math.abs(i - 2)]).toFixed(2));
  now.level(v);
  levels.copyWithin(1, 0);
  levels[0] = 0;
}

// ---------------------------------------------------------------- what is shown

let noteTimer = 0;
/** A short sentence above the dock. Always returns false, for "that did not work". */
function note(key) {
  const box = $("#note");
  lay(box, t(key));
  box.dataset.key = key;
  box.hidden = false;
  clearTimeout(noteTimer);
  noteTimer = setTimeout(() => { box.hidden = true; }, key === "stop_waits" ? 60000 : 3500 + 55 * box.textContent.length);
  return false;
}

/** What one of these notes says is not true any more. */
function over(...keys) {
  if (keys.includes($("#note").dataset.key)) $("#note").hidden = true;
}

function speak(code) {
  if (code === language()) return;
  setLanguage(code);
  story.redraw();
  if (cards.open) cards.show(cards.open);
  shown.clear();
}

const shown = new Map();            // what stands where, so that nothing is built again without need
function differs(place, what) {
  if (shown.get(place) === what) return false;
  shown.set(place, what);
  return true;
}

function render() {
  const live_ = S.phase === "live";
  const listening = talk.state === "on";
  const busy = live_ && BUSY.has(S.state);
  // Beside the keyboard of a phone on its side there is no room for a card, but for its question.
  now.show({ ...S, listening, guiding: cards.open?.card === "guide", asked: layout.name === "flat" && layout.keyboard && cards.open?.title });
  story.words(S.words, listening && !busy ? t("speak_now") : "", S.wait);
  const trouble = TROUBLES[S.phase];
  app.classList.toggle("off", !live_);
  app.classList.toggle("shut", !live_ && !trouble?.keep);
  app.classList.toggle("busy", busy);
  $("#stop").classList.toggle("hot", busy || talk.state !== "off");

  const answering = cards.open?.card === "ask";
  app.classList.toggle("answering", answering);
  if (differs("talk", `${talk.state}${talk.held}${answering}`)) {
    const { state, held } = talk;
    $("#talk").className = state === "off" ? "" : state;
    $("#talk").setAttribute("aria-pressed", String(state !== "off"));
    $("#talk .wave").replaceChildren(...(state === "on" ? levels.map(() => el("i")) : [icon("mic", 28)]));
    $("#talk .wave").querySelectorAll("i").forEach((bar, i) => bar.style.setProperty("--i", i));
    $("#talk b").textContent = t({ off: answering ? "talk_answer" : "talk", opening: "talk_opening", on: held ? "talk_let_go" : "talk_end" }[state]);
    $("#talk small").textContent = { off: t("talk_hold"), opening: "", on: t("talk_on") }[state];
  }
  $("#again").hidden = live_ || S.phase === "connecting" || S.phase === "retrying";
  $("#talk").hidden = !$("#again").hidden;
  if (trouble && differs("again", S.phase)) $("#again").textContent = t(trouble.button ?? "retry");

  $("#text").placeholder = t(answering ? "write_answer" : busy ? "write_more" : "write");
  $("#follow").setAttribute("aria-pressed", String(follow));
  if (differs("turn", String(layout.turned))) label($("#turn"), t(layout.turned ? "turn_back" : "turn"));
  $("#turn").hidden = !layout.turned && (layout.name !== "tall" || !matchMedia("(pointer: coarse)").matches);
  const large = app.classList.contains("large");
  if (differs("large", String(large))) {
    $("#large").replaceChildren(icon(large ? "shrink" : "expand", 22));
    label($("#large"), t(large ? "small" : "large"));
  }

  cover();
  subtitle();
  awake.want(live_ && (busy || talk.state !== "off" || quiet() < TOUCHED));
  const waits = live_ && (S.state === "confirm" || S.state === "ask");
  document.title = waits ? `${t("waiting")} · Khubin` : "Khubin";
}

/** Over the picture: why there is none, or none that lives. */
function cover() {
  const trouble = TROUBLES[S.phase];
  const waiting = S.phase === "live" && !screen.shown;
  if (!differs("cover", `${S.phase}${S.detail}${waiting}`)) return;
  const box = $("#cover");
  box.className = waiting || S.phase === "retrying" ? "soon" : "";
  if (waiting) box.replaceChildren(el("p", { text: t("picture_waiting") }));
  else if (trouble?.text) {
    const here = S.phase === "taken" && S.detail === S.device;                       // not another device, only another tab
    const why = el("p", { lines: t(here ? "taken_here_text" : trouble.text, S.phase === "locked" ? Math.round(S.idle / 60) : S.detail) });
    box.replaceChildren(icon(trouble.icon, 30), ...(trouble.keep ? [] : [el("h2", { text: t(here ? "taken_here" : S.phase) })]), why);
  }
  else box.replaceChildren();
}

/** Where the conversation has no room, its last sentence stands on the picture for a while. */
let subtitleTimer = 0;
function subtitle() {
  const box = $("#subtitle");
  const text = S.words ? S.words + (S.wait ? " …" : "") : S.said;                  // …: still being worked on, as the dots in the conversation say
  if (box.dataset.text === text) return;
  box.dataset.text = text;
  box.textContent = text;
  box.hidden = !text;
  clearTimeout(subtitleTimer);
  if (text && !S.words) subtitleTimer = setTimeout(() => { box.hidden = true; }, Math.min(25000, Math.max(6000, 2000 + 60 * text.length)));
}

// ---------------------------------------------------------------- begin

setLanguage(document.documentElement.lang);
fillIcons();
story.redraw();
voice.on = wishes.get("speak");
talk.keepOpen = !voice.on;
layout.measure();
setInterval(render, 30000);         // the phone's screen may go dark again some time after the last touch

/** The code from the QR code. It must not stay in the address, where histories and screenshots would keep it. */
function codeFromAddress() {
  const found = location.hash.includes("pair=") ? codeIn(location.hash) : "";
  history.replaceState(null, "", location.pathname);
  return found;
}

const code = codeFromAddress();
if (!window.isSecureContext || !crypto.subtle) phase("insecure", "");
else {
  screen.prepare().then(() => link.begin(code));
  addEventListener("hashchange", () => {                            // scanned while the page was open already
    const another = codeFromAddress();
    if (another) link.begin(another);
  });
}
