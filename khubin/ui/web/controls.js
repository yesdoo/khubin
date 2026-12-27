"use strict";
// The controls of the settings page. Each one is {box, show(value)}: show() sets it without telling anybody, and
// change(value) is called when the person used it. Whatever cannot be accepted is explained below the control.

let ids = 0;

/** One setting: what it is on the left, its control on the right or, when it needs the space, below. */
function row(label, hint, control, { wide = false } = {}) {
  const id = `label-${++ids}`, problem = el("div.problem", { role: "alert" });
  const name = el("div.name", {}, el("div.label", { id, text: label }), hint ? el("div.hint", { lines: hint }) : null);
  control?.box.setAttribute("aria-labelledby", id);
  const box = el(`div.row${wide ? ".wide" : ""}`, {}, name, control ? el("div.how", {}, control.box) : null, problem);
  const explain = (text, calm = false) => {                     // calm: only good to know, nothing is wrong
    problem.textContent = text;
    problem.classList.toggle("calm", calm);
  };
  return { box, explain };
}

const group = (...rows) => el("section.group", {}, ...rows.map((r) => r?.box ?? r));

function toggle(change) {
  let on = false;
  const box = el("button.switch", { type: "button", role: "switch", on: { click: () => { show(!on); change(on); } } }, el("i"));
  const show = (value) => {
    on = value;
    box.setAttribute("aria-checked", String(on));
  };
  show(false);
  return { box, show };
}

/** One of a few, all visible. options: [{value, text, picture, hint}]. look: "bar" side by side, "list" one per line. */
function choice(options, change, look = "bar") {
  let now;
  const box = el(`div.choice.${look}`, { role: "radiogroup" });
  const pick = (value) => { show(value); change(value); };
  const all = options.map(({ value, text, hint, picture }) => {
    const b = el("button", { type: "button", role: "radio", on: { click: () => value !== now && pick(value) } }, look === "list" ? el("i") : null, picture,
      el("span", {}, el("span", { text }), hint ? el("small", { text: hint }) : null));
    return { value, b };
  });
  box.append(...all.map((o) => o.b));
  box.addEventListener("keydown", (e) => {
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
    if (!step) return;
    e.preventDefault();
    const next = all[(all.findIndex((o) => o.value === now) + step + all.length) % all.length];
    pick(next.value);
    next.b.focus();
  });
  const show = (value) => {
    now = value;
    for (const o of all) {
      o.b.setAttribute("aria-checked", String(o.value === value));
      o.b.tabIndex = o.value === value ? 0 : -1;
    }
    if (!all.some((o) => o.value === value)) all[0].b.tabIndex = 0;
  };
  return { box, show };
}

/** A whole number between two limits. A number outside is explained and not taken over. */
function stepper(least, most, unit, change, explain) {
  let now = least, before = least;                              // before: when the person began to write
  const field = el("input", { ...PLAIN, type: "text", inputmode: "numeric", maxlength: 3 });
  const less = el("button", { type: "button", tip: t("less"), on: { click: () => take(now - 1) } }, icon("minus"));
  const more = el("button", { type: "button", tip: t("more"), on: { click: () => take(now + 1) } }, icon("plus"));
  const show = (value) => {
    now = value;
    if (document.activeElement !== field) field.value = value;
    less.disabled = now <= least;
    more.disabled = now >= most;
  };
  const take = (value) => {
    const good = Number.isInteger(value) && value >= least && value <= most;
    explain(good ? "" : t("countdown_range", least, most));
    if (!good || value === now) return;
    show(value);
    field.value = value;
    change(value);
  };
  field.addEventListener("focus", () => { before = now; });
  field.addEventListener("input", () => {
    const typed = field.value.trim();
    take(/^\d+$/.test(typed) ? Number(typed) : NaN);
    if (now !== before && typed !== String(now) && typed.startsWith(now)) {        // the 9 on the way to 99 was no wish
      show(before);
      change(before);
    }
  });
  field.addEventListener("blur", () => { field.value = now; explain(""); });
  field.addEventListener("keydown", (e) => {
    const step = { ArrowUp: 1, ArrowDown: -1 }[e.key];
    if (step && now + step >= least && now + step <= most) take(now + step);
    if (step) e.preventDefault();
  });
  return { box: el("div.stepper", { role: "group" }, less, field, more, el("span", { text: unit })), show };
}

/** A text of several lines. It is saved when the person leaves it, not at every letter. */
function longText(most, example, change) {
  let saved = "", noteLater = 0;
  const field = el("textarea", { ...PLAIN, rows: 5, placeholder: example });
  const count = el("span"), note = el("span.note");
  const look = () => {
    const over = field.value.length - most, dirty = field.value !== saved;
    count.textContent = `${field.value.length.toLocaleString("en")} / ${most.toLocaleString("en")}`;
    count.className = over > 0 ? "over" : "";
    clearTimeout(noteLater);
    note.textContent = over > 0 ? t("instructions_long", over.toLocaleString("en")) : dirty ? t("saves_when_left") : "";
    note.className = over > 0 ? "note over" : "note";
  };
  const save = () => {
    if (field.value === saved || field.value.length > most) return;
    saved = field.value;
    change(saved);
    look();
    note.replaceChildren(icon("check", 16), t("saved"));
    note.className = "note done";
    noteLater = setTimeout(look, 2500);
  };
  field.addEventListener("input", look);
  field.addEventListener("blur", save);
  field.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) save();
  });
  const show = (value) => {
    if (field.value !== saved) return;                          // the person is writing: do not take it away
    if (value !== saved) field.value = saved = value;
    look();
  };
  return { box: el("div.longtext", { role: "group" }, field, el("div.foot", {}, note, count)), show, save };
}

