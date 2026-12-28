"use strict";
// One page of the start, or a page of the settings that connects an AI or somebody who listens, from what core/first_run.py says about it. It decides nothing.
// act(what, value) tells the core what the person did. main(button) shows the buttons below: this one, {text, act}, in the place of the main one, or null:
// those of the page itself.

const typed = new Map();            // what stands in the fields: a key that was refused must not take the address away. Forgotten with the page
let wrote = "";                     // the field in which they have written last
let entry = null;                   // the fields on the page: {button(): the one that sends them, null as long as something is missing; pick(model): sends them with it}

/** What a page consists of, from top to bottom: [what it shows, how it is made]. */
const cardParts = (p, act, box, head) => [
  [{ title: p.title }, () => [el(head, { lines: p.title })]],
  [{ lines: p.lines }, () => p.lines.map((x) => el("p", { lines: x }))],
  p.steps.length && [{ steps: p.steps }, () => [el("ol.steps", {}, ...p.steps.map((x) => el("li", { lines: x })))]],
  p.examples && [{ examples: p.examples }, () => practice(p, act, box)],
  p.trouble && !p.request && [{ trouble: p.trouble }, () => [el("p.trouble", { role: "alert", lines: p.trouble })]],        // above what has to be done about it
  p.ways && [{ ways: p.ways, more: p.more }, () => [ways(p, act)]],
  p.offers && [{ offers: p.offers }, () => [el("p.choose", { text: p.offered }), few(p.offers, (id) => act("go", id), p.offered)]],
  p.field && [{ field: p.field, way: p.way, send: p.send }, () => [secret(p, act, box)]],
  p.fields && [{ fields: p.fields, way: p.way, send: p.send }, () => fields(p, act, box)],
  p.choices?.length && [{ choices: p.choices, choose: p.choose }, () => choices(p, act, box)],
  p.request && [{ request: p.request, waiting: p.waiting }, () => [wish(p, act)]],
  p.trouble && p.request && [{ failed: p.trouble }, () => [el("p.trouble", { role: "alert", lines: p.trouble })]],
  p.keys?.length && [{ keys: p.keys }, () => [el("div.keys", {}, ...keyCaps(p.keys))]],
  p.on && [{ on: p.on }, () => [el("div.has", {}, ...p.on.map((x) => el(`div${x.ok ? "" : ".no"}`, {}, icon(x.ok ? "check" : "minus"), el("span", { text: x.text }))))]],
  p.progress && [{ progress: p.progress }, () => [loading(p.progress)]],
  p.browser && [{ browser: p.browser }, () => [browser(p.browser, act)]],
  p.report && [{ report: p.report }, () => [told(p)]],
  p.note && [{ note: p.note }, () => [el("p.small", { lines: p.note })]],
  ...["privacy", "recipe"].map((to) => p[to] && [{ [to]: p[to] }, () => [el("button.link", { type: "button", text: p[to], on: { click: () => act(to) } })]]),
].filter(Boolean);

/** Put a page into its box, below a title: head is "h1" or "h2". What shows the same as before is not touched: the core has news at any time, and somebody may
 *  just be writing in one of the fields. */
