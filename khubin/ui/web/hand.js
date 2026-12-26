"use strict";
// Lines as a hand draws them: not quite round, not quite straight, and the same every time for the same place.

function randomFor(...place) {
  let s = place.reduce((sum, v) => (sum * 31 + Math.round(v)) % 2147483647, 17) || 1;
  return () => (s = (s * 48271) % 2147483647) / 2147483647;
}

const n1 = (v) => Math.round(v * 10) / 10;

/** A smooth line through points (Catmull-Rom, written as Bezier curves). */
function through(points) {
  let d = `M${n1(points[0][0])} ${n1(points[0][1])}`;
  for (let i = 0; i < points.length - 1; i++) {
    const [a, b, c, e] = [points[i - 1] ?? points[i], points[i], points[i + 1], points[i + 2] ?? points[i + 1]];
    d += `C${n1(b[0] + (c[0] - a[0]) / 6)} ${n1(b[1] + (c[1] - a[1]) / 6)} ${n1(c[0] - (e[0] - b[0]) / 6)} ${n1(c[1] - (e[1] - b[1]) / 6)} ${n1(c[0])} ${n1(c[1])}`;
  }
  return d;
}

/** A loop that overlaps itself a little where it closes, begun at the top and drawn to the left like most people do. */
function loopAround(x, y, rx, ry = rx) {
  const random = randomFor(x, y, rx), from = -1.25 + random() * 0.4, turn = 2 * Math.PI + 0.42 + random() * 0.2;
  const [a, b] = [random() * 6, random() * 6], steps = 14, points = [];
  for (let i = 0; i <= steps; i++) {
    const u = i / steps, at = from - turn * u;
    const r = 1.03 - 0.06 * u + 0.022 * Math.sin(2 * at + a) + 0.012 * Math.sin(3 * at + b);
    points.push([x + rx * r * Math.cos(at), y + ry * r * Math.sin(at)]);
  }
  return [through(points)];
}

/** A box with round corners in one stroke, a little too long at the end. */
function boxAround(x, y, w, h) {
  const random = randomFor(x, y, w, h), r = Math.min(13, w / 3, h / 3), bow = (size) => (random() - 0.5) * Math.min(5, size * 0.03);
  const [right, bottom] = [x + w, y + h];
  return [`M${n1(x + r * 1.4)} ${n1(y - 1.5)}`
    + `Q${n1(x + w / 2)} ${n1(y + bow(w))} ${n1(right - r)} ${n1(y + 1)}Q${n1(right)} ${n1(y + 0.5)} ${n1(right + 0.5)} ${n1(y + r)}`
    + `Q${n1(right + bow(h))} ${n1(y + h / 2)} ${n1(right)} ${n1(bottom - r)}Q${n1(right)} ${n1(bottom)} ${n1(right - r)} ${n1(bottom)}`
    + `Q${n1(x + w / 2)} ${n1(bottom + bow(w))} ${n1(x + r)} ${n1(bottom + 0.5)}Q${n1(x)} ${n1(bottom)} ${n1(x)} ${n1(bottom - r)}`
    + `Q${n1(x + bow(h))} ${n1(y + h / 2)} ${n1(x - 0.5)} ${n1(y + r)}Q${n1(x)} ${n1(y + 1.5)} ${n1(x + r)} ${n1(y + 1)}L${n1(x + r + Math.min(20, w / 4))} ${n1(y + 2)}`];
}

/** An arrow with a slight curve whose tip is exactly at (x2, y2). */
function arrowTo(x1, y1, x2, y2) {
  const random = randomFor(x1, y1, x2, y2), [dx, dy] = [x2 - x1, y2 - y1], long = Math.hypot(dx, dy) || 1;
  const bend = (random() < 0.5 ? -1 : 1) * Math.min(26, long * (0.07 + random() * 0.05));
  const [mx, my] = [x1 + dx * 0.5 - (dy / long) * bend, y1 + dy * 0.5 + (dx / long) * bend];
  const at = Math.atan2(y2 - my, x2 - mx), size = Math.min(20, 9 + long * 0.08);
  const barb = (turn, share) => `${n1(x2 - size * share * Math.cos(at + turn))} ${n1(y2 - size * share * Math.sin(at + turn))}`;
  return [`M${n1(x1)} ${n1(y1)}Q${n1(mx)} ${n1(my)} ${n1(x2)} ${n1(y2)}`, `M${barb(0.52, 1)}L${n1(x2)} ${n1(y2)}L${barb(-0.5, 0.94)}`];
}
