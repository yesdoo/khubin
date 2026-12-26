// The microphone of this device. It opens with a touch and stays open for a while between two sentences, so that the next
// one starts without a gap; no sound leaves this file while the gate is shut. Phones take the microphone away for a call,
// for Siri or for another app, each in its own way: whatever happens, we notice, stop, and say so.

const STAYS_OPEN = 60000;           // ms after a sentence; then it is really off, and with it the sign that the phone shows
const TOO_QUIET = 1500;             // ms without a packet: the system has stopped the sound without telling anybody
const DEAD = 150;                   // packets of perfect silence (3 s): no microphone is ever that quiet
const PATIENCE = 4000;              // ms for the sound to start flowing once the microphone was allowed

/** why: refused | none | busy | failed | insecure */
export class NoMicrophone extends Error {
  constructor(why, cause) {
    super(why, { cause });
    this.why = why;
  }
}

const REASONS = {
  NotAllowedError: "refused", SecurityError: "refused", NotFoundError: "none", OverconstrainedError: "none", NotReadableError: "busy",
};

export class Mic {
  keepOpen = true;                  // false: switch it off after every sentence
  #on;
  #context = null;
  #module = null;
  #connecting = null;
  #stream = null;
  #node = null;
  #wanted = false;
  #listening = false;
  #heardAt = 0;
  #deadFor = 0;
  #timers = {};

  /** on: {packet(sound), level(0..1), lost(why), silence()}; why: silenced | ended */
  constructor(on) {
    this.#on = on;
  }

  /** Open it. Has to be called from a touch or a key. False when close() came in between; throws NoMicrophone. */
  async open() {
    this.#wanted = true;
    clearTimeout(this.#timers.off);
    if (!navigator.mediaDevices?.getUserMedia) throw new NoMicrophone("insecure");
    this.wake();
    if (!this.#stream) await (this.#connecting ??= this.#connect().finally(() => { this.#connecting = null; }));
    await this.#flowing();
    return this.#wanted;
  }

  /** Browsers start sound only in a touch, and some count only its end as one. */
  wake() {
    if (!this.#context) {
      this.#context = new AudioContext({ latencyHint: "interactive" });
      this.#module = this.#context.audioWorklet.addModule(new URL("mic-worklet.js", import.meta.url).href);
      this.#module.catch(() => {});                     // whoever waits for it will hear of it
      this.#context.addEventListener("statechange", () => this.#changed());
    }
    if (this.#context.state !== "running") this.#context.resume().catch(() => {});
  }

  /** Let the sound out, beginning with the last moment before now. */
  start() {
    if (!this.#node) return;
    this.#listening = true;
    this.#deadFor = 0;
    this.#heardAt = performance.now();
    this.#node.port.postMessage("open");
    clearInterval(this.#timers.watch);
    this.#timers.watch = setInterval(() => {
      if (performance.now() - this.#heardAt > TOO_QUIET) this.#lose("ended");
    }, 500);
  }

  /** While the page speaks by itself, the computer hears silence instead of our own voice. */
  mute(yes) {
    if (this.#listening) this.#node.port.postMessage(yes ? "mute" : "open");
  }

  /** The sentence is over, or it was not meant. */
  close() {
    this.#wanted = this.#listening = false;
    clearInterval(this.#timers.watch);
    this.#node?.port.postMessage("shut");
    clearTimeout(this.#timers.off);
    if (this.keepOpen) this.#timers.off = setTimeout(() => this.off(), STAYS_OPEN);
    else this.off();
  }

  /** Really off. */
  off() {
    this.#wanted = this.#listening = false;
    for (const name in this.#timers) clearTimeout(this.#timers[name]);
    const [stream, node, context] = [this.#stream, this.#node, this.#context];
    this.#stream = this.#node = this.#context = null;
    if (node) node.port.onmessage = null;
    for (const track of stream?.getTracks() ?? []) track.stop();
    context?.close().catch(() => {});                   // a context that was interrupted once may stay silent for good
  }

  async #connect() {
    const context = this.#context;
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        // The recogniser is used to noise, and hears a voice worse when a browser has taken the noise away around it.
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: false, autoGainControl: true },
      });
      await this.#module;
    } catch (e) {
      for (const track of stream?.getTracks() ?? []) track.stop();
      this.off();
      throw new NoMicrophone(REASONS[e.name] ?? "failed", e);
    }
    if (context !== this.#context || !this.#wanted) {   // called off while the browser was still asking
      for (const track of stream.getTracks()) track.stop();
      return;
    }
    this.#stream = stream;
    const [track] = stream.getAudioTracks();
    track.addEventListener("ended", () => this.#lose("ended", stream));
    track.addEventListener("mute", () => this.#lose("silenced", stream));
    const node = new AudioWorkletNode(context, "microphone", { channelCount: 1, channelCountMode: "explicit" });
    node.port.onmessage = ({ data }) => this.#packet(data);
    this.#node = node;
    context.createMediaStreamSource(stream).connect(node);
    node.connect(context.destination);                  // it plays nothing; but what leads nowhere is not run everywhere
    this.wake();                                        // Safari lets a page start sound while it records
  }

  /** Wait until the context runs: only then does sound arrive. */
  async #flowing() {
    const until = performance.now() + PATIENCE;
    while (this.#wanted && this.#context && this.#context.state !== "running") {
      if (performance.now() > until) {
        this.off();
        throw new NoMicrophone("failed");
      }
      await new Promise((go) => setTimeout(go, 30));
    }
  }

  #packet({ sound, level, dead }) {
    if (!this.#listening) return;
    this.#heardAt = performance.now();
    this.#deadFor = dead ? this.#deadFor + 1 : 0;
    if (this.#deadFor === DEAD) this.#on.silence();
    this.#on.packet(sound);
    this.#on.level(level);
  }

  #changed() {
    // "interrupted" is Safari's word for a call or another app; the others say "suspended"
    if (this.#listening && this.#context && this.#context.state !== "running") this.#lose("silenced");
  }

  #lose(why, stream = this.#stream) {
    if (!stream || stream !== this.#stream) return;
    const told = this.#listening;
    this.off();
    if (told) this.#on.lost(why);
  }
}
