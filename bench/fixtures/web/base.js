// What all pages share: language, talking to the server, icons, and telling the server what is really done on the page.
const PAGE = location.pathname.split("/")[1] || "index";
const LANG = new URLSearchParams(location.search).get("lang") === "en" ? "en" : "th";
const t = (th, en) => LANG === "en" ? en : th;
document.documentElement.lang = LANG;
const $ = (q, root = document) => root.querySelector(q);
const $$ = (q, root = document) => [...root.querySelectorAll(q)];
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const money = n => "฿" + Number(n).toLocaleString("en-US");

async function get(app = PAGE) { return (await fetch("/api/" + app)).json(); }
async function act(action, data = {}) {
  const r = await fetch(`/api/${PAGE}/${action}`, { method: "POST", body: JSON.stringify(data) });
  const answer = await r.json();
  if (!r.ok) throw new Error(answer.error);
  return answer;
}
function note(event, data = {}) { navigator.sendBeacon("/log/" + PAGE, JSON.stringify({ event, data })); }

const PATHS = {
  search: "M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14ZM20 20l-4-4", trash: "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5M14 11v5",
  archive: "M4 8v11h16V8M3 4h18v4H3zM10 12h4", star: "M12 3.5l2.6 5.4 5.9.8-4.3 4.1 1 5.9-5.2-2.8-5.2 2.8 1-5.9L3.500 9.700l5.900-.8z",
  mail: "M3 6h18v12H3zM3 7l9 6 9-6", send: "M4 12l16-8-6 16-3-7zM11 13l9-9", pen: "M4 20h4L19 9l-4-4L4 16zM14 6l4 4", file: "M6 3h8l4 4v14H6zM14 3v4h4",
  inbox: "M4 13l3-8h10l3 8v6H4zM4 13h5l1 3h4l1-3h5", back: "M19 12H5M11 6l-6 6 6 6", close: "M6 6l12 12M18 6L6 18", plus: "M12 5v14M5 12h14",
  minus: "M5 12h14", cart: "M3 4h2l2.500 11h10L20 7H6M9 20h.01M17 20h.01", check: "M5 12l5 5 9-10", gear: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6ZM12 3v3M12 18v3"
    + "M3 12h3M18 12h3M5.600 5.600l2.100 2.100M16.300 16.300l2.100 2.100M5.600 18.400l2.100-2.100M16.300 7.700l2.100-2.100", bell: "M6 16V11a6 6 0 0 1 12 0v5l2 2H4zM10 21h4",
  lock: "M6 11h12v9H6zM9 11V7a3 3 0 0 1 6 0v4", user: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8ZM4 21c1-5 4-7 8-7s7 2 8 7", dots: "M5 12h.01M12 12h.01M19 12h.01",
  reply: "M10 8V4L3 11l7 7v-4c5 0 8 1.500 11 6-1-7-5-12-11-12Z", heart: "M12 20C5 15 3 11.500 3 8.500A4.500 4.500 0 0 1 12 7a4.500 4.500 0 0 1 9 1.500c0 3-2 6.500-9 11.500Z",
  down: "M6 9l6 6 6-6", undo: "M9 7L4 12l5 5M4 12h10a6 6 0 0 1 0 12", home: "M4 11l8-7 8 7v9h-5v-6H9v6H4z", download: "M12 4v11M7 11l5 5 5-5M5 20h14",
  bookmark: "M7 4h10v16l-5-4-5 4z", flag: "M6 21V4h12l-2 4 2 4H6",
};
const icon = (name, more = "") => `<svg class="i" viewBox="0 0 24 24" aria-hidden="true" ${more}><path d="${PATHS[name]}"/></svg>`;
const face = (name, size = 34) => {
  const hue = [...name].reduce((a, c) => (a * 31 + c.codePointAt(0)) % 360, 7);
  const letter = [...name.replace(/^คุณ/, "")].find(c => !"เแโใไ".includes(c)) || "?";
  return `<span class="dot" style="background:hsl(${hue} 45% 42%);width:${size}px;height:${size}px">${esc(letter.toUpperCase())}</span>`;
};

let toastTimer;
function toast(text, undo) {
  $(".toast")?.remove();
  const el = document.createElement("div");
  el.className = "toast"; el.setAttribute("role", "status");
  el.innerHTML = `<span>${esc(text)}</span>` + (undo ? `<button>${t("เลิกทำ", "Undo")}</button>` : "");
  if (undo) $("button", el).onclick = () => { el.remove(); undo(); };
  document.body.append(el);
  clearTimeout(toastTimer); toastTimer = setTimeout(() => el.remove(), 5000);
}

// ---- what is really done on the page, for the checks

const nameOf = el => {
  const e = el.closest?.("[data-id],button,a,input,select,textarea,label,[role]") || el;
  return (e.dataset?.id || e.getAttribute?.("aria-label") || e.name || e.innerText || e.id || e.tagName || "").trim().replace(/\s+/g, " ").slice(0, 60);
};
// Page coordinates to pixels of the screen, for a window without borders at the usual zoom.
const onScreen = (x, y) => [(screenX + (outerWidth - innerWidth) / 2 + x) * devicePixelRatio, (screenY + outerHeight - innerHeight + y) * devicePixelRatio];
function spots() {
  const out = {};
  for (const el of $$("[data-spot]")) {
    const r = el.getBoundingClientRect(), [x, y] = onScreen(r.left, r.top);
    if (r.width) out[el.dataset.spot] = [x, y, r.width * devicePixelRatio, r.height * devicePixelRatio].map(Math.round);
  }
  return out;
}
const later = (ms, f) => { let id; return (...a) => { clearTimeout(id); id = setTimeout(() => f(...a), ms); }; };
const told = {};
const tellSpots = later(250, () => {
  const s = spots(), text = JSON.stringify(s);
  if (Object.keys(s).length && text !== told.spots) { told.spots = text; note("spots", s); }
});
addEventListener("load", () => {
  note("open", { title: document.title, path: location.pathname + location.search, w: innerWidth, h: innerHeight, dpr: devicePixelRatio });
  tellSpots();
  new MutationObserver(tellSpots).observe(document.body, { childList: true, subtree: true, attributes: true });
});
addEventListener("pagehide", () => note("close"));
document.addEventListener("visibilitychange", () => note(document.visibilityState === "visible" ? "shown" : "hidden"));
addEventListener("resize", tellSpots);
addEventListener("pointerdown", e => note("press", { what: nameOf(e.target), at: onScreen(e.clientX, e.clientY).map(Math.round), button: e.button }), true);
document.addEventListener("input", e => {
  const el = e.target;
  note("typed", { field: el.name || el.id || nameOf(el), length: String(el.value ?? el.innerText ?? "").length });
}, true);
const tellScroll = {};
document.addEventListener("scroll", e => {
  const el = e.target === document ? document.scrollingElement : e.target, pane = e.target === document ? "page" : el.dataset?.pane || el.id || "pane";
  tellScroll[pane] ??= later(90, () => note("scrolled", { pane, y: Math.round(el.scrollTop), end: Math.round(el.scrollHeight - el.clientHeight) }));
  tellScroll[pane](); tellSpots();
}, true);
