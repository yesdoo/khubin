// What comes up from the dock when asked for: the menu, and the way to a microphone that the browser has refused.

import { el, icon } from "./dom.js";
import { isHomeScreenApp } from "./keys.js";
import { language, t } from "./words.js";

export class Sheet {
  open = "";                        // name of what it shows
  #box;
  #button;

  constructor(box, button) {
    this.#box = box;
    this.#button = button;
    // A tap anywhere else puts it away, and still does what it was meant for: nobody should need two taps for Stop.
    document.addEventListener("pointerdown", (e) => {
      if (this.open && !e.target.closest("#sheet, #more")) this.close();
    }, true);
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && this.open) this.close(); });
  }

  show(name, parts) {
    this.open = name;
    this.#box.className = name;
    this.#box.replaceChildren(...parts.filter(Boolean));
    this.#box.hidden = false;
    this.#box.scrollTop = 0;
    this.#button.setAttribute("aria-expanded", name === "menu");
  }

  close() {
    this.open = "";
    this.#box.hidden = true;
    this.#button.setAttribute("aria-expanded", "false");
  }
}

const ua = navigator.userAgent;
const APPLE_TOUCH = /iPhone|iPad/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1);
const OTHER_THAN_SAFARI = /CriOS|FxiOS|EdgiOS|Chrome|Firefox/.test(ua);

/** what: {speak, speakPossible, follow, usage, rtt, device, set(name, yes), forget()} */
export function menuParts(what) {
  const { usage } = what;
  const used = typeof usage.used === "number" ? Math.round(Math.min(1, Math.max(0, usage.used)) * 100) : null;
  return [
    what.speakPossible ? toggle("speaker", "speak", "", what.speak, (yes) => what.set("speak", yes)) : null,
    toggle("follow", "follow", "follow_text", what.follow, (yes) => what.set("follow", yes)),
    el("hr"),
    row("wifi", t("live"), t("line_quality", what.device, what.rtt)),
    used == null ? null : meter(used, usage),
    APPLE_TOUCH && !isHomeScreenApp() && !OTHER_THAN_SAFARI ? row("share", t("home_tip"), t("home_tip_text")) : null,
    navigator.maxTouchPoints === 0 ? row("keyboard", t("keys")) : null,
    el("hr"),
    forget(what.forget),
  ];
}

const lines = (text, more) => el("span.lines", {}, el("span", { text }), more ? el("small", { text: more }) : null);

const row = (name, text, more) => el("div.row", {}, icon(name), lines(text, more));

function toggle(name, key, more, on, act) {
  const b = el("button.row", { type: "button", role: "switch", "aria-checked": String(on) }, icon(name), lines(t(key), more && t(more)), el("i.switch"));
  b.addEventListener("click", () => {
    const yes = b.getAttribute("aria-checked") !== "true";
    b.setAttribute("aria-checked", String(yes));
    act(yes);
  });
  return b;
}

function meter(used, { resets_at: at, warning }) {
  const bar = el("i");
  bar.style.width = `${used}%`;
  const when = at ? new Date(at * 1000).toLocaleString(language() === "th" ? "th-TH" : "en-GB",
    at * 1000 - Date.now() < 72e6 ? { hour: "2-digit", minute: "2-digit" } : { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "";
  return el(`div.row${warning ? ".near" : ""}`, {}, icon("clock"), el("span.lines", {}, el("span", { text: t("usage", used) }),
    el("span.meter", {}, bar), when ? el("small", { text: t("usage_resets", when) }) : null));
}

/** Asks once more in its own place: it cannot be undone from here. */
function forget(act) {
  let sure = false;
  const words = lines(t("forget"), t("forget_text"));
  return el("button.row.risky", {
    type: "button",
    on: {
      click: () => {
        if (sure) return act();
        sure = true;
        words.firstElementChild.textContent = t("forget_sure");
        return undefined;
      },
    },
  }, icon("trash"), words);
}

/** Where this browser hides the switch for the microphone. */
export function micHelp(close) {
  let steps = ["mic_other_1", "mic_other_2"];
  if (APPLE_TOUCH) {
    if (isHomeScreenApp()) steps = ["mic_home_1", "mic_home_2"];
    else if (OTHER_THAN_SAFARI) steps = ["mic_ios_other_1", "mic_ios_other_2", "mic_last"];
    else steps = ["mic_ios_1", "mic_ios_2", "mic_ios_3", "mic_last"];
  } else if (/Macintosh/.test(ua)) {
    steps = OTHER_THAN_SAFARI ? ["mic_mac_chrome_1", "mic_mac_chrome_2", "mic_mac_chrome_3", "mic_last"] : ["mic_mac_safari_1", "mic_mac_safari_2", "mic_last"];
  }
  return [
    el("div.title.careful", {}, el("span.sign", {}, icon("micoff")), el("h2", { lines: t("mic_refused") })),
    el("ol.help", {}, ...steps.map((key) => el("li", { lines: t(key) }))),
    el("div.choices", {}, el("button.word", { type: "button", text: t("close"), on: { click: close } })),
  ];
}
