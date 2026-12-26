// Which of the three arrangements fits: "tall" (a phone held upright), "wide" (a Mac or iPad) or "flat" (a phone on its
// side). And how much room the on-screen keyboard leaves: iPhones lay it over the page without telling the style sheet.

const KEYBOARD = 120;               // px: when so much is suddenly missing, it is the keyboard
const SHORT = 600;                  // px: with less a long question and the picture do not fit one above the other

export class Layout {
  name = "";
  keyboard = false;
  short = false;                    // a small phone, or the keyboard has taken most of the room
  turned = false;                   // drawn on its side by ourselves, for phones whose rotation is locked
  #app;
  #changed;
  #width = 0;
  #tallest = 0;                     // height without the keyboard, for this width

  /** changed(): the arrangement is another one, or the room is. */
  constructor(app, dock, changed) {
    this.#app = app;
    this.#changed = changed;
    const measure = () => this.measure();
    visualViewport.addEventListener("resize", measure);
    visualViewport.addEventListener("scroll", measure);
    addEventListener("resize", measure);
    document.addEventListener("focusin", measure);
    document.addEventListener("focusout", measure);
    // The dock grows with what is being written; a question above it has to know what is left.
    new ResizeObserver(([dock]) => {
      app.style.setProperty("--dock", `${dock.borderBoxSize[0].blockSize}px`);
      changed();
    }).observe(dock);
  }

  turn(yes) {
    this.turned = yes;
    this.measure();
  }

  measure() {
    const view = visualViewport;
    if (view.scale > 1.02) return;                      // enlarged by hand: leave everything where it is
    const [w, h] = [Math.round(view.width), Math.round(view.height)];
    const touch = navigator.maxTouchPoints > 0;
    const writing = document.activeElement?.matches("textarea, input:not([type=checkbox])") ?? false;
    if (w !== this.#width || !touch) this.#tallest = 0;
    this.#width = w;
    this.#tallest = Math.max(this.#tallest, h, document.documentElement.clientHeight);      // the last knows it when the phone was turned with the keyboard open
    // It takes a moment to go after the field was left. Until then nothing may move, least of all below the finger that left it.
    this.keyboard = touch && (writing || this.keyboard) && this.#tallest - h > KEYBOARD;
    if (this.turned && w > this.#tallest) this.turned = false;          // now the phone itself lies on its side

    const [across, down] = this.turned ? [this.#tallest, w] : [w, this.#tallest];
    this.name = down < 480 && across > down ? "flat" : across >= 880 && across > down * 1.05 ? "wide" : "tall";
    this.short = this.name !== "flat" && h < SHORT;
    const style = this.#app.style;
    style.setProperty("--w", `${w}px`);
    style.setProperty("--h", `${h}px`);
    style.setProperty("--top", `${Math.round(view.offsetTop)}px`);
    for (const name of ["tall", "wide", "flat"]) this.#app.classList.toggle(name, name === this.name);
    this.#app.classList.toggle("turned", this.turned);
    this.#app.classList.toggle("keyboard", this.keyboard);
    this.#changed();
  }
}
