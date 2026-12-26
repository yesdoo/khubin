// The voice on its way to the computer. On a weak signal it has to wait, and then it waits here and not in the line, where
// Stop would stand in the queue behind it. So only a little of it is on its way at any time: the computer confirms every
// message, and by how much longer that takes than for a message that had the line for itself, we know how full the line is.

import { half } from "./half.js";

const PACKET = 320;                 // bytes in 20 ms, see mic-worklet.js
const HALF = 163;                   // the same in half the size, see half.js
const BEHIND = 30;                  // packets waiting (0.6 s): from then on they go out like that
const PAIR = 2;                     // packets in one message at least, unless something else has to follow the first one
const TOGETHER = 960;               // bytes in one at most: few large messages cost a weak signal less than many small ones
const LEAST = 960;                  // bytes on their way at the same time, however weak the signal is ...
const START = 2560;                 // ... before we know how good it is ...
const MOST = 32000;                 // ... and however good
const QUEUE = 120;                  // ms that anything else may have to wait in the line
const HOPELESS = 500;               // packets waiting: 10 s of voice

export class Uplink {
  #send;
  #waiting = [];                    // packets, and what has to be done between two of them
  #flying = [];                     // messages that are not confirmed yet
  #out = 0;                         // bytes in them
  #room = START;                    // how many may be out
  #quickest = Infinity;             // ms until the confirmation, with nothing else in the line

  /** send(bytes): puts them into the line. */
  constructor(send) {
    this.#send = send;
  }

  /** 20 ms of voice. False when so much is waiting that it makes no sense to go on. */
  push(packet) {
    this.#waiting.push(packet);
    this.#go();
    return this.#waiting.length < HOPELESS;
  }

  /** Do this as soon as everything that was said before is on its way. */
  then(act) {
    this.#waiting.push(act);
    this.#go();
  }

  /** The computer has received the next message. */
  confirmed() {
    if (!this.#flying.length) return;
    const { at, size, line } = this.#flying.shift();
    this.#out -= size;
    const took = performance.now() - at;
    // The second: it was alone and took that long, so the way itself is longer now, for example from Wi-Fi to mobile data.
    if (took < this.#quickest || (line === size && took > this.#quickest + QUEUE)) this.#quickest = took;
    const queue = took - this.#quickest;
    if (queue > QUEUE) this.#room = Math.max(LEAST, Math.min(this.#room, line * (this.#quickest + QUEUE) / took));
    else if (queue < 0.75 * QUEUE && this.#waiting.length >= PAIR) this.#room = Math.min(MOST, this.#room + size / 2);
    this.#go();
  }

  /** The sentence that is being spoken shall not arrive. Those before it are complete. */
  drop() { this.#waiting.splice(this.#waiting.findLastIndex((w) => typeof w === "function") + 1); }

  /** Nothing that waits shall arrive. */
  clear() { this.#waiting = []; }

  /** The phone may put the page to sleep at any moment: out with everything, however full the line is. */
  hurry() { this.#go(true); }

  /** There is a new line. Returns whether some of the voice was lost with the old one. */
  reset() {
    const lost = this.#out > 0 || this.#waiting.length > 0;
    this.#waiting = [];
    this.#flying = [];
    this.#out = 0;
    this.#room = START;
    this.#quickest = Infinity;
    return lost;
  }

  #go(all = false) {
    while (this.#waiting.length) {
      const act = this.#waiting.findIndex((w) => typeof w === "function");
      if (act === 0) {
        this.#waiting.shift()();
        continue;
      }
      const small = this.#waiting.length > BEHIND;
      const one = small ? HALF : PACKET;
      const room = all ? TOGETHER : Math.min(TOGETHER, this.#room - this.#out);
      const n = Math.min(act < 0 ? this.#waiting.length : act, Math.floor(room / one));
      if (n < 1 || (n < PAIR && act !== 1 && !all)) return;
      const message = new Uint8Array(1 + n * one);
      message[0] = small ? 3 : 2;
      this.#waiting.splice(0, n).forEach((packet, i) => message.set(small ? half(packet) : new Uint8Array(packet), 1 + i * one));
      this.#out += message.length;
      this.#flying.push({ at: performance.now(), size: message.length, line: this.#out });
      this.#send(message);
    }
  }
}
