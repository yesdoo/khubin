// Looking around in the picture: pinch, pan, double tap, wheel and trackpad; and following the AI's pointer.

const GLIDE = 380;                  // ms
const REST = 4000;                  // after the person moved the picture, leave it alone for this long

export class Stage {
  #stage;
  #film;
  #spot;
  #on;
  #w = 1920;
  #h = 1080;
  #scale = 1;                       // css px for one px of the picture
  #x = 0;
  #y = 0;
  #fitted = true;
  #fingers = new Map();
  #speed = { x: 0, y: 0, at: 0 };
  #coasting = 0;
  #tap = null;
  #movedAt = -Infinity;
  #gesture = 1;
  #last = [0.5, 0.5];               // where the AI acted last
  #lean = 0.5;                      // where a picture that is narrower than the stage stands: 0 left, 1 right

  /** on: {zoomed(yes), touched(), settled() -> whether the page has been here for a while, so that changes may glide} */
  constructor(stage, film, spot, on) {
    this.#stage = stage;
    this.#film = film;
    this.#spot = spot;
    this.#on = on;
    new ResizeObserver(() => this.#resized()).observe(stage);
    stage.addEventListener("pointerdown", (e) => this.#down(e));
    stage.addEventListener("pointermove", (e) => this.#move(e));
    for (const end of ["pointerup", "pointercancel"]) stage.addEventListener(end, (e) => this.#up(e));
    stage.addEventListener("wheel", (e) => this.#wheel(e), { passive: false });
    if (navigator.maxTouchPoints === 0) this.#trackpad();
  }

  size(w, h) {
    this.#w = w;
    this.#h = h;
    this.fit(false);
  }

  /** Whether the AI acted last in the right half of what can be seen. */
  get onTheRight() {
    return this.#x + this.#last[0] * this.#w * this.#scale > this.#stage.clientWidth / 2;
  }

  /** The whole screen, and `lean`: out of the way of what lies on one side of the stage. */
  fit(glide = true, lean = 0.5) {
    this.#lean = lean;
    this.#fitted = true;
    this.#set(this.#fit, 0, 0, glide);
  }

  /** Nothing is in the way any more. */
  straighten() {
    if (this.#lean !== 0.5) this.fit();
  }

  /** As large as fills the space, around the place where the AI acted last. */
  fill() {
    const [sw, sh] = [this.#stage.clientWidth, this.#stage.clientHeight];
    const scale = Math.max(sw / this.#w, sh / this.#h);
    const [x, y] = this.#last;
    this.#set(scale, sw / 2 - x * this.#w * scale, sh / 2 - y * this.#h * scale, true);
  }

  /** Show where the AI acts, as shares of the picture. `follow`: move the picture there too. */
  point(x, y, follow) {
    this.#last = [x, y];
    const [px, py] = [x * this.#w, y * this.#h];
    if (follow && performance.now() - this.#movedAt > REST && this.#fingers.size === 0) {
      const scale = Math.max(this.#fitted ? 0 : this.#scale, Math.min(1, Math.max(0.5, this.#fit * 1.6)), this.#fit);
      this.#fitted = false;
      this.#set(scale, this.#stage.clientWidth / 2 - px * scale, this.#stage.clientHeight / 2 - py * scale, true);
    }
    // The ring stays the same size however small the picture is: on a phone the pointer itself is hardly visible.
    const s = this.#spot;
    s.hidden = false;
    s.style.transform = `translate(${this.#x + px * this.#scale}px, ${this.#y + py * this.#scale}px)`;
    s.firstElementChild.animate([{ transform: "scale(.4)", opacity: 1 }, { transform: "scale(1)", opacity: 0.9, offset: 0.35 },
      { transform: "scale(1.25)", opacity: 0 }], { duration: 900, easing: "ease-out", fill: "both" });
  }

  // ---------------------------------------------------------------- the view

  get #fit() {
    return Math.min(this.#stage.clientWidth / this.#w, this.#stage.clientHeight / this.#h) || 0.1;
  }

  #set(scale, x, y, glide = false) {
    const fit = this.#fit;
    const [sw, sh] = [this.#stage.clientWidth, this.#stage.clientHeight];
    this.#scale = Math.min(Math.max(scale, fit), Math.max(fit * 6, 2.5));
    const [w, h] = [this.#w * this.#scale, this.#h * this.#scale];
    this.#x = w <= sw ? (sw - w) * this.#lean : Math.min(0, Math.max(sw - w, x));
    this.#y = h <= sh ? (sh - h) / 2 : Math.min(0, Math.max(sh - h, y));
    this.#film.style.transition = glide ? `transform ${GLIDE}ms cubic-bezier(.4,0,.2,1)` : "none";
    this.#film.style.transform = `translate(${this.#x}px, ${this.#y}px) scale(${this.#scale})`;
    if (!glide) this.#spot.hidden = true;
    this.#fitted = this.#scale < fit * 1.01;
    this.#on.zoomed(!this.#fitted);
  }

  #zoomAt(x, y, scale, glide = false) {
    const k = Math.min(Math.max(scale, this.#fit), Math.max(this.#fit * 6, 2.5)) / this.#scale;
    this.#set(this.#scale * k, x - (x - this.#x) * k, y - (y - this.#y) * k, glide);
  }

  #resized() {
    if (!this.#stage.clientWidth) return;               // hidden for a question that needs all the room
    if (this.#fitted) this.fit(this.#on.settled(), this.#lean);
    else this.#set(this.#scale, this.#x, this.#y);
  }

  /** Where on the stage. When the page is turned by us, the phone still reports places in its own upright way. */
  #at(e) {
    const r = this.#stage.getBoundingClientRect();
    return this.#stage.closest(".turned") ? { x: e.clientY - r.top, y: r.right - e.clientX } : { x: e.clientX - r.left, y: e.clientY - r.top };
  }

  // ---------------------------------------------------------------- fingers and mouse

  #touch() {
    this.#movedAt = performance.now();
    this.#on.touched();
  }

  #down(e) {
    if (e.target.closest("button")) return;
    this.#stage.setPointerCapture(e.pointerId);
    cancelAnimationFrame(this.#coasting);
    if (this.#film.style.transition !== "none") {               // catch it where it is, not where it was going
      const now = new DOMMatrix(getComputedStyle(this.#film).transform);
      this.#set(now.a, now.e, now.f);
    }
    const p = this.#at(e);
    this.#fingers.set(e.pointerId, p);
    this.#speed = { x: 0, y: 0, at: performance.now() };
    if (this.#fingers.size > 1) this.#tap = null;
    else if (this.#tap && e.timeStamp - this.#tap.at < 320 && Math.hypot(p.x - this.#tap.x, p.y - this.#tap.y) < 40) this.#tap = { ...p, second: true };
    else this.#tap = { ...p, first: true };
  }

  #move(e) {
    const before = this.#fingers.get(e.pointerId);
    if (!before) return;
    const p = this.#at(e);
    if (this.#fingers.size === 1) {
      const [dx, dy] = [p.x - before.x, p.y - before.y];
      if (this.#tap && Math.hypot(p.x - this.#tap.x, p.y - this.#tap.y) > 10) this.#tap = null;
      const now = performance.now();
      const dt = Math.max(1, now - this.#speed.at);
      this.#speed = { x: 0.6 * dx / dt + 0.4 * this.#speed.x, y: 0.6 * dy / dt + 0.4 * this.#speed.y, at: now };
      if (!this.#fitted) {
        this.#set(this.#scale, this.#x + dx, this.#y + dy);
        this.#touch();
      }
    } else {
      const other = [...this.#fingers].find(([id]) => id !== e.pointerId)[1];
      const middle = (a) => ({ x: (a.x + other.x) / 2, y: (a.y + other.y) / 2 });
      const [m0, m1] = [middle(before), middle(p)];
      const k = Math.hypot(p.x - other.x, p.y - other.y) / Math.max(1, Math.hypot(before.x - other.x, before.y - other.y));
      this.#x += m1.x - m0.x;
      this.#y += m1.y - m0.y;
      this.#zoomAt(m1.x, m1.y, this.#scale * k);
      this.#touch();
    }
    this.#fingers.set(e.pointerId, p);
  }

  #up(e) {
    if (!this.#fingers.delete(e.pointerId) || this.#fingers.size) return;
    if (this.#tap?.second) {
      this.#touch();
      if (this.#fitted) this.#zoomAt(this.#tap.x, this.#tap.y, Math.min(1, Math.max(this.#fit * 2.2, 0.5)), true);
      else this.fit();
      this.#tap = null;
    } else if (this.#tap) {
      this.#tap.at = e.timeStamp;                               // when the finger did it, not when a busy page heard of it
      this.#on.touched();
    } else if (performance.now() - this.#speed.at < 60) {
      this.#coast(performance.now());
    }
  }

  /** Let go while moving: it runs on a little. */
  #coast(before) {
    this.#coasting = requestAnimationFrame((now) => {
      const dt = Math.min(40, now - before);
      const s = this.#speed;
      s.x *= 0.995 ** dt;
      s.y *= 0.995 ** dt;
      if (this.#fitted || Math.hypot(s.x, s.y) < 0.02) return;
      this.#set(this.#scale, this.#x + s.x * dt, this.#y + s.y * dt);
      this.#coast(now);
    });
  }

  #wheel(e) {
    e.preventDefault();
    const p = this.#at(e);
    const unit = e.deltaMode === 1 ? 16 : 1;                    // some mice count lines
    if (e.ctrlKey || e.metaKey) this.#zoomAt(p.x, p.y, this.#scale * Math.exp(-e.deltaY * unit * 0.01));
    else if (!this.#fitted) this.#set(this.#scale, this.#x - e.deltaX * unit, this.#y - e.deltaY * unit);
    this.#touch();
  }

  /** Safari on a Mac reports a pinch on the trackpad in its own way. */
  #trackpad() {
    this.#stage.addEventListener("gesturestart", (e) => { e.preventDefault(); this.#gesture = 1; });
    this.#stage.addEventListener("gesturechange", (e) => {
      e.preventDefault();
      const p = this.#at(e);
      this.#zoomAt(p.x, p.y, this.#scale * (e.scale / this.#gesture));
      this.#gesture = e.scale;
      this.#touch();
    });
  }
}
