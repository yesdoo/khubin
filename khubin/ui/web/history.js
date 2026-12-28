"use strict";
// Settings: the last requests and every step that was done for them. Only the core's memory holds this.

const ENDS = { done: ["check", "done", "good"], stopped: ["stop", "stopped", ""], fail: ["alert", "not_done", "bad"] };

function historySection() {
  const list = el("div.past"), open = new Set();
  let drawn = "";

  function show() {
    const now = JSON.stringify(S.history);
    if (now === drawn) return;                                  // nothing new: leave alone what the person is reading
    drawn = now;
    const items = S.history ?? [];
    list.replaceChildren(...(items.length ? items.map(job) : [el("div.nothing", {}, icon("clock", 28), el("p", { lines: t("history_none") }))]),
      ...(items.length ? [el("p.hint", { text: t("history_note") })] : []));
  }

  function job(item) {
    const [picture, words, tone] = ENDS[item.result] ?? ENDS.fail, count = item.steps.length;
    const took = item.seconds < 90 ? t("took_s", Math.max(1, Math.round(item.seconds))) : t("took_min", Math.round(item.seconds / 60));
    const head = el("button.job", { type: "button" }, el(`span.end-icon${tone && "." + tone}`, { title: t(words) }, icon(picture)),
      el("span.asked", { text: item.asked }), icon("down"),
      el("span.meta", { text: [t(words), when(item.at), took, count === 1 ? t("steps_1") : count ? t("steps_n", count) : t("steps_0")].join(" · ") }));
    const more = el("div.more", {},
      item.text ? el("p.answer-text", { text: item.text }) : null,
      count ? el("ol", {}, ...item.steps.map((s) => el(`li${s.ok ? "" : ".failed"}`, {}, el("span", { text: s.text }), s.why ? el("small", { text: s.why }) : null))) : null);
    const box = el("section.group.jobbox", {}, head, more);
    const set = (on) => {
      box.classList.toggle("open", on);
      head.setAttribute("aria-expanded", String(on));
      if (on) open.add(item.at);
      else open.delete(item.at);
    };
    set(open.has(item.at));
    if (count || item.text) head.addEventListener("click", () => set(!open.has(item.at)));
    else head.disabled = true;
    return box;
  }

  T.send("want_history");
  return { parts: [list], show, ended: () => T.send("want_history") };
}
