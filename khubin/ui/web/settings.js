"use strict";
// The settings window. A change counts at once: it goes to the core, and what the core says always wins.

const S = { values: {}, options: {}, usage: null, remote: null, update: null, ai: null, hearing: null, speech: null, history: null, programs: [] };

const set = (key, value) => {
  S.values = { ...S.values, [key]: value };
  T.send("set", { key, value });
  shown?.changed?.();
};
/** Rows whose control shows one setting: {rows, show(), leave()}. */
function bound(...pairs) {
  return { rows: pairs.map(([, r]) => r), show: () => { for (const [key, , control] of pairs) if (key in S.values) control.show(S.values[key]); },
    leave: () => { for (const [, , control] of pairs) control.save?.(); } };
}
/** row() with a control that belongs to one setting. hint: a text, or what it is for a value; then the control says with which one. */
function setting(key, label, hint, make, look) {
  let r;
  const inWords = typeof hint === "function";
  const control = make((value) => set(key, value), (...how) => r.explain(...how), (value) => { if (inWords) r.say(hint(value)); });
  r = row(label, inWords ? " " : hint, control, look);
  return [key, r, control];
}
/** What few people need, folded away, and a way back to what is usual. hint: what is in there. */
function tuning(hint, ...pairs) {
  const all = bound(...pairs), usual = S.options.usual ?? {};
  const unusual = () => pairs.map(([key]) => key).filter((key) => key in usual && key in S.values && S.values[key] !== usual[key]);
  const head = el("summary", {}, icon("down"), el("span", { text: t("fine") }), el("small", { text: hint }));
  const back = el("div.end", {}, small(t("usual"), () => {
    for (const key of unusual()) set(key, usual[key]);
    all.show();
    head.focus();
  }));
  const box = el("details.fold", { on: { toggle: () => box.open && box.scrollIntoView({ block: "nearest", behavior: calm.matches ? "auto" : "smooth" }) } }, head, group(...all.rows), back);
  const changed = () => { back.hidden = !unusual().length; };
  return { box, show: () => { all.show(); changed(); }, changed, leave: all.leave };
}

// ---------------------------------------------------------------- the sections

function generalSection() {
  const spot = (x) => svg("svg", { viewBox: "0 0 52 32", width: 52, height: 32, class: "spot" },
    svg("rect", { class: "screen", x: 0.8, y: 0.8, width: 50.4, height: 30.4, rx: 5 }), svg("rect", { class: "bar", x, y: 5, width: 16, height: 5, rx: 2.5 }));
  const keys = setting("hotkey", t("set_hotkey"), t("set_hotkey_sub"), shortcut);
  const all = bound(
    setting("language", t("set_language"), "", (c) => choice([{ value: "th", text: "ไทย" }, { value: "en", text: "English" }], c)),
    keys,
    setting("position", t("set_position"), t("set_position_sub"), (c) => choice([["left", 5], ["center", 18], ["right", 31]].map(([v, x]) => ({ value: v, text: t("pos_" + v), picture: spot(x) })), c, "bar.pictures")),
    setting("at_login", t("set_login"), t("set_login_sub"), toggle),
  );
  const looks = colours();
  return { parts: [group(...all.rows), looks.box], show: () => { all.show(); looks.show(); }, recorded: keys[2].heard,
    refused: (key) => key === "hotkey" && keys[1].explain(t("hotkey_in_use")), leave: () => T.send("record", { on: false }) };
}

/** The ways in which the AI can think: whatever connects us with it knows which there are. */
const models = () => (S.options.models?.length ? S.options.models : ["standard", "careful", "light"]);

function workSection() {
  const words = setting("instructions", t("set_instructions"), "", (c) => longText(4000, t("instructions_example"), c), { wide: true });
  const all = bound(
    setting("model", t("set_model"), t("set_model_sub"), (c) => choice(models().map((v) => ({ value: v, text: t("model_" + v) })), c, "list")),
    setting("speed", t("set_speed"), "", (c) => choice(["slow", "normal", "fast"].map((v) => ({ value: v, text: t("speed_" + v) })), c, "list")),
    words,
  );
  const rounds = [5, 10, 20, 30, 40, 50, 60, 80, 100, 150, 200, 300, 400, 500];
  const fine = tuning(t("fine_work"),
    setting("answer_wait_s", t("set_answer"), (s) => t("set_answer_sub", lasting(s)), (c, explain, say) => duration(30, 3600, c, explain, say)),
    setting("go_on_after", t("set_rounds"), (n) => t("set_rounds_sub", n), (c, explain, say) => stepper(5, 500, t("rounds"), c, explain, { stops: rounds, say, late: true })),
    setting("hand_wait_s", t("set_hand"), (s) => t("set_hand_sub", lasting(s)), (c, explain, say) => duration(0.5, 10, c, explain, say, { step: 0.1, stops: [0.5, 1, 1.6, 2, 3, 4, 5, 7, 10] })),
  );
  return { parts: [group(...all.rows.slice(0, 2)), group(all.rows[2]), fine.box], show: () => { all.show(); fine.show(); }, leave: () => { all.leave(); fine.leave(); }, changed: fine.changed };
}

function safetySection() {
  const confirm = setting("confirm", t("set_confirm"), t("set_confirm_sub"), (c) => choice([{ value: "ask", text: t("confirm_ask") }, { value: "countdown", text: t("confirm_countdown") }], (v) => { c(v); wait(); }, "list"));
  const countdown = setting("countdown_s", t("set_countdown"), "", (c, explain) => stepper(3, 30, t("seconds"), c, explain, { named: lasting }));
  const all = bound(confirm, countdown,
    setting("blocked_apps", t("set_blocked"), t("set_blocked_sub"), (c, explain) => names(200, 100, () => S.programs, c, explain), { wide: true }));
  const wait = () => { countdown[1].box.hidden = S.values.confirm !== "countdown"; };
  T.send("programs");
  return { parts: [el("p.lead", { lines: t("safety_stop") }), group(all.rows[0], all.rows[1]), group(all.rows[2])], show: () => { all.show(); wait(); } };
}

