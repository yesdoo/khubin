// The key of this device. The private half is made inside the browser, cannot be read by anybody, this page included,
// and is only ever asked to sign. It is kept in IndexedDB, which is separate for every address and port.

const ALGORITHM = { name: "ECDSA", namedCurve: "P-256" };
const bytes = (text) => new TextEncoder().encode(text);
const base64 = (buffer) => btoa(String.fromCharCode(...new Uint8Array(buffer)));

function store(mode, act) {
  return new Promise((ok, no) => {
    const open = indexedDB.open("tandem", 1);
    open.onupgradeneeded = () => open.result.createObjectStore("device");
    open.onerror = () => no(open.error);
    open.onsuccess = () => {
      const db = open.result;
      const work = db.transaction("device", mode);
      const asked = act(work.objectStore("device"));
      work.oncomplete = () => { db.close(); ok(asked.result); };
      work.onerror = work.onabort = () => { db.close(); no(work.error); };
    };
  });
}

/** {id, key} of the paired device, or undefined. */
export const load = () => store("readonly", (s) => s.get("me"));
export const save = (id, key) => store("readwrite", (s) => s.put({ id, key }, "me"));
export const forget = () => store("readwrite", (s) => s.delete("me"));

/** A new pair of keys: {key (private, stays here), shared (public, for the computer)} */
export async function create() {
  const pair = await crypto.subtle.generateKey(ALGORITHM, false, ["sign", "verify"]);
  return { key: pair.privateKey, shared: base64(await crypto.subtle.exportKey("raw", pair.publicKey)) };
}

export async function sign(key, text) {
  return base64(await crypto.subtle.sign({ name: "ECDSA", hash: "SHA-256" }, key, bytes(text)));
}

/** Of a question exactly as this page shows it. The computer works out the same from what it asked; only when both agree
 *  does a signature count. Must match fingerprint() in access.py. */
export async function fingerprint({ id, kind, title, detail, note }) {
  const hash = await crypto.subtle.digest("SHA-256", bytes(JSON.stringify([id, kind, title, detail, note])));
  return [...new Uint8Array(hash)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

/** What this device is called on the computer. */
export function deviceName() {
  const ua = navigator.userAgent;
  const touch = navigator.maxTouchPoints > 1;
  const kind = /iPhone/.test(ua) ? "iPhone" : /iPad/.test(ua) || (/Macintosh/.test(ua) && touch) ? "iPad" : /Macintosh/.test(ua) ? "Mac"
    : /Android/.test(ua) ? "Android" : /Windows/.test(ua) ? "Windows" : /Linux/.test(ua) ? "Linux" : "Browser";
  const app = isHomeScreenApp() ? "app" : /EdgiOS|Edg\//.test(ua) ? "Edge" : /FxiOS|Firefox/.test(ua) ? "Firefox"
    : /CriOS|Chrome/.test(ua) ? "Chrome" : /Safari/.test(ua) ? "Safari" : "";
  return app ? `${kind} (${app})` : kind;
}

export const isHomeScreenApp = () => navigator.standalone === true || matchMedia("(display-mode: standalone)").matches;
