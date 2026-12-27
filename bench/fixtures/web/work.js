// Widgets as office web applications have them, on top of base.js. They are plain boxes without a role or a name, and where a
// real one only takes the mouse, so do these: calendars, boxes to tick, lists that open below a field, dialogs over dialogs.
const MONTH = ["มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน", "กรกฎาคม", "สิงหาคม", "กันยายน", "ตุลาคม", "พฤศจิกายน", "ธันวาคม"];
const MON = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."];
const WEEKDAY = ["อา", "จ", "อ", "พ", "พฤ", "ศ", "ส"];
const iso = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const dayOf = text => { const [y, m, d] = text.split("-").map(Number); return new Date(y, m - 1, d); };
const fromToday = n => { const d = new Date(); return new Date(d.getFullYear(), d.getMonth(), d.getDate() + n); };
const thaiDate = text => {
  if (!text) return "";
  const d = dayOf(text);
  return LANG === "en" ? d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" }) : `${d.getDate()} ${MON[d.getMonth()]} ${d.getFullYear() + 543}`;
};
const TICK = `<svg viewBox="0 0 24 24"><path d="M5 12l5 5 9-10"/></svg>`;
const tick = (on, more = "") => `<span class="tk ${on === "part" ? "part" : on ? "on" : ""}" ${more}>${on === true ? TICK : ""}</span>`;
const html = text => { const d = document.createElement("div"); d.innerHTML = text; return d.firstElementChild; };

// A box below an element, or above it where there is no room. It goes away with the next click beside it.
function popBelow(at, inside, more = "") {
  $$(".pop").forEach(p => p.remove());
  const p = html(`<div class="pop ${more}">${inside}</div>`);
  document.body.append(p);
  p.place = () => {
    const r = at.getBoundingClientRect(), below = r.bottom + 6 + p.offsetHeight < innerHeight;
    p.style.left = Math.max(8, Math.min(r.left + scrollX, scrollX + innerWidth - p.offsetWidth - 12)) + "px";
    p.style.top = (below ? r.bottom + 6 : Math.max(8, r.top - p.offsetHeight - 6)) + scrollY + "px";
  };
  p.place();
  const beside = e => {
    if (p.isConnected && (p.contains(e.target) || at.contains(e.target))) return;
    p.remove(); removeEventListener("pointerdown", beside, true);
  };
  addEventListener("pointerdown", beside, true);
  return p;
}
// A list to choose from: [[value, text, more classes]]
function choose(at, options, then) {
  const p = popBelow(at, options.map(([v, text, more]) => `<div class="opt ${more || ""}" data-v="${esc(v)}">${text}</div>`).join(""));
  p.style.minWidth = at.offsetWidth + "px"; p.place();
  $$(".opt", p).forEach(o => o.onclick = () => { p.remove(); then(o.dataset.v); });
  return p;
}
// Only the mouse picks a date. show: the month it opens with; first: no day before it.
function calendar(at, { value = "", show = "", first = "" }, then) {
  let month = dayOf(value || show || iso(new Date())); month.setDate(1);
  const p = popBelow(at, "", "cal");
  const draw = () => {
    p.innerHTML = monthTable(month, { value, first }, `<span data-go="-1">‹</span>`, `<span data-go="1">›</span>`);
    $$("[data-go]", p).forEach(b => b.onclick = e => { e.stopPropagation(); month = new Date(month.getFullYear(), month.getMonth() + Number(b.dataset.go), 1); draw(); });
    $$("b[data-day]:not(.off)", p).forEach(b => b.onclick = () => { p.remove(); then(b.dataset.day); });
  };
  draw(); p.place();
  return p;
}
function monthTable(month, { value = "", until = "", first = "" }, left = "<span></span>", right = "<span></span>") {
  const y = month.getFullYear(), m = month.getMonth(), lead = month.getDay(), cells = [];
  for (let i = 0; i < 42; i++) {
    const d = new Date(y, m, 1 - lead + i), s = iso(d), out = d.getMonth() !== m;
    if (i >= 35 && out) break;
    const kinds = [out && "out", first && s < first && "off", !out && (s === value || s === until) && "at", !out && value && until && s > value && s < until && "in", s === iso(new Date()) && "today"];
    cells.push(`<b data-day="${s}" class="${kinds.filter(Boolean).join(" ")}">${d.getDate()}</b>`);
  }
  return `<div class="top">${left}<span>${MONTH[m]} ${y + 543}</span>${right}</div><div class="days">${WEEKDAY.map(w => `<i>${w}</i>`).join("")}${cells.join("")}</div>`;
}
// A dialog on top of whatever is there. buttons: [[text, what to do (false: it stays), class]]
function over(inside, buttons, width = 480) {
  const foot = buttons.map(([text, , cls]) => `<button class="${cls || ""}">${text}</button>`).join("");
  const veil = html(`<div class="veil"><div class="dlg" style="width:${width}px"><div class="in">${inside}</div>${foot && `<div class="foot">${foot}</div>`}</div></div>`);
  document.body.append(veil);
  $$(".foot button", veil).forEach((b, i) => b.onclick = async () => { if (await buttons[i][1]?.(veil) !== false) veil.remove(); });
  return veil;
}