function showCard(box, p, act, main, head) {
  if (!p.fields && !p.field) entry = null;
  if (!p.fields && !p.field && !p.progress) typed.clear();
  const before = box.parts ?? new Map(), now = new Map();
  box.begin = null;                                             // gives the keyboard to the new part that wants it
  for (const [what, make] of cardParts(p, act, box, head)) now.set(JSON.stringify(what), before.get(JSON.stringify(what)) ?? make());
  for (const [what, all] of before) if (!now.has(what)) for (const e of all) e.remove();
  let next = box.firstChild;
  for (const e of [...now.values()].flat()) {
    if (e === next) next = e.nextSibling;
    else box.insertBefore(e, next);
  }
  box.parts = now;
  box.begin?.();                                                // now, and not a moment later: they may have begun to write by then
  box.settle = () => {                                          // the buttons too: one that is made anew under the mouse misses its click
    const button = entry?.button() ?? null, own = JSON.stringify([p.main, p.other, p.request]);
    if (button === box.button && own === box.own) return;
    Object.assign(box, { button, own });
    main(button);
  };
  box.settle();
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
function practice(p, act, card) {
  const field = el("input", { type: "text", ...PLAIN, "aria-label": p.lines[0] });
  const send = () => { if (field.value.trim()) act("try", field.value); field.select(); };
  enters(field, send);
  card.begin = () => field.focus({ preventScroll: true });
  return [el("div.wish", {}, field, el("button.go", { type: "button", "aria-label": "Enter", on: { click: send } }, icon("send"))),
    el("div.examples", {}, ...p.examples.map((x) => el("div", { lines: `“${x}”` })))];
}

let all = false;                    // also the ways that few people need
function ways(p, act) {
  const box = el("div.ways", { role: "group", "aria-label": p.title });
  const draw = () => box.replaceChildren(...p.ways.filter((w) => all || !w.more).map((w) =>
    el(`button${w.best ? ".best" : ""}`, { type: "button", on: { click: () => act("way", w.id) } }, el("b", { text: w.name }), el("small", { lines: w.sub }), icon("down"))),
    ...(p.ways.some((w) => w.more) && !all ? [el("button.rest", { type: "button", text: p.more, on: { click: () => { all = true; draw(); } } })] : []));
  draw();
  return box;
}

/** One text field of a page. Several pages may have one with the same name: that of the AI and that of the speech recognition both ask for an address. */
function writing(p, id, props, card) {
  const name = `${p.step} ${p.way} ${id}`, field = el("input", { ...PLAIN, "aria-label": props.placeholder, ...props, value: typed.get(name) ?? props.value });
  field.addEventListener("input", () => { typed.set(name, field.value); wrote = id; card.settle(); });
  return field;
}

/** Hidden like a password: somebody may be looking, and the next picture of the screen too. */
function secret(p, act, card) {
  const field = writing(p, "key", { type: "password", placeholder: p.field }, card), send = { text: p.send, act: () => { if (field.value.trim()) act("key", field.value); } };
  enters(field, send.act);
  entry = { button: () => (field.value.trim() ? send : null), pick: (model) => act("model", JSON.stringify({ key: field.value, model })) };
  card.begin = () => { field.focus({ preventScroll: true }); field.select(); };             // what they agree to stands above it, and has to be read first
  return el("div.wish", {}, field);
}

/** Another service: address, key and model. */
function fields(p, act, card) {
  const boxes = p.fields.map((f) => [f, writing(p, f.id, { type: f.hidden ? "password" : "text", placeholder: f.text, value: f.value }, card)]);
  const ready = () => boxes.every(([f, box]) => box.value.trim() || !f.need);
  const send = { text: p.send, act: () => { if (ready()) act("key", JSON.stringify(Object.fromEntries(boxes.map(([f, box]) => [f.id, box.value])))); } };
  for (const [, box] of boxes) enters(box, send.act);
  entry = { button: () => (ready() ? send : null), pick: (model) => {
    const box = boxes.find(([f]) => f.id === "model")[1];
    box.value = model;
    box.dispatchEvent(new Event("input"));
    send.act();
  } };
  const [model, its] = boxes.find(([f]) => f.id === "model");
  boxes.find(([f]) => f.id === "address")[1].addEventListener("input", () => {             // another computer: the model of the one before is none of its own
    if (model.value && its.value === model.value) typed.set(`${p.step} ${p.way} model`, its.value = "");
  });
  // the key that it wants and nobody has typed, or else what they have written last: that is what they will want to change
  const wrong = p.trouble && (boxes.find(([f, box]) => f.wanted && !box.value) ?? boxes.find(([f]) => f.id === wrote));
  card.begin = () => (wrong || (boxes.find(([, box]) => !box.value) ?? boxes[0]))[1].focus({ preventScroll: true });
  return boxes.map(([, box]) => el("div.wish", {}, box));
}

/** Names, one click each. */
const few = (names, does, title) => el("div.ways.few", { role: "group", "aria-label": title }, ...names.map((c) => el("button", { type: "button", on: { click: () => does(c.id) } }, el("b", { text: c.text }), icon("down"))));

/** Models. Below the fields of an address or a key they are what is asked for now. */
function choices(p, act, card) {
  const list = few(p.choices, (id) => (entry ? entry.pick(id) : act("go", id)), p.choose);
  if (entry) card.begin = () => list.firstChild.focus();
  return [p.choose ? el("p.choose", { text: p.choose }) : null, list].filter(Boolean);
}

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
