"use strict";
// Somebody who works for us and whom the person has chosen: the AI, and in voice.js the speech recognition. Which one is in use, what it has cost, a budget,
// and connecting others with the same page as in the start (card.js).

const dollars = (usd) => (usd > 0 && usd < 0.01 ? "< $0.01" : "$" + usd.toFixed(2));
/** key: by which the keyboard finds this button again when it has been drawn anew. */
const small = (words, does, { look = "", key } = {}) => el(`button.word.small${look}`, { type: "button", "data-key": key, on: { click: does } }, el("span", { text: words }));

/** Dollars for a month, empty for no limit. Taken when they leave the field, not at every digit. */
function money(change, explain) {
  let now = 0;
  const field = el("input", { ...PLAIN, type: "text", inputmode: "decimal", maxlength: 8, placeholder: t("ai_budget_none") });
  const show = (value) => {
    now = value;
    if (document.activeElement !== field) field.value = value ? String(value) : "";
  };
  const take = () => {
    const typed = field.value.trim().replace(/^\$/, "").replace(",", "."), usd = typed === "" ? 0 : Number(typed);
    const good = Number.isFinite(usd) && usd >= 0 && usd <= 10000;
    explain(good ? "" : t("ai_budget_wrong"));
    if (good && usd !== now) change(now = usd);
  };
  field.addEventListener("blur", take);
  enters(field, take);
  return { box: el("div.money", {}, el("span", { text: "$" }), field), show };
}

/** What the one in use has cost, and its budget where there can be one: {rows, show(w)}. */
function costs({ id, spent }, tell) {
  const sum = el("b"), sub = el("div.hint"), rows = [el("div.row", {}, el("div.name", {}, el("div.label", { text: t("ai_spent") }), sub), el("div.how", {}, sum))];
  let budget = null;
  if ("budget" in spent) {
    let r;
    budget = money((usd) => tell("budget", { way: id, usd }), (...how) => r.explain(...how));
    r = row(t("ai_budget"), t("ai_budget_sub"), budget);
    rows.push(r);
  }
  const show = ({ spent: { month, today, guessed, budget: most } }) => {
    sum.textContent = dollars(month);
    sub.textContent = t("ai_spent_sub", dollars(today)) + (guessed ? " " + t("ai_spent_guessed") : "");
    budget?.show(most);
  };
  return { rows, show };
}

/** Fill a part of the page, but only when what it shows has changed: news about something else must not take the field away in which they write. The keyboard
 *  stays on the button that it was on. */
function refresh(box, shown, make) {
  const now = JSON.stringify(shown);
  if (box.shown === now) return;
  box.shown = now;
  const at = box.contains(document.activeElement) ? document.activeElement.dataset.key : null;
  box.replaceChildren(...make());
  if (at) $(`[data-key="${at}"]`, box)?.focus({ preventScroll: true });
}

/** event: what the core calls it, also in S. name(w): what one of them is called, title(name): in the row of the one in use, hints(w): what is said of it there.
 *  change: on the button that shows the others, none: when there is nobody. more(w, tell): further rows about it, {rows, show(w)}. fixed(w): nobody can disconnect
 *  it. meanwhile: what happens while the one in use does not work. brief: only that one is shown, with the button for the others beside it, until they press
 *  it. listed(w): is it worth a row of its own when it is not in use? */
