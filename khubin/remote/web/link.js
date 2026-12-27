// The line to the computer: signing in, coming back after a break, finding out why there is no answer, and Stop.

import * as keys from "./keys.js";
import { Uplink } from "./uplink.js";

const WAITS = [0.2, 0.7, 1.5, 3, 5, 8, 12];     // seconds before the next try
const LOOK = 1000;                              // ms between two looks at the line ...
const BEAT = 2000;                              // ... and between two questions whether the computer is still there
const WEAK = 3500;                              // no sign of it for so long: the signal is weak
const LOST = 13000;                             // and now the line is dead (a full picture can take a few seconds)
const PATIENCE = 8000;                          // for connecting and signing in
const DOUBT = 2500;                             // meanwhile we begin to look for the reason
const STOP_LATE = 900;                          // no answer to Stop for so long: the person has to know that it goes on
const STOP_PATIENCE = 2500;                     // for the answer to Stop, before we try over a new line ...
const LEAST_PATIENCE = 1000;                    // ... or sooner, where answers normally come quickly
const STOP_KEPT = 120000;                       // a Stop that could not be sent is still meant for this long

export class Link {
  rtt = 0;
  phase = "connecting";                         // live | connecting | retrying | offline | asleep | closed | stranger |
                                                // locked | taken | blocked | unpaired
  #on;
  #ws = null;
  #live = false;
  #weak = false;
  #device;
  #fresh = null;                                // keys that are being paired
  #code = "";
  #nonce = "";                                  // of this line: what is signed for it counts nowhere else
  #tries = 0;
  #heard = 0;
  #beatAt = 0;
  #stopAt = 0;
  #timers = {};
  #voice = new Uplink((bytes) => this.#ws.send(bytes));

