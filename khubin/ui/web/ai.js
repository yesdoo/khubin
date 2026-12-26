"use strict";
// The AI in the settings: which one is in use, what it has cost, a budget, and connecting others with the same page as in the start (card.js).

const dollars = (usd) => (usd > 0 && usd < 0.01 ? "< $0.01" : "$" + usd.toFixed(2));

/** Dollars for a month, empty for no limit. Taken when they leave the field, not at every digit. */
function money(change, explain) {
  let now = 0;
  const field = el("input", { ...PLAIN, type: "text", inputmode: "decimal", maxlength: 8, placeholder: t("ai_budget_none") });
  const show = (value) => {
    now = value;
    if (document.activeElement !== field) field.value = value ? String(value) : "";
  };
  const take = () => {
    if (field.gone) return;                                     // another one has taken its place, with the same text
    const typed = field.value.trim().replace(/^\$/, "").replace(",", "."), usd = typed === "" ? 0 : Number(typed);
    const good = Number.isFinite(usd) && usd >= 0 && usd <= 10000;
    explain(good ? "" : t("ai_budget_wrong"));
    if (good && usd !== now) change(now = usd);
  };
  field.addEventListener("blur", take);
  enters(field, take);
  return { box: el("div.money", {}, el("span", { text: "$" }), field), show };
}

function aiSection() {
  const top = el("div"), below = el("div"), said = el("p.hint.good");
  const tell = (what, p = {}) => T.send("ai", { do: what, ...p }), press = (what, value = "") => T.send("ai", { press: what, value });
  let drawn = "", leaving = "", wide = false, card = null, spent = null, budget = null;

  const small = (words, does, look = "") => el(`button.word.small${look}`, { type: "button", on: { click: does } }, el("span", { text: words }));
  const leave = (w) => small(t(leaving === w.id ? "ai_leave_sure" : "ai_leave"), () => {
    if (leaving === w.id) tell("disconnect", { way: w.id });
    leaving = leaving === w.id ? "" : w.id;
    show(true);
  }, leaving === w.id ? ".danger" : "");
  const name = (w, hint) => el("div.name", {}, el("div.label", { text: w.name }), hint ? el("div.hint", { lines: hint }) : null);

  function upper(a) {
    const used = a.ways.find((w) => w.id === a.chosen), others = a.ways.filter((w) => w.connected && w !== used);
    spent = budget = null;
    const parts = [];
    if (a.own) parts.push(el("p.lead", { lines: t("ai_own") }));
    if (used) {
      const rows = [el("div.row.used", {}, name(used, [used.model && t("ai_model", used.model), used.privacy].filter(Boolean).join(" · ")), el("div.how", {}, leave(used)))];
      if (used.spent) {
        spent = el("b");
        const sub = el("div.hint");
        rows.push(el("div.row", {}, el("div.name", {}, el("div.label", { text: t("ai_spent") }), sub), el("div.how", {}, spent)));
        spent.sub = sub;
        let r;
        budget = money((usd) => tell("budget", { way: used.id, usd }), (...how) => r.explain(...how));
        r = row(t("ai_budget"), t("ai_budget_sub"), budget);
        rows.push(r);
      }
      parts.push(group(...rows));
    } else if (!a.own) parts.push(el("p.lead", { lines: t("ai_none") }));
    if (others.length) {
      parts.push(el("h2", { text: t("ai_others") }), group(...others.map((w) => el("div.row", {}, name(w, w.model || w.costs),
        el("div.how.two", {}, small(t("ai_use"), () => tell("choose", { way: w.id })), leave(w))))));
    }
    const field = document.activeElement, typed = top.contains(field) && field.matches("input") ? field.value : null;
    if (typed !== null) field.gone = true;
    top.replaceChildren(...parts);
    if (typed !== null && budget) {                             // news must not take away what somebody is writing
      $("input", top).value = typed;
      $("input", top).focus();
    }
  }

  /** Connecting: open as long as there is no AI, or something is going on; else behind a button. */
  function lower(a) {
    const p = a.page, plain = Boolean(p.ways) && !p.trouble;
    if (a.chosen && plain && !wide) {
      card = null;
      below.replaceChildren(small(t("ai_change"), () => { wide = true; show(true); }));
      return;
    }
    if (card && sameCard(card, p)) {
      if (p.progress) $(".loading", below).replaceWith(loading(p.progress));
      return;
    }
    card = p;
    const ends = el("div.ends");
    const foot = (instead = null) => {
      const main = instead ?? p.main, real = (b) => b && b.do !== "skip";       // "not now" is for the start
      ends.replaceChildren(...[real(p.other) ? small(p.other.text, () => press(p.other.do)) : null,
        instead || real(main) ? el("button.word.accent", { type: "button", on: { click: main.act ?? (() => press(main.do)) } }, el("span", { text: main.text })) : null].filter(Boolean));
    };
    below.replaceChildren(el("h2", { text: p.title }), el("div.card", {}, ...cardParts(p, press, foot)), ends);
    foot();
  }

  function show(again = false) {
    const a = S.ai;
    if (!a?.page) return;
    const good = a.said?.ok ? [a.said.says, a.said.fix].filter(Boolean).join(" · ") : "";
    if (good && said.textContent !== good) wide = false;        // it has just been connected
    said.textContent = good;
    said.hidden = !good;
    const state = JSON.stringify([a.chosen, a.own, a.ways.map((w) => [w.id, w.connected, w.model])]);
    if (again || state !== drawn) upper(a);
    drawn = state;
    const used = a.ways.find((w) => w.id === a.chosen);
    if (spent && used.spent) {
      spent.textContent = dollars(used.spent.month);
      spent.sub.textContent = t("ai_spent_sub", dollars(used.spent.today)) + (used.spent.guessed ? " " + t("ai_spent_guessed") : "");
      budget.show(used.spent.budget);
    }
    if (again) card = null;
    lower(a);
  }

  tell("look");
  return { parts: [top, said, below], show: () => show() };
}