/** One row about the newest version, with the button that fits, and one to switch the daily question off. */
function newVersions() {
  const auto = bound(setting("updates", t("set_updates"), t("set_updates_sub"), toggle));
  const title = el("div.label"), words = el("div.hint"), press = el("button.word.small", { type: "button", on: { click: () => T.send("update", { do: press.dataset.do }) } });
  const box = group(el("div.row", {}, el("div.name", {}, title, words), el("div.how", {}, press)), ...auto.rows);
  const show = () => {
    const { possible, state = "", version = "", news = {}, share = 0, why } = S.update ?? {};
    box.hidden = !possible;
    if (!possible) return;
    auto.show();
    const known = version && ["new", "failed"].includes(state);
    title.textContent = known ? t("update_new", version) : t("update_title");
    words.textContent = { new: news[document.documentElement.lang] ?? news.en ?? "", failed: t("update_" + why), "": "" }[state] ?? t("update_" + state, version, Math.round(share * 100));
    press.dataset.do = known ? "install" : "look";
    press.textContent = known ? t("update_now") : t("update_look");
    press.classList.toggle("accent", state === "new");
    press.hidden = !["", "current", "new", "failed"].includes(state);
  };
  return { box, show };
}

function aboutSection() {
  const key = (keys, words) => el("div.row", {}, el("div.label", { text: words }), el("div.how.keys", {}, ...keyCaps(keys)));
  const open = key([], t("key_open")), usage = el("div"), version = el("p.hint"), goes = el("div.hint");
  const log = setting("debug_log", t("set_debug"), t("set_debug_sub", S.options.log ?? ""), toggle);
  const all = bound(log), versions = newVersions();
  return {
    parts: [el("div.about", {}, mark(64), el("div", {}, el("h1", { text: "Khubin" }), version, el("p", { text: t("about_what") }))), versions.box, usage,
      el("h2", { text: t("about_keys") }), group(open, key(["escape", "escape"], t("key_stop")), key(["up"], t("key_last")), key(["shift", "enter"], t("key_line"))),
      group(el("div.row", {}, icon("shield"), goes), ...all.rows)],
    show: () => {
      all.show();
      versions.show();
      version.textContent = t("version", S.options.version ?? "");
      const hearer = S.hearing?.chosen ?? S.values.hearing?.way ?? "own";                   // the values are those of the moment in which the window opened
      const w = S.hearing?.ways.find((x) => x.id === hearer);
      lay(goes, `${t("about_private")} ${hearer === "own" ? t("about_voice") : t("about_voice_sent", w ? address(w) : t("hear_service"))}`);
      open.lastChild.replaceChildren(...keyCaps((S.values.hotkey ?? "").split("+")));
      const view = usageView(S.usage);
      usage.replaceChildren(...(view ? [group(el("div.row", {}, view))] : []));
    },
  };
}

// ---------------------------------------------------------------- the window

const SECTIONS = {
  general: ["sec_general", "settings", generalSection], ai: ["sec_ai", "spark", aiSection], work: ["sec_work", "gauge", workSection], voice: ["sec_voice", "mic", voiceSection],
  safety: ["sec_safety", "shield", safetySection], remote: ["set_remote", "phone", phoneSection], history: ["sec_history", "clock", historySection],
  about: ["sec_about", "info", aboutSection],
};
let at = "general", shown = null;

function go(section) {
  shown?.leave?.();
  at = section;
  const [title, , make] = SECTIONS[at];
  shown = make(go);
  $("#sheet").replaceChildren(...(at === "about" ? [] : [el("h1", { text: t(title) })]), ...shown.parts);
  $("#page").scrollTop = 0;
  for (const b of $("#nav").children) b.setAttribute("aria-current", String(b.dataset.section === at));
  shown.show();
}

function build() {
  $("#nav").replaceChildren(...Object.entries(SECTIONS).map(([name, [title, picture]]) =>
    el("button", { type: "button", "data-section": name, title: t(title), on: { click: () => go(name) } }, icon(picture), el("span", { text: t(title) }))));
  go(at);
}

T.on("words", ({ words, language, keys }) => { setWords(words, language, keys); build(); });
T.on("settings", ({ values, options }) => {
  Object.assign(S, { values, options });
  setColours({ accent: values.theme?.accent });                 // the window keeps our own background, so it is always easy to read
  shown?.show();
});
for (const name of ["usage", "remote", "ai", "hearing", "speech", "update"]) T.on(name, (p) => { S[name] = p; shown?.show(); });
T.on("history", ({ items }) => { S.history = items; shown?.show(); });
T.on("programs", ({ items }) => { S.programs = items; shown?.show(); });
T.on("recorded", (p) => shown?.recorded?.(p));
T.on("refused", ({ key }) => shown?.refused?.(key));
T.on("state", ({ state }) => { if (state === "done" || state === "error") shown?.ended?.(); });
T.on("closing", () => {
  shown?.leave?.();
  // A page for a key that they have left would be all that stands under "Voice" the next time. What is being tried goes on.
  if (S.hearing?.page?.other?.do === "back") T.send("hearing", { press: "back" });
});

addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !e.defaultPrevented) T.send("close");
});
fonts.then(() => T.send("ready"));