/** A shortcut. A click listens for the next keys; Python holds the keyboard in the meantime, see panel.py. */
function shortcut(change, explain) {
  let now = "", recording = false;
  const box = el("button.shortcut", { type: "button", tip: t("hotkey_change"), on: { click: () => record(!recording) } });
  const draw = (keys) => {
    box.classList.toggle("on", recording);
    box.replaceChildren(...(keys.length ? keyCaps(keys) : [el("span", { text: t("hotkey_press") })]), ...(recording && keys.length ? [el("span", { text: "…" })] : []));
  };
  const record = (on) => {
    recording = on;
    explain(on ? t("hotkey_escape") : "", true);
    draw(on ? [] : now.split("+"));
    T.send("record", { on });
  };
  const show = (value) => {
    now = value;
    if (!recording) draw(now.split("+"));
  };
  /** What Python saw: {held, done, problem, on}. */
  const heard = ({ held, done, problem, on }) => {
    recording = on;
    if (done) {
      explain("");
      show(done);
      change(done);
    } else {
      draw(on ? held : now.split("+"));
      explain(problem ? t(problem) : on ? t("hotkey_escape") : "", !problem);
    }
  };
  return { box, show, heard };
}

/** A list of names that can grow and shrink. known: [{name, id}] programs of this computer to choose from. */
function names(most, longest, known, change, explain) {
  let now = [], marked = -1, offered = [];
  const list = el("div.chips"), field = el("input", { ...PLAIN, type: "text", placeholder: t("blocked_add") });
  const add = el("button", { type: "button", tip: t("blocked_add"), on: { click: () => take(offered[marked]?.id ?? field.value) } }, icon("plus"));
  const offers = el("div.offers", { role: "listbox" });
  const same = (a) => a.toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
  const nameOf = (id) => known().find((p) => p.id === id)?.name ?? id;
  const show = (value) => {
    now = value;
    list.replaceChildren(...now.map((id) => el("span.chip", { title: id }, el("span", { text: nameOf(id) }),
      el("button", { type: "button", tip: t("remove_x", nameOf(id)), on: { click: () => { change(now.filter((n) => n !== id)); show(now.filter((n) => n !== id)); } } }, icon("close", 14)))));
    if (!now.length) list.append(el("span.hint", { text: t("blocked_none") }));
  };
  const take = (text) => {
    const typed = text.trim().toLowerCase(), name = known().find((p) => p.name.toLowerCase() === typed)?.id ?? text.trim();     // the driver knows only the id
    if (!name) return field.focus();
    const wrong = name.length > longest ? t("blocked_long", longest) : now.length >= most ? t("blocked_full", most)
      : now.some((n) => same(n) === same(name)) ? t("blocked_have") : "";
    explain(wrong);
    if (wrong) return;
    show([...now, name]);
    change(now);
    field.value = "";
    offer();
    field.focus();
  };
  const offer = () => {
    const typed = field.value.trim().toLowerCase();
    offered = typed ? known().filter((p) => (p.name.toLowerCase().includes(typed) || p.id.toLowerCase().includes(typed)) && !now.includes(p.id)).slice(0, 5) : [];
    marked = -1;
    offers.replaceChildren(...offered.map((p) => el("button", { type: "button", role: "option", tabindex: -1, on: { mousedown: (e) => e.preventDefault(), click: () => take(p.id) } }, el("span", { text: p.name }), el("small", { text: p.id }))));
    offers.hidden = !offered.length;
  };
  const mark = (step) => {
    if (!offered.length) return;
    marked = (marked + step + offered.length + 1) % (offered.length + 1);
    if (marked === offered.length) marked = -1;
    [...offers.children].forEach((o, i) => o.classList.toggle("on", i === marked));
  };
  field.addEventListener("input", () => { explain(""); offer(); });
  field.addEventListener("blur", () => { offers.hidden = true; });
  field.addEventListener("focus", offer);
  field.addEventListener("keydown", (e) => {
    if (composing(e)) return;
    if (e.key === "Enter") take(offered[marked]?.id ?? field.value);
    else if (e.key === "ArrowDown") mark(1);
    else if (e.key === "ArrowUp") mark(-1);
    else if (e.key === "Escape" && field.value) { field.value = ""; offer(); explain(""); e.stopPropagation(); }
    else return;
    e.preventDefault();
  });
  offers.hidden = true;
  return { box: el("div.names", { role: "group" }, list, el("div.adder", {}, field, add, offers)), show };
}

/** A text that can only be copied: an address, a command. */
function copyable(text, mono = true) {
  const words = el("span", { text: t("copy") });
  let back = 0;
  const b = el("button.word.small", { type: "button", on: { click: () => {
    T.send("copy", { text });
    words.textContent = t("copied");
    clearTimeout(back);
    back = setTimeout(() => { words.textContent = t("copy"); }, 1800);
  } } }, icon("copy", 18), words);
  return el("div.copyable", {}, el(mono ? "code" : "span", { text }), b);
}
