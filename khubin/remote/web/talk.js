// The talk button: tap it, speak, tap again; or hold it down while speaking. Everything that can end the listening
// (the person, the phone, the line, the computer) comes together here.

import { Mic, NoMicrophone } from "./mic.js";

const HOLD = 400;                   // ms: whoever presses longer than this wants to talk only while they hold it
const TAIL = 250;                   // ms that are still sent afterwards: people let go while the last word is not over

export class Talk {
  state = "off";                    // off | opening | on
  held = false;                     // it lasts as long as the button is held down
  #link;
  #on;
  #mic;
  #press = null;
  #pressedAt = -Infinity;
  #hold = 0;
  #tail = 0;

  /** on: {changed(), level(0..1), note(key), refused(why)} */
  constructor(button, link, on) {
    this.#link = link;
    this.#on = on;
    this.#mic = new Mic({
      packet: (sound) => link.sound(sound) || this.cut("mic_weak"),
      level: on.level,
      silence: () => on.note("mic_silence"),
      lost: (why) => this.cut(why === "silenced" ? "mic_silenced" : "mic_ended"),
    });
    button.addEventListener("pointerdown", (e) => {
      if (e.button !== 0 || !e.isPrimary) return;
      button.setPointerCapture(e.pointerId);
      this.down();
    });
    for (const end of ["pointerup", "pointercancel"]) button.addEventListener(end, (e) => e.isPrimary && this.up());
    button.addEventListener("click", () => {
      if (performance.now() - this.#pressedAt < 700) return;        // the end of a press that has been dealt with
      this.down();                                                  // a keyboard or a screen reader
      this.up();
    });
    button.addEventListener("contextmenu", (e) => e.preventDefault());
  }

  /** The microphone stays open between two sentences, unless something else needs the phone's sound in between. */
  set keepOpen(yes) { this.#mic.keepOpen = yes; }

  /** The page itself speaks: the computer must not take that for the person. */
  mute(yes) { this.#mic.mute(yes); }

  down() {
    this.#pressedAt = performance.now();
    this.#press = { finishes: this.state !== "off" };
    if (this.#press.finishes) return;
    this.#hold = setTimeout(() => {
      this.held = true;
      this.#on.changed();
    }, HOLD);
    this.begin();
  }

  up() {
    const press = this.#press;
    if (!press) return;
    this.#press = null;
    this.#pressedAt = performance.now();
    clearTimeout(this.#hold);
    if (press.finishes) {
      this.finish();
      return;
    }
    if (this.state === "opening") this.#mic.wake();                 // for Safari only the end of a touch is one
    // Let go before the microphone was open (the browser may have asked for permission): that counts as a tap.
    if (this.held && this.state === "on") this.finish();
    this.held = false;
    this.#on.changed();
  }

  async begin() {
    if (this.#tail) {                                               // the last sentence is not over yet: go on with it
      clearTimeout(this.#tail);
      this.#tail = 0;
      this.#set("on");
      return;
    }
    if (this.state !== "off") return;
    this.#set("opening");
    try {
      if (!(await this.#mic.open()) || this.state !== "opening") return;
    } catch (e) {
      this.#set("off");
      if (!(e instanceof NoMicrophone)) throw e;
      this.#on.refused(e.why);
      return;
    }
    if (!this.#link.sendInOrder("listen", { on: true })) {
      this.cut("mic_line");
      return;
    }
    this.#mic.start();
    this.#set("on");
  }

  /** The person has said it. */
  finish() {
    if (this.state === "on") {
      this.#tail = setTimeout(() => this.#said(), TAIL);
    } else {
      this.#mic.close();
    }
    this.#set("off");
  }

  /** That was the end of the sentence, and it was meant to be. */
  #said() {
    clearTimeout(this.#tail);
    this.#tail = 0;
    this.#mic.close();
    this.#link.sendInOrder("listen", { on: false });
  }

  /** It ends now, for a reason that the person should hear of (`why`: a key of words.js), or because of Stop. They have
   *  not finished, so the computer must not act on it: "send it ... no, wait" without its last words would be a yes. */
  cut(why = "") {
    clearTimeout(this.#hold);
    this.#press = null;
    if (this.#tail) this.#said();                                   // here they had finished a moment ago
    if (this.state === "off") return;
    this.#mic.close();
    this.#link.breakOff();
    this.#set("off");
    if (why) this.#on.note(why);
  }

  /** The page is out of sight: no microphone, not even a shut one. */
  leave() {
    this.cut("mic_left");
    this.#mic.off();
  }

  #set(state) {
    if (state === "off") this.held = false;
    if (state === this.state) return;
    this.state = state;
    this.#on.changed();
  }
}
