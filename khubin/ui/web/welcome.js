"use strict";
// The window of the first five minutes. What is shown, and in which order, is decided in core/first_run.py; card.js gives it its shape.

const press = (what, value = "") => T.send("welcome", { do: what, value });
let page = null;

const LANGUAGES = [["th", "ไทย"], ["en", "English"]];

function heading() {               // "top" is a name of the browser itself
  const dots = el("div.dots", { role: "img", "aria-label": page.n ? `${page.n} / ${page.of}` : "" },
    ...Array.from({ length: page.n ? page.of : 0 }, (_, i) => el(`i${i + 1 < page.n ? ".past" : i + 1 === page.n ? ".here" : ""}`)));
  const languages = el("div.choice.bar", { role: "radiogroup" }, ...LANGUAGES.map(([code, name]) =>
    el("button", { type: "button", role: "radio", lang: code, "aria-checked": String(code === page.language), text: name, on: { click: () => press("language", code) } })));
  $("#top").replaceChildren(mark(28), dots, languages);
}

/** instead: what the main button does as long as something is typed. */
function foot(instead = null) {
  const main = instead ?? (page.request ? null : page.main);    // with a request, that itself is the button
  $("#foot").replaceChildren(
    page.other ? el("button.quiet", { type: "button", text: page.other.text, on: { click: () => press(page.other.do) } }) : el("span"),
    main ? el("button.word.accent", { type: "button", text: main.text, on: { click: main.act ?? (() => press(main.do)) } }) : el("span"));
}

T.on("words", ({ words, language, keys }) => setWords(words, language, keys));
T.on("welcome", (now) => {
  if (!now.step) return;                                        // all done: the window is about to close
  const before = page;
  page = now;
  document.documentElement.lang = page.language;
  if (sameCard(before, page)) {
    if (page.progress) $(".loading").replaceWith(loading(page.progress));
    return;
  }
  heading();
  if (before?.examples && page.examples && before.title === page.title) return;          // do not take the field away from somebody who writes in it
  $("#card").replaceChildren(el("h1", { lines: page.title }), ...cardParts(page, press, foot));
  foot();
  if (before?.title !== page.title) $("#page").scrollTop = 0;
  $(".card .few, .card .trouble")?.scrollIntoView({ block: "nearest" });        // the news: in a small window it may lie below the edge
});

/** The plain command was understood. */
T.on("scroll", ({ direction, next }) => {
  const list = $(".examples");
  if (!list) return;
  list.scrollBy({ top: (direction === "up" ? -1 : 1) * 84, behavior: calm.matches ? "auto" : "smooth" });
  $("#foot").lastChild.replaceWith(el("button.word.accent", { type: "button", text: next, on: { click: () => press("tried") } }));
});

// Whoever comes back from the browser with a key only has to paste it.
const write = () => { if (!document.activeElement?.matches("input")) ([...document.querySelectorAll(".wish input")].find((x) => !x.value) ?? $(".wish input"))?.focus(); };
addEventListener("focus", write);
$("#foot").addEventListener("click", write);

T.on("theme", setColours);
fonts.then(() => T.send("ready"));
