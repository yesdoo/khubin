// The microphone, off the main thread: whatever rate the device has becomes 16,000 samples a second, mono, in packets of
// 20 ms, each with its loudness. While the gate is shut the last 400 ms are kept, so that the first syllable is there when
// somebody starts to talk the moment they touch the button.
//
// A sample is sent with 8 bits, on a logarithmic scale of loudness (mu-law): half of what it would be otherwise, and the
// recogniser understands it as well. See sound.py, which does the same the other way round.

const RATE = 16000;
const PACKET = 320;                 // samples, and bytes
const KEPT = 20;                    // packets
const PLACES = 320;                 // places between two samples; makes every rate that devices use come out exactly

class Microphone extends AudioWorkletProcessor {
  constructor() {
    super();
    this.gate = "shut";             // shut | open | mute (sends silence: the page itself is speaking)
    this.kept = [];
    this.packet = new Int8Array(PACKET);
    this.filled = 0;
    this.energy = 0;

    const ratio = sampleRate / RATE;
    this.step = Math.round(ratio * PLACES);
    this.half = Math.ceil(16 * Math.max(1, ratio));
    this.rows = lowPass(this.half, 0.92 * Math.min(1, 1 / ratio), this.step);
    this.sound = new Float32Array(8192);
    this.length = 0;                // samples waiting in `sound`
    this.place = this.half * PLACES;

    this.port.onmessage = ({ data }) => {
      this.gate = data;
      if (data === "open") for (const p of this.kept) this.port.postMessage(p, [p.sound]);
      this.kept = [];
    };
  }

  process([input]) {
    if (!input?.length) return true;                    // no microphone connected at the moment
    this.sound.set(input[0], this.length);              // one channel: the node mixes them, see mic.js
    this.length += input[0].length;

    const { half, sound } = this;
    let at = Math.floor(this.place / PLACES);
    while (at + half < this.length) {
      const row = this.rows.get(this.place - at * PLACES);
      let sum = 0;
      for (let i = 0; i < row.length; i += 1) sum += row[i] * sound[at - half + 1 + i];
      this.push(sum);
      this.place += this.step;
      at = Math.floor(this.place / PLACES);
    }
    const old = Math.min(at - half, this.length);       // what no later sample needs any more
    if (old > 2048) {
      sound.copyWithin(0, old, this.length);
      this.length -= old;
      this.place -= old * PLACES;
    }
    return true;
  }

  push(value) {
    const loud = Math.log1p(255 * Math.min(1, Math.abs(value))) / Math.log(256);
    this.packet[this.filled] = Math.round(127 * loud) * Math.sign(value);
    this.energy += value * value;
    this.filled += 1;
    if (this.filled < PACKET) return;
    const all = Math.sqrt(this.energy / PACKET);
    let p = { sound: this.packet.buffer, level: Math.max(0, Math.min(1, (20 * Math.log10(all + 1e-9) + 55) / 45)), dead: all === 0 };
    this.packet = new Int8Array(PACKET);
    this.filled = this.energy = 0;
    if (this.gate === "shut") {
      this.kept.push(p);
      if (this.kept.length > KEPT) this.kept.shift();
      return;
    }
    if (this.gate === "mute") p = { sound: new ArrayBuffer(PACKET), level: 0, dead: false };
    this.port.postMessage(p, [p.sound]);
  }
}

/** The filter that keeps tones above half the new rate from coming back as noise, worked out once for every place between
 *  two samples that can occur. */
function lowPass(half, cut, step) {
  const rows = new Map();
  for (let place = 0; !rows.has(place); place = (place + step) % PLACES) {
    const row = new Float32Array(2 * half);
    let sum = 0;
    for (let i = 0; i < row.length; i += 1) {
      const x = i - half + 1 - place / PLACES;
      const a = Math.PI * x;
      const window = 0.42 + 0.5 * Math.cos(a / half) + 0.08 * Math.cos(2 * a / half);
      row[i] = Math.abs(x) >= half ? 0 : window * (x === 0 ? cut : Math.sin(a * cut) / a);
      sum += row[i];
    }
    rows.set(place, row.map((c) => c / sum));
  }
  return rows;
}

registerProcessor("microphone", Microphone);
