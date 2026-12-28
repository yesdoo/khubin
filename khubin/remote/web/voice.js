// Answers read aloud, by the voices that the phone or Mac already has. Off until the person switches it on.

const THAI = /[฀-๿]/;
const LONGEST = 600;                // characters; nobody listens to more

export class Voice {
  #on;
  #turnedOn = false;
  #unlocked = false;
  #talking = 0;                     // sentences being read or waiting
  #round = 0;                       // sentences of an earlier round were cut off; their end no longer counts

  /** on: {talking(yes)} */
  constructor(on) {
    this.#on = on;
    this.possible = "speechSynthesis" in window;
    if (this.possible) speechSynthesis.getVoices();     // some browsers begin to load them only now
  }

  get on() { return this.#turnedOn; }

  set on(yes) {
    this.#turnedOn = yes && this.possible;
    if (!yes) this.hush();
  }

  /** Whether there is a voice for this language ("th" or "en"). Unknown while the list is still being loaded. */
  has(language) {
    const all = this.possible ? speechSynthesis.getVoices() : [];
    return all.length === 0 || all.some((v) => v.lang.toLowerCase().startsWith(language));
  }

  /** iPhones only speak after the first sentence was asked for in a touch: this one is empty. */
  unlock() {
    if (!this.#turnedOn || this.#unlocked) return;
    this.#unlocked = true;
    speechSynthesis.speak(new SpeechSynthesisUtterance(" "));
  }

  /** Read it after what is being read now. */
  say(text) {
    if (!this.#turnedOn || !text.trim()) return;
    const u = new SpeechSynthesisUtterance(text.slice(0, LONGEST));
    u.lang = THAI.test(text) ? "th-TH" : "en-US";
    u.voice = best(u.lang);
    const round = this.#round;
    u.onend = u.onerror = () => {
      if (round !== this.#round) return;
      this.#talking -= 1;
      if (!this.#talking) this.#on.talking(false);
    };
    this.#talking += 1;
    if (this.#talking === 1) this.#on.talking(true);
    speechSynthesis.speak(u);
  }

  /** Be quiet, now. */
  hush() {
    if (!this.possible) return;
    this.#round += 1;
    speechSynthesis.cancel();
    if (this.#talking) {
      this.#talking = 0;
      this.#on.talking(false);
    }
  }
}

/** The voice that sounds best: installed ones in better quality have it in their name. */
function best(lang) {
  const [short] = lang.split("-");
  const worth = (v) => (v.lang.replace("_", "-") === lang ? 4 : 0) + (/premium/i.test(v.name) ? 3 : /enhanced|siri/i.test(v.name) ? 2 : 0) + (v.localService ? 1 : 0);
  const fitting = speechSynthesis.getVoices().filter((v) => v.lang.toLowerCase().startsWith(short));
  return fitting.reduce((a, b) => (a && worth(a) >= worth(b) ? a : b), null);
}
