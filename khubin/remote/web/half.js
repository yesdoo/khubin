// Half the size once more, for a signal too weak even for 8 bits a sample: 4 bits, as the step from one sample to the next
// (like IMA ADPCM). How large a step is follows the sound: after a large one the next may be larger, after a small one
// smaller. Whole sentences are understood as well as before; of short commands the recogniser would miss a few, but those
// have arrived long before anything falls so far behind. See sound.py, which does the same the other way round.

const SAMPLES = 320;                // in a packet
const SIZE = 3 + SAMPLES / 2;       // bytes: the sample before the first step, how large a step is at that moment, the steps
const LOUD = Array.from({ length: 256 }, (_, i) => {
  const value = i > 127 ? i - 256 : i;
  return Math.sign(value) * Math.round((256 ** (Math.abs(value) / 127) - 1) / 255 * 32767);
});
const STEPS = Array.from({ length: 89 }, (_, i) => Math.round(7 * 1.1 ** i));
const NEXT = [-1, -1, -1, -1, 2, 4, 6, 8];

let size = 0;                       // of a step, as a place in STEPS; how loud it is changes little from packet to packet

/** A packet as the microphone made it -> the same sound in half the size. */
export function half(packet) {
  const loud = new Uint8Array(packet);
  const out = new Uint8Array(SIZE);
  let value = LOUD[loud[0]];
  new DataView(out.buffer).setInt16(0, value, true);
  out[2] = size;
  for (let i = 0; i < SAMPLES; i += 1) {
    const sample = LOUD[loud[i]];
    const step = STEPS[size];
    let away = Math.abs(sample - value);
    let way = step >> 3;
    let code = 0;
    for (const [bit, part] of [[4, step], [2, step >> 1], [1, step >> 2]]) {
      if (away < part) continue;
      code |= bit;
      away -= part;
      way += part;
    }
    const down = sample < value;
    value = Math.max(-32768, Math.min(32767, value + (down ? -way : way)));
    size = Math.max(0, Math.min(88, size + NEXT[code]));
    out[3 + (i >> 1)] |= (down ? code | 8 : code) << (i & 1 ? 4 : 0);
  }
  return out;
}
