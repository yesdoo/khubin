// Pairing: the one time that this device and the computer get to know each other.

import { $, lay, mark } from "./dom.js";
import { isHomeScreenApp } from "./keys.js";
import { t } from "./words.js";

const SIGNS = "ABCDEFGHJKMNPQRSTVWXYZ23456789";     // the same as in access.py: no I, L, O, U, 0 or 1
const LENGTH = 8;

/** The code in whatever was typed or pasted: small letters, gaps, or the whole address from the QR code. */
export function codeIn(text) {
  const from = text.split("pair=").at(-1).toUpperCase();
  return [...from].filter((c) => SIGNS.includes(c)).join("").slice(0, LENGTH);
}

export class Pairing {
  #box;
  #code;
  #button;
  #problem;

  /** pair(code) */
  constructor(box, pair) {
    this.#box = box;
    this.#code = $("#code", box);
    this.#button = $("#pair", box);
    this.#problem = $(".problem", box);
    $(".signet", box).append(mark(64));
    if (isHomeScreenApp()) $("[data-t=pair_how]", box).dataset.t = "pair_how_app";   // it has to be paired by itself, and a camera never leads here
    const go = () => {
      const code = codeIn(this.#code.value);
      if (code.length < LENGTH || this.#button.disabled) return;
      this.#say("");
      this.waiting(true);
      pair(code);
    };
    this.#button.addEventListener("click", go);
    this.#code.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
    this.#code.addEventListener("input", () => {
      const field = this.#code;
      const code = codeIn(field.value);
      // What is no part of a code disappears; with a Thai keyboard that is every letter, and they have to know why.
      this.#say(/[^\s\p{P}A-Z0-9]/iu.test(field.value.split("pair=").at(-1)) ? t("pair_letters") : "");
      // Only while they write at the end: otherwise the caret would jump away from where they correct something.
      if (field.selectionStart === field.value.length) field.value = code.length > 4 ? `${code.slice(0, 4)} ${code.slice(4)}` : code;
      this.#button.disabled = code.length < LENGTH;
    });
  }

  /** why: a key of words.js after "pair_", or nothing the first time */
  show(why) {
    this.#box.hidden = false;
    this.waiting(false);
    this.#say(why ? t(`pair_${why}`) : "");
    if (why) this.#code.value = "";
    this.#button.disabled = codeIn(this.#code.value).length < LENGTH;
  }

  hide() {
    this.#box.hidden = true;
    this.#code.value = "";
  }

  waiting(yes) {
    this.#box.classList.toggle("busy", yes);
    this.#code.disabled = this.#button.disabled = yes;
    this.#button.textContent = t(yes ? "pairing" : "pair");
  }

  #say(text) {
    lay(this.#problem, text);
  }
}
