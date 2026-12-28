// The capsule at the top, the same one as on the desktop: in a few words what is going on, or what is in the way.

import { el, icon, mark } from "./dom.js";
import { t } from "./words.js";

const WAITING = new Set(["paused", "confirm", "ask"]);
export const BUSY = new Set(["thinking", "acting", ...WAITING]);

// Why the page cannot be used right now. `keep`: what it shows may stay on the screen meanwhile.
export const TROUBLES = {
  connecting: { keep: true },
  unpaired: {},                     // the page for pairing covers it
  retrying: { icon: "offline", text: "retrying_text", keep: true },
  offline: { icon: "offline", text: "offline_text", keep: true },
  asleep: { icon: "moon", text: "asleep_text", keep: true },
  closed: { icon: "power", text: "closed_text", keep: true },
  locked: { icon: "lock", text: "locked_text", button: "unlock" },
  taken: { icon: "phone", text: "taken_text", button: "take_over" },
  stranger: { icon: "shield", text: "stranger_text" },
  blocked: { icon: "shield", text: "blocked_text" },
  insecure: { icon: "shield", text: "insecure_text" },
};

export class Now {
  #box;
  #sign = el("span.sign", {}, el("i.halo"), mark(24));
  #words = el("b");
  #step = el("small.step");

  constructor(box) {
    this.#box = box;
    box.prepend(this.#sign, el("div.line", { role: "status" }, this.#words, this.#step));
  }

  /** guiding: a spot on the screen waits for the person's click. asked: the question, when it can be read nowhere else. wait: they have
   *  said something that is still being worked on. */
  show({ phase, detail, state, text, sub, wait, listening, guiding, asked }) {
    const live = phase === "live";
    const waiting = live && !wait && (WAITING.has(state) || guiding);
    const { icon: name, words, step = "" } = live ? asked ? { words: asked } : happening(state, text, sub, listening)
      : TROUBLES[phase].keep ? { icon: TROUBLES[phase].icon, words: t(phase) } : { words: "Khubin" };       // large words below say the rest
    this.#box.className = [live ? state : phase, detail, listening && "hearing", (BUSY.has(state) || wait) && live && !waiting && "busy",
      phase === "connecting" && "busy", waiting && "waiting"].filter(Boolean).join(" ");
    this.#sign.lastElementChild.replaceWith(name ? icon(name, 22) : mark(24));
    if (this.#words.textContent !== words) {
      this.#words.textContent = words;
      this.#words.getAnimations().forEach((a) => a.cancel());
      this.#words.animate([{ opacity: 0, transform: "translateY(5px)" }, { opacity: 1, transform: "none" }], { duration: 160, easing: "cubic-bezier(.4,0,.2,1)" });
    }
    this.#step.textContent = detail === "weak" ? t("weak") : step;
  }

  /** In silence the disc is as large as the mark: any smaller, it looks like a stain between the arrowheads. */
  level(v) { this.#box.style.setProperty("--level", (1 + 0.3 * v).toFixed(2)); }
}

function happening(state, text, sub, listening) {
  switch (state) {
    case "thinking":
    case "acting":
      return { words: text || t("working"), step: /^\d+$/.test(sub) ? t("step", sub) : "" };
    case "paused":
      return { words: text };
    case "confirm":
    case "ask":
      return { words: t("waiting") };
    case "error":
      return { icon: "alert", words: t("failed") };
    case "done":                                        // a whole sentence stands in the conversation
      if (!listening) return text === t("stopped") ? { icon: "stop", words: text } : { icon: "check", words: t("done") };
      // falls through
    default:
      return { words: listening ? t("talk_on") : t("ready") };
  }
}
