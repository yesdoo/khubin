// The live picture: H.264 through the browser's own video decoder where it has one, JPEG where not. Every picture is
// painted the moment it is there, and the computer is told so: it sends no third one before the first of two is painted.

const HEAD = 18;                    // bytes: kind, key, number, time, width, height (see HEAD in video.py)
const JPEG = 1;
const STUCK = 3000;                 // ms without a painted picture while some are waiting: this decoder does not work
const CODEC = "avc1.640028";        // High profile, level 4.0

export class Screen {
  useJpeg = false;
  shown = false;                    // whether there is a picture at all
  #canvas;
  #paper;
  #on;
  #decoder = null;
  #waiting = new Map();             // number -> when it came
  #askedAt = -Infinity;
  #failures = 0;
  #watch = 0;

  /** on: {painted(n), lost(), hopeless(), size(w, h)} */
  constructor(canvas, on) {
    this.#canvas = canvas;
    this.#paper = canvas.getContext("2d", { alpha: false, desynchronized: true });
    this.#on = on;
  }

  /** Find out what this browser can show. */
  async prepare() {
    try {
      const { supported } = await VideoDecoder.isConfigSupported({ codec: CODEC, codedWidth: 1920, codedHeight: 1080, optimizeForLatency: true });
      this.useJpeg = !supported;
    } catch {
      this.useJpeg = true;
    }
  }

  async picture(buffer) {
    const head = new DataView(buffer);
    const [kind, key, n] = [head.getUint8(0), head.getUint8(1) === 1, head.getUint32(2)];
    const data = new Uint8Array(buffer, HEAD);
    if (kind === JPEG) {
      const image = await createImageBitmap(new Blob([data], { type: "image/jpeg" }));
      this.#paint(image, image.width, image.height, n);
      return;
    }
    if (!this.#decoder) {
      if (!key) {
        this.#askForKey();
        return;
      }
      this.#open(data);
    }
    this.#waiting.set(n, performance.now());
    this.#decoder.decode(new EncodedVideoChunk({ type: key ? "key" : "delta", timestamp: n * 1000, data }));
    clearTimeout(this.#watch);
    this.#watch = setTimeout(() => this.#check(), STUCK);
  }

  /** The line is new, or the page was hidden: the next picture stands on its own. */
  startOver() {
    clearTimeout(this.#watch);
    if (this.#decoder && this.#decoder.state !== "closed") this.#decoder.close();
    this.#decoder = null;
    this.#waiting.clear();
    this.#askedAt = performance.now();
  }

  /** Leave nothing of the desktop on the glass. */
  clear() {
    this.startOver();
    this.shown = false;
    this.#paper.fillRect(0, 0, this.#canvas.width, this.#canvas.height);
  }

  #open(data) {
    const decoder = new VideoDecoder({
      output: (frame) => {
        const n = frame.timestamp / 1000;
        if (decoder !== this.#decoder) return frame.close();
        this.#waiting.delete(n);
        this.#failures = 0;
        return this.#paint(frame, frame.displayWidth, frame.displayHeight, n);
      },
      error: (e) => {
        if (decoder !== this.#decoder) return;
        console.warn("picture", e);
        this.#failed();
      },
    });
    decoder.configure({ codec: codecOf(data), optimizeForLatency: true });
    this.#decoder = decoder;
  }

  #askForKey() {
    if (performance.now() - this.#askedAt < 1500) return;       // it is on its way
    this.#askedAt = performance.now();
    this.#on.lost();
  }

  #failed() {
    this.#failures += 1;
    this.startOver();
    if (this.#failures >= 3) {
      this.useJpeg = true;
      this.#on.hopeless();
    } else {
      this.#on.lost();
    }
  }

  #check() {
    const first = Math.min(...this.#waiting.values());
    if (!document.hidden && performance.now() - first >= STUCK - 50) {
      this.#failures = 3;                                       // it swallows pictures without a word: do not wait again
      this.#failed();
    }
  }

  #paint(source, width, height, n) {
    if (this.#canvas.width !== width || this.#canvas.height !== height || !this.shown) {
      this.#canvas.width = width;
      this.#canvas.height = height;
      this.shown = true;
      this.#on.size(width, height);
    }
    this.#paper.drawImage(source, 0, 0);
    source.close();
    this.#on.painted(n);
  }
}

/** The exact kind of H.264 stands in the first bytes of a complete picture, after the mark 0 0 1 and a type of 7. */
function codecOf(data) {
  for (let i = 0; i < Math.min(data.length - 6, 200); i += 1) {
    if (data[i] === 0 && data[i + 1] === 0 && data[i + 2] === 1 && (data[i + 3] & 31) === 7) {
      return "avc1." + [...data.subarray(i + 4, i + 7)].map((b) => b.toString(16).padStart(2, "0")).join("");
    }
  }
  return CODEC;
}
