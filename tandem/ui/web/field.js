"use strict";
// A text field that grows with its text. Enter gives the text away, Shift+Enter starts a new line, and Esc only leaves.

const LINE = 24;

const ruler = $("#ruler");
/** How wide a text is, in css px. */
function widthOf(text, size = 15, weight = 400) {
  ruler.style.fontSize = size + "px";
  ruler.style.fontWeight = weight;
  ruler.textContent = text;
  return Math.ceil(ruler.getBoundingClientRect().width);
}

class Field {
  /** most: lines before it scrolls. send(text), leave(), change() are called with the person's keys. */
  constructor(box, { most, send, leave, change, past = null }) {
    Object.assign(this, { box, most, send, leave, change, past });
    this.back = 0;                                  // how many requests back in the past we are; 0 is the draft itself
    this.draft = "";
    box.addEventListener("input", () => {
      this.back = 0;
      change();
    });
    box.addEventListener("keydown", (e) => this.key(e));
  }

  get text() { return this.box.value; }

  /** Put a text in, with the caret behind it. */
  put(text) {
    this.box.value = text;
    this.box.setSelectionRange(text.length, text.length);
    this.box.scrollTop = this.box.scrollHeight;
    this.change();
  }

  /** Lay the text out in this width. Returns the number of lines that show. */
  fit(width) {
    const { box } = this;
    box.style.width = width + "px";
    box.style.height = LINE + "px";
    const lines = Math.max(1, Math.round(box.scrollHeight / LINE)), shown = Math.min(lines, this.most);
    box.style.height = shown * LINE + "px";
    box.classList.toggle("long", lines > shown);
    return shown;
  }

  give() {
    const text = this.text.trim();
    if (!text) return;
    if (this.past && this.past.at(-1) !== text) this.past.push(text);
    this.past?.splice(0, this.past.length - 50);
    this.back = 0;
    this.draft = "";
    this.box.value = "";
    this.send(text);
  }

  key(e) {
    if (e.isComposing || e.keyCode === 229) return;             // the key belongs to the input method
    const plain = !e.shiftKey && !e.ctrlKey && !e.altKey && !e.metaKey;
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      e.stopPropagation();
      if (!e.repeat) this.give();
    } else if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      this.leave();
    } else if (e.key === "ArrowUp" && plain && this.past && this.older()) {
      e.preventDefault();
    } else if (e.key === "ArrowDown" && plain && this.back && this.newer()) {
      e.preventDefault();
    }
  }

  /** The request before this one. Only from an empty field, the start of the draft, or another old request. */
  older() {
    const atStart = this.box.selectionStart === 0 && this.box.selectionEnd === 0;
    if (!this.back && !atStart) return false;
    if (this.back >= this.past.length) return this.back > 0;
    if (!this.back) this.draft = this.text;
    this.recall(this.back + 1);
    return true;
  }

  newer() {
    this.recall(this.back - 1);
    return true;
  }

  recall(back) {
    this.back = back;
    this.put(back ? this.past.at(-back) : this.draft);
  }
}
