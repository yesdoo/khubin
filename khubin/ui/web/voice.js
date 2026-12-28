"use strict";
// Settings: voice. Who turns speech into words, when the microphone is open, and what counts as a sentence.

function voiceSection(go) {
  const hears = chooser("hearing", {
    name: address, title: (name) => t("hear_is", name), change: t("hear_change"), brief: true, fixed: (w) => w.id === "own",
    hints: (w) => [w.id === "own" ? `${w.costs} · ${w.privacy}` : w.privacy,
      [!several(w) && w.model && t("ai_model", w.model), w.seconds != null && t("hear_took", w.seconds.toFixed(1))].filter(Boolean).join(" · ")],
    meanwhile: t("hear_meanwhile"),
    more: modelRow, listed: (w) => w.kept,                        // somebody whose key is only there for the AI stands among those one can choose
  });
  const usual = S.options.usual ?? {};
  const all = bound(
    setting("listen_on_open", t("set_listen"), "", toggle),
    setting("mic_off_s", t("set_quiet"), (s) => (s ? t("set_quiet_sub", lasting(s)) : t("set_quiet_never")),
      (c, explain, say) => orNever(usual.mic_off_s ?? 60, c, say, (change) => duration(5, 3600, change, explain, say))),
  );
  const fine = tuning(t("fine_voice"),
    setting("sentence_end_s", t("set_end"), t("set_end_sub"), (c, explain) => duration(0.4, 3, c, explain, undefined, { step: 0.1, stops: null })),
    setting("sensitivity", t("set_sense"), "", (c) => choice(["low", "normal", "high"].map((v) => ({ value: v, text: t("sense_" + v), hint: v === "normal" ? "" : t(`sense_${v}_sub`) })), c, "list")),
    setting("start_early", t("set_early"), t("set_early_sub"), toggle),
  );
  const ours = el("div"), mic = microphones(go), listening = el("div", {}, group(...all.rows), mic.box, fine.box);

  const show = () => {
    const s = S.speech, coming = Boolean(s) && s.state !== "here";
    const first = coming && S.hearing?.here === false ? S.hearing.page.lines : [];
    refresh(ours, coming && [s.state, s.why, s.mb, first], () => (coming ? [speechRow(s), ...first.map((x) => el("p.hint", { lines: x }))] : []));
    if (s?.state === "fetching") $(".loading", ours).replaceWith(loading({ text: t("speech_coming"), share: s.share }));
    hears.box.hidden = coming;
    hears.show();
    listening.hidden = !coming && hears.open();
    all.show();
    mic.show();
    fine.show();
  };
  const leave = () => { all.leave(); fine.leave(); };
  return { parts: [ours, hears.box, listening], show, leave, changed: fine.changed };
}

const several = (w) => w.models?.length > 1;
/** Another service, or a computer at home, goes by its address: that is what they have typed. */
const address = (w) => (w.id === "other" && w.address ? w.address.replace(/^https?:\/\/|\/.*$/g, "") : w.name);

/** Its models, when there are more than one. Another one is tried before it is kept. A server at home may have dozens: they scroll in a room of their own. */
function modelRow(w, tell) {
  if (!several(w)) return null;
  const control = choice(w.models.map((m) => ({ value: m, text: m })), (model) => tell("model", { way: w.id, model }), "list.some");
  let shown;
  const show = ({ model }) => {
    const box = control.box, at = box.children[w.models.indexOf(model)], above = at ? at.offsetTop - box.offsetTop - box.scrollTop : 0;
    if (model !== shown && (above < 0 || above > box.clientHeight - at.offsetHeight)) box.scrollTop += above - 90;          // the one in use is in view
    control.show(shown = model);
  };
  return { rows: [row(t("hear_model"), "", control)], show };
}

/** Our own speech recognition, as long as it is not here: how far its download is, and the button to put it off or to begin. Until then nobody else can be
 *  chosen, and the core says why. */
function speechRow(s) {
  const coming = s.state !== "off", why = t(`speech_${s.why}`);
  const hint = s.state === "failed" ? (why.startsWith("speech_") ? t("speech_failed") : why) : t("speech_sub", s.mb);
  const press = small(t(coming ? "speech_later" : "speech_fetch"), () => T.send("speech", { fetch: !coming }), { key: "fetch" });
  return group(el("div.row", {}, el("div.name", {}, el("div.label", { text: t("speech") }), el("div.hint", { lines: hint })), el("div.how", {}, press),
    s.state === "fetching" ? loading({ text: t("speech_coming"), share: s.share }) : null));
}

/** Which one to listen to. Without one: the way to talk through a phone. */
function microphones(go) {
  const box = el("div");
  let control = null;
  const show = () => {
    const mics = S.options.mics ?? [], now = S.values.mic ?? "", missing = now && !mics.some((m) => m.id === now);
    refresh(box, [mics, missing && now], () => {
      control = null;
      if (!mics.length) {
        const link = el("button.word.small", { type: "button", on: { click: () => go("remote") } }, icon("phone", 18), el("span", { text: t("set_remote") }));
        return [group(el("div.row", {}, el("div.name", {}, el("div.label", { text: t("set_mic") }), el("div.hint", { lines: t("mic_none") })), el("div.how", {}, link)))];
      }
      const options = [{ value: "", text: t("mic_default") }, ...mics.map((m) => ({ value: m.id, text: m.name })), ...(missing ? [{ value: now, text: now, hint: t("mic_missing") }] : [])];
      const [, r, c] = setting("mic", t("set_mic"), "", (change) => choice(options, change, "list"));
      control = c;
      return [group(r)];
    });
    control?.show(now);
  };
  return { box, show };
}