function chooser(event, { name = (w) => w.name, title = (words) => words, hints, change, none = "", more = () => null, fixed = () => false, meanwhile = "", brief = false, listed = () => true }) {
  const top = el("div"), rest = el("div"), said = el("p", { role: "status" }), below = el("div"), box = el("div", {}, top, rest, said, below);
  const tell = (what, p = {}) => T.send(event, { do: what, ...p });
  let leaving = "", wide = false, wanted = "", told = "", card = null, details = [];

  const press = (what, value = "") => {
    wanted = what === "way" ? value : "";
    T.send(event, { press: what, value });
  };
  const open = (on) => {
    wide = on;
    if (!on) press("cancel");                                   // what went wrong with somebody whom they do not take after all is over
    shown.show();                                               // the whole section: what does not belong here makes room
  };
  const leave = (w) => small(t(leaving === w.id ? "ai_leave_sure" : "ai_leave"), () => {
    if (leaving === w.id) tell("disconnect", { way: w.id });
    leaving = leaving === w.id ? "" : w.id;
    shown.show();
  }, { look: leaving === w.id ? ".danger" : "", key: "leave " + w.id });
  const about = (label, texts) => el("div.name", {}, el("div.label", { text: label }), ...texts.filter(Boolean).map((x) => el("div.hint", { lines: x })));
  const changes = () => small(change, () => open(true), { key: "change" });

  function inUse(w, trouble, opened) {
    const buttons = brief && !opened ? [trouble && small(t("ai_renew"), () => press("way", w.id), { key: "renew" }), changes()] : [!fixed(w) && leave(w)];
    details = [more(w, tell), w.spent && costs(w, tell)].filter(Boolean);
    const wrong = trouble ? [el("div.problem", { role: "alert", lines: trouble }), el("div.problem.calm", { lines: meanwhile })] : [];
    return group(el("div.row.used", {}, about(title(name(w)), hints(w)), el("div.how.pile", {}, ...buttons.filter(Boolean)), ...wrong), ...details.flatMap((x) => x.rows));
  }

  const others = (all) => (all.length ? [el("h2", { text: t("ai_others") }), group(...all.map((w) => el("div.row", {}, about(name(w), [w.model || w.costs]),
    el("div.how.two", {}, small(t("ai_use"), () => tell("choose", { way: w.id }), { key: "use " + w.id }), leave(w)))))] : []);

  /** Connecting: open as long as there is nobody, or something is going on; else behind a button. */
  function lower(a, opened) {
    if (!opened) {
      card = null;
      return refresh(below, "closed", () => (brief ? [] : [changes()]));
    }
    const ends = card ? below.lastChild : el("div.ends");
    if (!card) refresh(below, "open", () => [card = el("div.card"), ends]);
    const page = { ...a.page, ways: a.page.ways?.map((x) => (x.id === a.chosen ? { ...x, sub: t("ai_in_use") } : x)) };
    showCard(card, page, press, (given) => {
      const p = S[event].page, main = given ?? p.main, real = (b) => b && b.do !== "skip";      // "not now" is for the start
      const back = real(p.other) ? small(p.other.text, () => press(p.other.do)) : p.ways && wide ? small(t("close"), () => open(false)) : null;
      ends.replaceChildren(...[back, real(main) ? el("button.word.accent", { type: "button", on: { click: main.act ?? (() => press(main.do)) } }, el("span", { text: main.text })) : null].filter(Boolean));
    }, "h2");
    if (page.trouble && page.trouble !== told) for (const e of [ends, $(".trouble", card)]) e?.scrollIntoView({ block: "nearest" });        // much may stand above it
    told = page.trouble;
  }

  function show() {
    const a = S[event];
    if (!a?.page) return;
    const w = a.ways.find((x) => x.id === a.chosen), words = [a.said?.says, a.said?.fix].filter(Boolean).join(" · "), had = box.contains(document.activeElement);
    const plain = Boolean(a.page.ways) && (brief || !a.page.trouble);
    if (a.said?.ok && said.textContent !== words || plain && wanted && wanted === a.chosen && !a.page.trouble) [wide, wanted] = [false, ""];        // it is connected, or chosen
    const opened = wide || !w || !plain, all = a.ways.filter((x) => x.connected && x.id !== a.chosen && (!brief || opened) && listed(x));
    said.textContent = a.said?.ok ? (a.trouble ? "" : words) : brief && !opened && a.said?.code ? words : "";       // another model did not work, and no page is open that could say so
    said.className = !said.textContent ? "" : a.said?.ok ? "hint good" : "problem";                     // never hidden: a screen reader only tells what changes in something that it knows
    const trouble = opened && a.page.trouble ? "" : a.trouble;                                         // it stands on the page already
    refresh(top, [a.chosen, a.own, w && [name(w), hints(w), w.models, Boolean(w.spent)], trouble, brief && opened, leaving], () => {
      details = [];
      return [a.own && el("p.lead", { lines: t("ai_own") }),
        w ? !(brief && opened && fixed(w)) && inUse(w, trouble, opened) : !a.own && none && el("p.lead", { lines: none })].filter(Boolean);
    });
    refresh(rest, [all.map((x) => [x.id, name(x), x.model || x.costs]), leaving], () => others(all));
    for (const x of details) x.show(w);                         // what they have just pressed may have been refused
    lower(a, opened);
    if (had && document.activeElement === document.body) $(opened ? ".wish input, .ways button, .ends button" : "[data-key=change]", box)?.focus({ preventScroll: true });
  }

  tell("look");
  return { box, show, open: () => Boolean(card) };
}

function aiSection() {
  const all = chooser("ai", { hints: (w) => [[w.model && t("ai_model", w.model), w.privacy].filter(Boolean).join(" · ")], none: t("ai_none"), change: t("ai_change") });
  return { parts: [all.box], show: () => all.show() };
}
