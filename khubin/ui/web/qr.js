"use strict";
// QR codes (ISO/IEC 18004) for a short text: bytes, error correction level M, versions 1 to 10 (up to 213 bytes).

/** The modules of the smallest code that holds the text, as rows of true (dark) and false. mask: only for tests. */
const qrCode = (() => {
  // For each version: error correction codewords per block, then [blocks, data codewords in each] once or twice.
  const BLOCKS = [null, [10, [1, 16]], [16, [1, 28]], [26, [1, 44]], [18, [2, 32]], [24, [2, 43]], [16, [4, 27]], [18, [4, 31]],
    [22, [2, 38], [2, 39]], [22, [3, 36], [2, 37]], [26, [4, 43], [1, 44]]];
  const ALIGNED = [null, [], [6, 18], [6, 22], [6, 26], [6, 30], [6, 34], [6, 22, 38], [6, 24, 42], [6, 26, 46], [6, 28, 50]];
  const MASKS = [(r, c) => (r + c) % 2, (r) => r % 2, (r, c) => c % 3, (r, c) => (r + c) % 3, (r, c) => (Math.floor(r / 2) + Math.floor(c / 3)) % 2,
    (r, c) => ((r * c) % 2) + ((r * c) % 3), (r, c) => (((r * c) % 2) + ((r * c) % 3)) % 2, (r, c) => (((r + c) % 2) + ((r * c) % 3)) % 2];

  // Arithmetic in the field of 256 elements that Reed-Solomon codes work in.
  const EXP = [], LOG = [];
  for (let i = 0, v = 1; i < 255; i++, v = v & 128 ? (v << 1) ^ 0x11d : v << 1) [EXP[i], LOG[v]] = [v, i];
  const times = (a, b) => (a && b ? EXP[(LOG[a] + LOG[b]) % 255] : 0);

  function correction(data, count) {
    let divisor = [1];
    for (let i = 0; i < count; i++) {
      const next = Array(divisor.length + 1).fill(0);
      divisor.forEach((v, k) => { next[k] ^= v; next[k + 1] ^= times(v, EXP[i]); });
      divisor = next;
    }
    const rest = [...data, ...Array(count).fill(0)];
    for (let i = 0; i < data.length; i++) {
      const factor = rest[i];
      divisor.forEach((v, k) => { rest[i + k] ^= times(v, factor); });
    }
    return rest.slice(data.length);
  }

  const groups = (version) => BLOCKS[version].slice(1).flatMap(([n, size]) => Array(n).fill(size));
  const room = (version) => groups(version).reduce((a, b) => a + b, 0);

  /** Length and text as bits, filled up and cut into blocks, with the correction codewords of each block. */
  function codewords(bytes, version) {
    const bits = [], add = (value, n) => { while (n--) bits.push((value >> n) & 1); };
    add(4, 4);                                                  // "bytes follow"
    add(bytes.length, version < 10 ? 8 : 16);
    for (const b of bytes) add(b, 8);
    const all = room(version) * 8;
    add(0, Math.min(4, all - bits.length));
    while (bits.length % 8) bits.push(0);
    for (let filler = 0xec; bits.length < all; filler ^= 0xec ^ 0x11) add(filler, 8);
    const data = [];
    for (let i = 0; i < bits.length; i += 8) data.push(parseInt(bits.slice(i, i + 8).join(""), 2));
    const blocks = [];
    for (const size of groups(version)) blocks.push(data.splice(0, size));
    const extra = blocks.map((b) => correction(b, BLOCKS[version][0]));
    const mixed = (rows) => Array.from({ length: Math.max(...rows.map((r) => r.length)) }, (_, i) => rows.map((r) => r[i])).flat().filter((v) => v !== undefined);
    return [...mixed(blocks), ...mixed(extra)];
  }

  /** Bits followed by the remainder of their division by a polynomial, as format and version are written. */
  function protect(value, bits, polynomial) {
    let rest = value << bits;
    for (let i = 31 - Math.clz32(rest); i >= bits; i--) if ((rest >> i) & 1) rest ^= polynomial << (i - bits);
    return (value << bits) | rest;
  }

  /** The parts that are the same for every text of this version; null where data goes. */
  function frame(version) {
    const size = 17 + 4 * version, m = Array.from({ length: size }, () => Array(size).fill(null));
    const square = (row, col, half, dark) => {
      for (let r = -half; r <= half; r++) for (let c = -half; c <= half; c++) if (m[row + r]?.[col + c] !== undefined) m[row + r][col + c] = dark(Math.max(Math.abs(r), Math.abs(c)));
    };
    for (const [r, c] of [[3, 3], [3, size - 4], [size - 4, 3]]) square(r, c, 4, (d) => d !== 2 && d !== 4);
    const last = size - 7;
    for (const r of ALIGNED[version]) for (const c of ALIGNED[version]) {
      if (!((r === 6 && c === 6) || (r === 6 && c === last) || (r === last && c === 6))) square(r, c, 2, (d) => d !== 1);
    }
    for (let i = 8; i < size - 8; i++) m[6][i] = m[i][6] = i % 2 === 0;
    return m;
  }

  function writeFormat(m, version, mask) {
    const size = m.length, bits = protect(mask, 10, 0x537) ^ 0x5412;     // level M is written as 00 before the mask
    const bit = (i) => ((bits >> i) & 1) === 1;
    for (let i = 0; i < 15; i++) {
      m[i < 6 ? i : i < 8 ? i + 1 : size - 15 + i][8] = bit(i);
      m[8][i < 8 ? size - 1 - i : i < 9 ? 7 : 14 - i] = bit(i);
    }
    m[size - 8][8] = true;
    if (version >= 7) {
      const v = protect(version, 12, 0x1f25);
      for (let i = 0; i < 18; i++) {
        const [a, b] = [Math.floor(i / 3), size - 11 + (i % 3)];
        m[a][b] = m[b][a] = ((v >> i) & 1) === 1;
      }
    }
  }

  function penalty(m) {
    const size = m.length;
    let sum = 0, dark = 0;
    const line = (at) => {
      let run = 0, before = null, seen = "";
      for (let i = 0; i < size; i++) {
        const v = at(i);
        run = v === before ? run + 1 : 1;
        before = v;
        if (run === 5) sum += 3;
        else if (run > 5) sum++;
        seen += v ? "1" : "0";
      }
      for (const pattern of ["10111010000", "00001011101"]) for (let i = seen.indexOf(pattern); i >= 0; i = seen.indexOf(pattern, i + 1)) sum += 40;
    };
    for (let i = 0; i < size; i++) {
      line((k) => m[i][k]);
      line((k) => m[k][i]);
      for (let k = 0; k < size; k++) {
        if (m[i][k]) dark++;
        if (i && k && m[i][k] === m[i - 1][k] && m[i][k] === m[i][k - 1] && m[i][k] === m[i - 1][k - 1]) sum += 3;
      }
    }
    return sum + 10 * Math.floor(Math.abs((dark * 20) / (size * size) - 10));
  }

  return (text, onlyMask = null) => {
    const bytes = [...new TextEncoder().encode(text)];
    const version = BLOCKS.findIndex((b, v) => b && bytes.length + (v < 10 ? 2 : 3) <= room(v));
    if (version < 0) throw new RangeError("this text is too long for a QR code");
    const bits = codewords(bytes, version).flatMap((v) => [7, 6, 5, 4, 3, 2, 1, 0].map((i) => ((v >> i) & 1) === 1));
    const make = (mask) => {
      const m = frame(version), size = m.length;
      writeFormat(m, version, mask);
      let next = 0;
      for (let right = size - 1, up = true; right > 0; right -= 2, up = !up) {
        if (right === 6) right--;                               // the column of the timing pattern holds no data
        for (let i = 0; i < size; i++) {
          const r = up ? size - 1 - i : i;
          for (const c of [right, right - 1]) if (m[r][c] === null) m[r][c] = (bits[next++] ?? false) !== (MASKS[mask](r, c) === 0);
        }
      }
      return m;
    };
    if (onlyMask !== null) return make(onlyMask);
    return MASKS.map((_, i) => make(i)).map((m) => [penalty(m), m]).sort((a, b) => a[0] - b[0])[0][1];
  };
})();

/** The code as a picture: dark on white with the quiet edge that cameras need, whatever colours the page has. */
function qrPicture(text, size) {
  const m = qrCode(text), all = m.length + 8;
  let d = "";
  m.forEach((row, y) => {
    for (let x = 0; x < row.length; x++) {
      const from = x;
      while (row[x]) x++;
      if (x > from) d += `M${from + 4} ${y + 4}h${x - from}v1h${from - x}z`;
    }
  });
  return svg("svg", { viewBox: `0 0 ${all} ${all}`, width: size, height: size, class: "qr", "shape-rendering": "crispEdges" },
    svg("path", { d: `M0 0h${all}v${all}H0z`, fill: "#fff" }), svg("path", { d, fill: "#000" }));
}
