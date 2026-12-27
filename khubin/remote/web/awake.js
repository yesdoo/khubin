// Keeps the phone's screen on while somebody follows what happens.

export class Awake {
  #lock = null;
  #wanted = false;

  constructor() {
    // The phone takes the lock back whenever the page is out of sight.
    document.addEventListener("visibilitychange", () => this.#ask());
  }

  want(yes) {
    this.#wanted = yes;
    if (yes) this.#ask();
    else {
      this.#lock?.release();
      this.#lock = null;
    }
  }

  async #ask() {
    if (!this.#wanted || document.hidden || (this.#lock && !this.#lock.released) || !navigator.wakeLock) return;
    try {
      this.#lock = await navigator.wakeLock.request("screen");
      if (!this.#wanted) this.want(false);
    } catch (e) {
      console.info("the screen may go dark", e);        // for example with a low battery; everything works without it
    }
  }
}
