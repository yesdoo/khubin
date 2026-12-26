"use strict";
// Settings: the colours of the bar. A small picture of the bar, sets to pick from, and the three codes for everybody else.

const SETS = {
  own: { background: "", text: "", accent: "" },
  paper: { background: "#F6F3EC", text: "#1C1E23", accent: "#D9480F" },
  sea: { background: "#0B2239", text: "#EAF4FF", accent: "#4CC2FF" },
  forest: { background: "#10261D", text: "#EDF7F0", accent: "#F2B84B" },
  contrast: { background: "#000000", text: "#FFFFFF", accent: "#FFE100" },
};

function colours() {
  const change = (theme) => { set("theme", theme); show(); };
  const bar = el("div.tinybar", {}, mark(24), el("span", { text: t("placeholder") }), icon("mic"), icon("menu"));
  const sets = Object.entries(SETS).map(([name, theme]) => {
    const c = coloursOf(theme), dot = el("i");
    const b = el("button", { type: "button", role: "radio", on: { click: () => change({ ...theme }) } }, dot, el("span", { text: t("theme_" + name) }));
    dot.style.background = c.solid;
    dot.style.setProperty("--dot", c.accent);
    return { theme, b };
  });
  const fields = ["background", "text", "accent"].map((part) => {
    const input = el("input", { type: "text", maxlength: 7, spellcheck: "false", autocomplete: "off" }), dot = el("i");
    input.addEventListener("input", () => {
      const typed = input.value.trim(), code = typed.startsWith("#") ? typed : "#" + typed, good = /^#[0-9a-f]{6}$/i.test(code);
      r.explain(good || !typed ? "" : t("theme_bad"));
      if (good) change({ ...S.values.theme, [part]: code.toUpperCase() });
    });
    input.addEventListener("blur", show);
    return { part, input, dot, box: el("label", {}, el("span", { text: t("theme_" + part) }), el("div", {}, dot, input)) };
  });
  const r = row(t("set_theme"), t("set_theme_sub"), { box: el("div.look", { role: "group" }, el("div.desk", {}, bar), el("div.sets", { role: "radiogroup" }, ...sets.map((s) => s.b)), el("div.codes", {}, ...fields.map((f) => f.box))) }, { wide: true });

  function show() {
    const theme = S.values.theme ?? SETS.own, c = coloursOf(theme);
    for (const [name, value] of Object.entries({ solid: c.solid, text: c.text, quiet: c.quiet, accent: c.accent })) bar.style.setProperty("--" + name, value);
    for (const s of sets) s.b.setAttribute("aria-checked", String(Object.keys(s.theme).every((k) => s.theme[k].toLowerCase() === (theme[k] ?? "").toLowerCase())));
    for (const f of fields) {
      const wanted = theme[f.part] || OWN[f.part];
      f.dot.style.background = wanted;
      if (document.activeElement !== f.input) f.input.value = wanted.toUpperCase();
    }
    if (!fields.some((f) => f.input === document.activeElement)) r.explain(c.changed ? t("theme_unclear") : "");
  }
  return { box: group(r), show };
}
