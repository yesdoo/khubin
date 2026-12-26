// The text field: it grows with its text. Enter gives the text away, Shift+Enter starts a new line, Esc only leaves.

export class Field {
  #box;
  #button;
  #on;
  #past = [];                       // earlier requests, for the up arrow of a Mac; gone when the page is closed
  #back = 0;                        // how many of them back we are; 0 is the draft itself
  #draft = "";

  /** on: {send(text) -> whether it is on its way} */
  constructor(box, button, on) {
    this.#box = box;
    this.#button = button;
    this.#on = on;
    box.addEventListener("input", () => {
      this.#back = 0;
      this.#fit();
    });
    box.addEventListener("keydown", (e) => this.#key(e));
    button.addEventListener("click", () => this.give());
    // The button must not take the focus, or the phone puts its keyboard away and brings it back.
    button.addEventListener("pointerdown", (e) => e.preventDefault());
    this.#fit();
  }

  get text() { return this.#box.value; }

  /** The field may have become smaller: the line that is being written stays in sight. */
  settle() {
    if (this.#box.selectionEnd === this.text.length) this.#box.scrollTop = this.#box.scrollHeight;
  }

  /** Put a text in. `keyboard`: go on writing there. */
  put(text, keyboard = false) {
    this.#box.value = text;
    this.#fit();
    if (keyboard) this.#box.focus();
  }

  give() {
    const text = this.text.trim();
    if (!text || !this.#on.send(text)) return;
    if (this.#past.at(-1) !== text) this.#past.push(text);
    this.#past.splice(0, this.#past.length - 50);
    this.#back = 0;
    this.#draft = "";
    this.put("");
  }

  #fit() {
    const box = this.#box;
    box.style.height = "auto";
    box.style.height = `${box.scrollHeight}px`;         // max-height in the style sheet sets the end
    this.#button.disabled = !this.text.trim();
  }

  #key(e) {
    if (e.isComposing || e.keyCode === 229) return;     // the key belongs to the input method
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      if (!e.repeat) this.give();
    } else if (e.key === "Escape") {
      this.#box.blur();
    } else if (e.key === "ArrowUp" && !e.shiftKey && this.#box.selectionEnd === 0 && this.#back < this.#past.length) {
      e.preventDefault();
      if (!this.#back) this.#draft = this.text;
      this.#recall(this.#back + 1);
    } else if (e.key === "ArrowDown" && !e.shiftKey && this.#back) {
      e.preventDefault();
      this.#recall(this.#back - 1);
    }
  }

  #recall(back) {
    this.#back = back;
    this.put(back ? this.#past.at(-back) : this.#draft);
    this.#box.setSelectionRange(0, 0);                  // so that the next press goes further back
  }
}
