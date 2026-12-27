"use strict";
// One page of the start, or the page that connects an AI in the settings, from what core/first_run.py says about it. It decides nothing.
// act(what, value) tells the core what the person did. main(button) puts another button, {text, act}, in the place of the main one, null: the page's own.

const typed = new Map();            // what stands in the fields: a key that was refused must not take the address away. Forgotten with the page

function cardParts(p, act, main) {
  if (!p.fields && !p.field && !p.progress) typed.clear();
  return [
    ...p.lines.map((x) => el("p", { lines: x })),
    p.steps.length ? el("ol.steps", {}, ...p.steps.map((x) => el("li", { lines: x }))) : null,
    ...(p.examples ? practice(p, act) : []),
    p.trouble && !p.request ? el("p.trouble", { role: "alert", lines: p.trouble }) : null,       // above what has to be done about it
    p.ways ? ways(p, act) : null,
    p.field ? secret(p, act, main) : null,
    ...(p.fields ? fields(p, act, main) : []),
    p.choices?.length && p.choose ? el("p.choose", { text: p.choose }) : null,
    p.choices?.length ? choices(p, act) : null,
    p.request ? wish(p, act) : null,
    p.trouble && p.request ? el("p.trouble", { role: "alert", lines: p.trouble }) : null,
    p.keys?.length ? el("div.keys", {}, ...keyCaps(p.keys)) : null,
    p.on ? el("div.has", {}, ...p.on.map((x) => el(`div${x.ok ? "" : ".no"}`, {}, icon(x.ok ? "check" : "minus"), el("span", { text: x.text })))) : null,
    p.progress ? loading(p.progress) : null,
    p.browser ? browser(p.browser, act) : null,
    p.report ? told(p) : null,
    p.note ? el("p.small", { lines: p.note }) : null,
    p.privacy ? el("button.link", { type: "button", text: p.privacy, on: { click: () => act("privacy") } }) : null,
  ].filter(Boolean);
}

const enters = (field, does) => field.addEventListener("keydown", (e) => {
  if (e.key !== "Enter" || composing(e)) return;
  e.preventDefault();
  does();
});

/** The request to try, in the shape of the bar. */
function wish(p, act) {
  if (p.waiting) return el("div.wish", {}, el("i.busy"), el("span", { text: p.waiting }));
  return el("button.wish", { type: "button", on: { click: () => act("ask") } }, el("span", { text: p.request }), el("i.go", {}, icon("send")));
}

/** A list that a plain command can move, before anything else works. */
function practice(p, act) {
  const field = el("input", { type: "text", ...PLAIN, "aria-label": p.lines[0] });
  const send = () => { if (field.value.trim()) act("try", field.value); field.select(); };
  enters(field, send);
  setTimeout(() => field.focus({ preventScroll: true }));
  return [el("div.wish", {}, field, el("button.go", { type: "button", "aria-label": "Enter", on: { click: send } }, icon("send"))),
    el("div.examples", {}, ...p.examples.map((x) => el("div", { lines: `“${x}”` })))];
}

let all = false;                    // also the ways that few people need
function ways(p, act) {
  const box = el("div.ways");
  const draw = () => box.replaceChildren(...p.ways.filter((w) => all || !w.more).map((w) =>
    el(`button${w.best ? ".best" : ""}`, { type: "button", on: { click: () => act("way", w.id) } }, el("b", { text: w.name }), el("small", { lines: w.sub }), icon("down"))),
    ...(p.ways.some((w) => w.more) && !all ? [el("button.rest", { type: "button", text: p.more, on: { click: () => { all = true; draw(); } } })] : []));
  draw();
  return box;
}

