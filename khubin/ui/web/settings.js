"use strict";
// The settings window. A change counts at once: it goes to the core, and what the core says always wins.

const S = { values: {}, options: {}, usage: null, remote: null, update: null, ai: null, speech: null, history: null, programs: [] };

const set = (key, value) => {
  S.values = { ...S.values, [key]: value };
  T.send("set", { key, value });
};
/** Rows whose control shows one setting: {rows, show()}. */
function bound(...pairs) {
  return { rows: pairs.map(([, r]) => r), show: () => { for (const [key, , control] of pairs) if (key in S.values) control.show(S.values[key]); } };
}
/** row() with a control that belongs to one setting. */
function setting(key, label, hint, make, look) {
  let r;
  const control = make((value) => set(key, value), (...how) => r.explain(...how));
  r = row(label, hint, control, look);
  return [key, r, control];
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
  return { parts: [group(...all.rows.slice(0, 2)), group(all.rows[2])], show: all.show, leave: () => words[2].save() };
}

function voiceSection(go) {
  const all = bound(setting("listen_on_open", t("set_listen"), "", toggle), setting("start_early", t("set_early"), t("set_early_sub"), toggle));
  const place = el("div"), speech = el("div");
  let drawn = "";
  const show = () => {
    all.show();
    speech.replaceChildren(...speechRow(S.speech));
    const mics = S.options.mics ?? [], now = S.values.mic ?? "", state = JSON.stringify([mics, now]);
    if (state === drawn) return;
    drawn = state;
    if (!mics.length) {
      const link = el("button.word.small", { type: "button", on: { click: () => go("remote") } }, icon("phone", 18), el("span", { text: t("set_remote") }));
      return place.replaceChildren(group(el("div.row", {}, el("div.name", {}, el("div.label", { text: t("set_mic") }), el("div.hint", { lines: t("mic_none") })), el("div.how", {}, link))));
    }
    const options = [{ value: "", text: t("mic_default") }, ...mics.map((m) => ({ value: m.id, text: m.name }))];
    if (now && !mics.some((m) => m.id === now)) options.push({ value: now, text: now, hint: t("mic_missing") });
    const [, r, control] = setting("mic", t("set_mic"), "", (c) => choice(options, c, "list"));
    control.show(now);
    place.replaceChildren(group(r));
  };
  return { parts: [speech, group(...all.rows), place], show };
}

/** The speech recognition, as long as it is not here: how far its download is, and the button to put it off or to begin. */
function speechRow(s) {
  if (!s || s.state === "here") return [];
  const coming = s.state !== "off", why = t(`speech_${s.why}`);
  const hint = s.state === "failed" ? (why.startsWith("speech_") ? t("speech_failed") : why) : t("speech_sub", s.mb);
  const go = el("button.word.small", { type: "button", on: { click: () => T.send("speech", { fetch: !coming }) } }, el("span", { text: t(coming ? "speech_later" : "speech_fetch") }));
  return [group(el("div.row", {}, el("div.name", {}, el("div.label", { text: t("speech") }), el("div.hint", { lines: hint })), el("div.how", {}, go),
    s.state === "fetching" ? loading({ text: t("speech_coming"), share: s.share }) : null))];
}

function safetySection() {
  const confirm = setting("confirm", t("set_confirm"), t("set_confirm_sub"), (c) => choice([{ value: "ask", text: t("confirm_ask") }, { value: "countdown", text: t("confirm_countdown") }], (v) => { c(v); wait(); }, "list"));
  const countdown = setting("countdown_s", t("set_countdown"), "", (c, explain) => stepper(3, 30, t("seconds"), c, explain));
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
  const open = key([], t("key_open")), usage = el("div"), version = el("p.hint");
  const log = setting("debug_log", t("set_debug"), t("set_debug_sub", S.options.log ?? ""), toggle);
  const all = bound(log), versions = newVersions();
  return {
    parts: [el("div.about", {}, mark(64), el("div", {}, el("h1", { text: "Khubin" }), version, el("p", { text: t("about_what") }))), versions.box, usage,
      el("h2", { text: t("about_keys") }), group(open, key(["escape", "escape"], t("key_stop")), key(["up"], t("key_last")), key(["shift", "enter"], t("key_line"))),
      group(el("div.row", {}, icon("shield"), el("div.hint", { lines: t("about_private") })), ...all.rows)],
    show: () => {
      all.show();
      versions.show();
      version.textContent = t("version", S.options.version ?? "");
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
for (const name of ["usage", "remote", "ai", "speech", "update"]) T.on(name, (p) => { S[name] = p; shown?.show(); });
T.on("history", ({ items }) => { S.history = items; shown?.show(); });
T.on("programs", ({ items }) => { S.programs = items; shown?.show(); });
T.on("recorded", (p) => shown?.recorded?.(p));
T.on("refused", ({ key }) => shown?.refused?.(key));
T.on("state", ({ state }) => { if (state === "done" || state === "error") shown?.ended?.(); });
T.on("closing", () => shown?.leave?.());

addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !e.defaultPrevented) T.send("close");
});
fonts.then(() => T.send("ready"));
