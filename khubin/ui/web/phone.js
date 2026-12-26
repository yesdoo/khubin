"use strict";
// Settings: using this computer from a phone or Mac. The switch, what to do once, pairing with a QR code, the devices.

/** S.remote is what the core last said: {on, url, published, command, error, code, expires_at, devices, connected}. */
function phoneSection() {
  let waiting = "";                                             // "" | "on" | "off" | "again", which is off first and then "checking"
  let code = null, known = null, last = null;                   // code: {url, code, until}; last: the message we have dealt with
  let asking = "", asked = false, clock = 0;                    // asking: the device about to go; asked: for a code, on our own
  const box = el("div.phone"), now = el("div");
  const onOff = toggle((on) => {
    waiting = on ? "on" : "off";
    code = null;
    asked = false;
    T.send("remote_on", { on });
    draw();
  });
  const top = row(t("remote_switch"), "", onOff);
  box.append(el("p.lead", { lines: t("remote_intro") }), group(top), now);

  const seconds = () => (code ? Math.ceil(code.until - Date.now() / 1000) : 0);
  const newCode = () => { T.send("remote_code"); };

  function checkAgain() {                                       // the core looks for the address only while switching on
    waiting = "again";
    T.send("remote_on", { on: false });
    draw();
  }

  /** React to what the core says, once for each message. */
  function heard() {
    const r = S.remote;
    if (!r || r === last) return;
    last = r;
    if (waiting === "again" && !r.on) {
      waiting = "checking";
      return void T.send("remote_on", { on: true });
    }
    waiting = "";
    const devices = r.devices ?? [], fresh = known && devices.some((d) => !known.has(d.id));
    known = new Set(devices.map((d) => d.id));
    if (r.code) code = { url: r.url, code: r.code, until: r.expires_at };
    else if (!r.on || fresh) code = null;                       // fresh: the code was used, and that device is in the list now
  }

  function show() {
    heard();
    onOff.show(waiting ? waiting !== "off" : Boolean(S.remote ? S.remote.on : S.values.remote?.on));
    draw();
    // Somebody who has no device yet is here to pair one, so a code is ready for them. The first time it also makes the
    // core tell us everything else.
    const wanted = S.remote ? S.remote.on && S.remote.published && !known?.size && seconds() <= 0 : S.values.remote?.on;
    if (wanted && !asked) {
      asked = true;
      newCode();
    }
  }

  function draw() {
    clearInterval(clock);
    const r = S.remote;
    top.explain(r?.error && !waiting ? t("remote_failed", r.error) : "");
    if (waiting && waiting !== "off") now.replaceChildren(group(el("div.row.waiting", {}, el("i.busy"), el("div.label", { text: t(waiting === "on" ? "remote_starting" : "remote_checking") }))));
    else if (!r?.on) now.replaceChildren();
    else if (!r.published) now.replaceChildren(firstTime(r));
    else if (r.problem) now.replaceChildren(troubled(r), devices(r));
    else {
      now.replaceChildren(pairing(), devices(r));
      if (seconds() > 0) clock = setInterval(tick, 1000);
    }
  }

  const again = () => el("div.end", {}, el("button.word.accent", { type: "button", on: { click: checkAgain } }, el("span", { text: t("remote_check") })));

  function firstTime(r) {
    if (r.problem) return troubled(r);
    return group(el("div.row.wide", {}, el("div.label", { lines: t(r.command ? "remote_run" : "remote_no_tailscale") }), r.command ? copyable(r.command) : null, again()));
  }

  /** Something about Tailscale has to be put right first: remote/address.py says what. */
  function troubled(r) {
    return group(el("div.row.wide", {}, el("div.label", { lines: t(`remote_${r.problem}`) }), again()));
  }

  function pairing() {
    const left = seconds();
    if (left <= 0) {
      return group(el("div.row", {}, el("div.name", {}, el("div.label", { text: t("remote_pair") }), code ? el("div.hint", { text: t("remote_expired") }) : null),
        el("div.how", {}, el("button.word.small", { type: "button", on: { click: newCode } }, el("span", { text: t("remote_new") })))));
    }
    const address = code.url.split("#")[0].replace(/\/$/, "");
    return group(el("div.row.pair", {}, qrPicture(code.url, 188), el("div.steps", {},
      el("div.label", { text: t("remote_scan") }),
      el("div.hint", { text: t("remote_type") }),
      el("div.code", {}, el("b", { text: code.code.slice(0, 4) }), el("b", { text: code.code.slice(4) })),
      el("div.hint.left", { text: t("remote_left", clockOf(left)) })), copyable(address)));
  }

  function tick() {
    const left = seconds(), words = $(".left", now);
    if (left > 0 && words) words.textContent = t("remote_left", clockOf(left));
    else draw();
  }

  function devices(r) {
    const all = r.devices ?? [];
    const rows = all.map((d) => {
      const here = (r.connected ?? []).includes(d.name), sure = asking === d.id;
      const go = el(`button.word.small${sure ? ".danger" : ""}`, { type: "button", on: {
        click: () => {
          if (sure) T.send("revoke", { device: d.id });
          asking = sure ? "" : d.id;
          draw();
        } } }, el("span", { text: t(sure ? "remove_sure" : "remove") }));
      return el("div.row", {}, icon(/mac|windows|linux|chrome ?os/i.test(d.name) ? "laptop" : "phone"), el("div.name", {}, el("div.label", { text: d.name }),
        el(`div.hint${here ? ".good" : ""}`, { text: here ? t("remote_now") : d.seen_at ? t("remote_seen", when(d.seen_at)) : "" })), el("div.how", {}, go));
    });
    if (!rows.length) rows.push(el("div.row", {}, el("div.hint", { text: t("remote_nobody") })));
    return el("div", {}, el("h2", { text: t("remote_devices") }), group(...rows));
  }

  return { parts: [box], show, leave: () => clearInterval(clock) };
}

const clockOf = (seconds) => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