  /** on: {phase(name, detail), live(welcome), message(m), picture(buffer), unsaved(), broken(): this line has ended, also when
   *  the next one follows without a word, unheard(), unstopped(), quiet() -> seconds since somebody gave a sign of being at
   *  the page} */
  constructor(on) {
    this.#on = on;
    addEventListener("online", () => this.cameBack());
    setInterval(() => this.#beat(), LOOK);
  }

  /** Signed in, and not just being closed. */
  get #ready() { return this.#live && this.#ws.readyState === WebSocket.OPEN; }

  /** ms after which a line that does not answer is taken for dead. */
  get #patience() { return this.rtt ? Math.min(STOP_PATIENCE, Math.max(LEAST_PATIENCE, 5 * this.rtt)) : STOP_PATIENCE; }

  /** Somebody has pressed Stop, and the computer does not know it yet. */
  get #stopWaits() { return this.#stopAt > 0 && performance.now() - this.#stopAt < STOP_KEPT; }

  /** Begin with the key this device has, or with a code from the address. */
  async begin(code) {
    this.#code = code;
    this.#device = await keys.load().catch(() => undefined);
    if (this.#device || code) this.#open();
    else this.#set("unpaired");
  }

  pair(code) {
    this.#code = code;
    this.retry();
  }

  /** Now, because the person asked for it. */
  retry() {
    this.#tries = 0;
    this.#set("connecting");
    this.#open();
  }

  /** Returns whether it is on its way. */
  send(what, more = {}) {
    if (!this.#ready) return false;
    this.#ws.send(JSON.stringify({ t: what, ...more }));
    return true;
  }

  /** 20 ms of voice. False when the line is too weak for it. */
  sound(packet) { return !this.#ready || this.#voice.push(packet); }

  /** The same as send, but in its place between the sounds: what was said before arrives before. */
  sendInOrder(what, more = {}) {
    if (!this.#ready) return false;
    this.#voice.then(() => this.send(what, more));
    return true;
  }

  /** What is being said is broken off: as little of it as possible shall arrive, and none of it counts. */
  breakOff() {
    this.#voice.drop();
    return this.sendInOrder("listen", { on: false, dropped: true });
  }

  /** Stop, whatever the state of the line. True when it is on its way; otherwise it goes first once we are connected. */
  stop() {
    this.#stopAt = performance.now();
    this.#voice.clear();
    if (this.#ready) {
      this.#sendStop();
      return true;
    }
    if (this.phase !== "unpaired") this.retry();
    return false;
  }

  #sendStop() {
    this.send("stop");
    this.#later("late", Math.max(STOP_LATE, 2 * this.rtt), () => this.#on.unstopped());
    this.#later("stop", this.#patience, () => { this.#tries = 0; this.#open(); });
  }

  /** Answer a question: "true", "false" or "all". Signed, for exactly the words that were shown. */
  async decide(card, word) {
    const sig = await keys.sign(this.#device.key, `decide|${this.#nonce}|${card.id}|${await keys.fingerprint(card)}|${word}`);
    return this.send("answer", { id: card.id, word, sig });
  }

  /** Nobody has been here for long. Without a line the computer cannot tell us so. */
  lock() {
    this.#hangUp();
    this.#set("locked");
  }

  /** The page is out of sight. */
  left() {
    this.#voice.hurry();
    this.send("hide");
  }

  /** The person looks at the page again, or the network is back. A phone may have cut the line without telling us. */
  cameBack() {
    if (document.hidden) return;
    if (this.#live) {
      const before = this.#heard;
      this.send("back");
      this.#beatAt = performance.now();
      this.send("beat");
      this.#later("check", this.#patience, () => { if (this.#heard === before) { this.#tries = 0; this.#open(); } });
    } else if (["retrying", "connecting", "offline", "asleep", "closed", "stranger"].includes(this.phase)) {
      this.#tries = 0;
      this.#open();
    }
  }

  // ---------------------------------------------------------------- one connection

  #later(name, ms, act) {
    clearTimeout(this.#timers[name]);
    this.#timers[name] = setTimeout(act, ms);
  }

  #set(phase, detail = "") {
    this.phase = phase;
    this.#on.phase(phase, detail);
  }

  #hangUp() {
    for (const name in this.#timers) clearTimeout(this.#timers[name]);
    if (this.#live) this.#on.broken();
    if (this.#voice.reset()) this.#on.unheard();
    const ws = this.#ws;
    this.#ws = null;
    this.#live = this.#weak = false;
    if (ws && ws.readyState < WebSocket.CLOSING) ws.close();
  }

  #open() {
    this.#hangUp();
    const ws = new WebSocket(location.origin.replace(/^http/, "ws") + "/ws");
    ws.binaryType = "arraybuffer";
    this.#ws = ws;
    this.#heard = performance.now();
    // Strictly one after another, also when handling one message takes a while; the end of the line is one of them.
    let chain = Promise.resolve();
    const next = (act) => {
      chain = chain.then(() => ws === this.#ws && act()).catch((e) => {
        console.error("message", e);
        if (ws === this.#ws) this.#again();
      });
    };
    ws.onmessage = ({ data }) => {
      this.#heard = performance.now();
      next(() => (typeof data === "string" ? this.#take(ws, JSON.parse(data)) : this.#on.picture(data)));
    };
    ws.onclose = (e) => next(() => this.#closed(e.code, e.reason));
    this.#later("patience", PATIENCE, () => this.#again());
    this.#later("doubt", DOUBT, () => this.#findOut());
  }

  #take(ws, m) {
    switch (m.t) {
      case "hello":
        return this.#signIn(ws, m);
      case "paired":
        return this.#paired(m);
      case "ok":
        return this.#signedIn(m);
      case "beat":
        this.rtt = Math.round(performance.now() - this.#beatAt);
        return undefined;
      case "got":
        return this.#voice.confirmed();
      case "stopped":
        this.#stopAt = 0;
        for (const name of ["late", "stop"]) clearTimeout(this.#timers[name]);
        return this.#on.message(m);
      default:
        return this.#on.message(m);
    }
  }

  async #signIn(ws, { nonce, build }) {
    this.#nonce = nonce;
    if (build !== document.documentElement.dataset.build && sessionStorage.getItem("build") !== build) {
      sessionStorage.setItem("build", build);           // Khubin was updated while this page was open
      if (this.#code) location.hash = `pair=${this.#code}`;
      location.reload();
      return;
    }
    let m;
    if (this.#device) {
      const { id, key } = this.#device;
      const quiet = this.#stopWaits ? 0 : Math.round(10 * this.#on.quiet()) / 10;       // whoever brings a Stop must get in
      m = { t: "auth", id, sig: await keys.sign(key, `auth|${location.origin}|${id}|${nonce}`), quiet };
    } else {
      this.#fresh = await keys.create();
      const { key, shared } = this.#fresh;
      m = { t: "pair", code: this.#code, key: shared, name: keys.deviceName(), sig: await keys.sign(key, `pair|${location.origin}|${nonce}`) };
    }
    if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(m));
  }

  async #paired({ id }) {
    this.#device = { id, key: this.#fresh.key };
    this.#fresh = null;
    try {
      await keys.save(id, this.#device.key);
      navigator.storage?.persist?.();                   // or Safari may throw the key away after a week without a visit
    } catch {
      this.#on.unsaved();
    }
  }

  #signedIn(m) {
    this.#live = true;
    this.#tries = Math.min(this.#tries, 2);             // it works; when it keeps breaking, nobody should wait longer each time
    this.#code = "";
    clearTimeout(this.#timers.patience);
    clearTimeout(this.#timers.doubt);
    this.#later("steady", 10000, () => { this.#tries = 0; });
    if (this.#stopWaits) this.#sendStop();
    this.#set("live");
    this.#on.live(m);
    if (document.hidden) this.send("hide");
  }

  async #closed(code, why) {
    this.#hangUp();
    if (code === 4401 && why === "unknown") {
      this.#device = undefined;
      await keys.forget().catch(() => {});
      if (this.#code) return this.#open();              // scanned a new code: use it now
      return this.#set("unpaired", "unknown");
    }
    if (code === 4401 && (why === "code" || why === "full")) return this.#set("unpaired", why === "full" ? "full" : "wrong");
    if (code === 4403) {
      this.#device = undefined;
      await keys.forget().catch(() => {});
      return this.#set("unpaired", "removed");
    }
    if (code === 4408) return this.#set("locked");
    if (code === 4409) return this.#set("taken", why);
    if (code === 4429 && why === "wait") return this.#set("blocked");
    if (code === 4410) this.#set("closed");
    return this.#again();
  }

  // ---------------------------------------------------------------- coming back

  #again() {
    this.#hangUp();
    if (["live", "connecting"].includes(this.phase)) this.#set("retrying");
    if (document.hidden) return;                        // we try when the person looks at the page again
    const wait = WAITS[Math.min(this.#tries, WAITS.length - 1)] * (800 + Math.random() * 400);
    this.#tries += 1;
    if (this.#tries >= 2) this.#findOut();
    this.#later("again", wait, () => this.#open());
  }

  /** Why is there no answer? `tailscale serve` answers in place of a Khubin that is not running. */
  async #findOut() {
    let why = "asleep";
    if (!navigator.onLine) why = "offline";
    else {
      try {
        const { status } = await fetch("/alive", { cache: "no-store", signal: AbortSignal.timeout(4000) });
        why = status === 403 ? "stranger" : status >= 500 ? "closed" : "retrying";
      } catch { /* no answer at all */ }
    }
    if (this.#live || ["locked", "taken", "blocked", "unpaired"].includes(this.phase)) return;
    if (this.phase === "closed" && why === "asleep") return;        // it told us itself when it closed
    if (this.phase === "connecting" && why === "retrying") return;  // it is only slow
    if (this.phase !== why) this.#set(why);
  }

  #beat() {
    if (!this.#live || document.hidden) return;
    const now = performance.now();
    const silent = now - this.#heard;
    if (silent > LOST) return this.#again();
    if ((silent > WEAK) !== this.#weak) {
      this.#weak = !this.#weak;
      this.#set("live", this.#weak ? "weak" : "");
    }
    if (now - this.#beatAt < BEAT - LOOK / 2) return;
    this.#beatAt = now;
    this.send("beat");
  }
}