/** Hidden like a password: somebody may be looking, and the next picture of the screen too. */
function secret(p, act, main) {
  const field = el("input", { type: "password", ...PLAIN, "aria-label": p.field, placeholder: p.field, value: typed.get(p.way + "key") });
  const give = () => { if (field.value.trim()) act("key", field.value); };
  const look = () => { typed.set(p.way + "key", field.value); main(field.value.trim() ? { text: p.send, act: give } : null); };
  field.addEventListener("input", look);
  enters(field, give);
  setTimeout(() => { field.focus({ preventScroll: true }); field.select(); look(); });     // what they agree to stands above it, and has to be read first
  return el("div.wish", {}, field);
}

/** Another service: address, key and model. */
function fields(p, act, main) {
  const boxes = p.fields.map((f) => [f, el("input", { type: f.hidden ? "password" : "text", ...PLAIN, "aria-label": f.text, placeholder: f.text, value: typed.get(p.way + f.id) ?? f.value })]);
  const ready = () => boxes.every(([f, box]) => box.value.trim() || !f.need);
  const give = () => { if (ready()) act("key", JSON.stringify(Object.fromEntries(boxes.map(([f, box]) => [f.id, box.value])))); };
  const look = () => {
    for (const [f, box] of boxes) typed.set(p.way + f.id, box.value);
    main(ready() ? { text: p.send, act: give } : null);
  };
  for (const [, box] of boxes) {
    box.addEventListener("input", look);
    enters(box, give);
  }
  p.pick = (model) => {
    boxes.find(([f]) => f.id === "model")[1].value = model;
    look();
    give();
  };
  setTimeout(() => { if (p.choices.length) $(".few button").focus(); else (boxes.find(([, box]) => !box.value) ?? boxes[0])[1].focus({ preventScroll: true }); look(); });
  return boxes.map(([, box]) => el("div.wish", {}, box));
}

/** Models, one click each. */
const choices = (p, act) => el("div.ways.few", {}, ...p.choices.map((c) => el("button", { type: "button", on: { click: () => (p.pick ? p.pick(c.id) : act("go", c.id)) } }, el("b", { text: c.text }), icon("down"))));

function loading({ text, share }) {
  const bar = el("i"), known = typeof share === "number" && share >= 0;
  if (known) bar.style.width = Math.round(share * 100) + "%";
  return el("div.loading", { "aria-live": "polite" }, el("div", { text: known ? `${text} ${Math.round(share * 100)}%` : text }),
    share == null ? null : el(`div.meter${known ? "" : ".open"}`, {}, bar));
}

/** The way out when no browser has opened, or on a computer that they use from far away. */
function browser(b, act) {
  const field = el("input", { type: "text", ...PLAIN, "aria-label": b.paste, placeholder: b.paste, value: typed.get("browser") });
  field.addEventListener("input", () => typed.set("browser", field.value));
  enters(field, () => { if (field.value.trim()) act("paste", field.value); });
  const more = el("div.browser", {}, el("p", { lines: b.how }), copyable(b.address), el("div.wish", {}, field), el("button.link", { type: "button", text: b.over, on: { click: () => act("over") } }));
  const open = el("button.link", { type: "button", text: b.open, on: { click: () => { typed.set("browser", field.value); show(); } } });
  const show = () => { more.hidden = !typed.has("browser"); open.hidden = !more.hidden; };
  show();
  return el("div", {}, open, more);
}

/** A report: to be read, and to be taken elsewhere. */
function told(p) {
  const text = el("pre.told", { tabindex: 0, text: p.report });
  const b = el("button.word.small", { type: "button", on: { click: () => { T.send("copy", { text: p.report }); b.replaceChildren(icon("check", 18), p.copy); } } }, icon("copy", 18), el("span", { text: p.copy }));
  return el("div", {}, text, b);
}

/** Has anything changed that would have to be drawn again? A progress only moves its bar, so that nobody loses a field in which they write. */
function sameCard(before, now) {
  if (!before || !before.progress !== !now.progress) return false;
  const still = ({ progress, ...rest }) => JSON.stringify(rest);
  return still(before) === still(now);
}
