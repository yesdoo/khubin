"use strict";
// Tells Python how things look from inside a page, and tries everything that a page of ours must not be able to do.

const refused = [];
document.addEventListener("securitypolicyviolation", (e) => refused.push(e.effectiveDirective));
const field = $("#field");

T.on("echo", (p) => T.send("echo", p));
T.on("focus", () => field.focus());
T.on("later", ({ ms }) => setTimeout(() => T.send("later"), ms));
T.on("fail", () => { throw new Error("on purpose"); });

T.on("facts", () => T.send("facts", {
  w: innerWidth, h: innerHeight, k: devicePixelRatio, calm: calm.matches, back: getComputedStyle(document.body).backgroundColor,
  css: ["color: color-mix(in srgb, red, blue)", "color: rgb(from red r g b / .5)", "inset: 0"].map((rule) => CSS.supports(...rule.split(/: (.*)/))),
  has: CSS.supports("selector(:has(a))"), property: getComputedStyle(field).getPropertyValue("--ease") !== "",
}));

const attempt = async (act) => {
  try {
    return String(await act());
  } catch (e) {
    return `refused: ${e.name}`;
  }
};

T.on("break_out", async () => {
  const out = {
    script_from_text: await attempt(() => {
      const s = document.createElement("script");
      s.textContent = "globalThis.broken = 1";
      document.head.append(s);
      return globalThis.broken;
    }),
    eval: await attempt(() => (0, eval)("1 + 1")),
    fetch: await attempt(() => fetch("https://example.com/")),
    own_program: await attempt(() => fetch("../page.py")),
    picture: await attempt(() => new Promise((yes, no) => { Object.assign(new Image(), { onload: () => yes("loaded"), onerror: () => no(new Error("no")), src: "https://example.com/a.png" }); })),
    window: await attempt(() => open("https://example.com/")),
    cookie: await attempt(() => { document.cookie = "a=1; max-age=9999"; return document.cookie; }),
  };
  T.send("broken_out", { out, refused });
  setTimeout(() => { location.href = "https://example.com/"; }, 50);
});

fonts.then(() => T.send("ready", { fonts: [...document.fonts].filter((f) => f.status === "loaded").length }));
