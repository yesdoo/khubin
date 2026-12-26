// Keeps the page itself on the phone. Without this, opening it while the computer sleeps or Tandem is closed would only
// show the browser's own error; with it the page opens, says what is wrong, and goes on by itself as soon as it can.
// Nothing from the desktop ever comes here: only the files of the page, which are the same for everybody.

const BUILD = "{build}";
const FILES = "{files}".split(" ");
const KEPT = `tandem-${BUILD}`;
const PATIENCE = 3500;              // ms for the computer to answer

self.addEventListener("install", (e) => e.waitUntil((async () => {
  await (await caches.open(KEPT)).addAll(["/", ...FILES.map((f) => `/v/${BUILD}${f}`)]);
  await self.skipWaiting();
})()));

self.addEventListener("activate", (e) => e.waitUntil((async () => {
  for (const name of await caches.keys()) if (name !== KEPT) await caches.delete(name);
  await self.clients.claim();
})()));

self.addEventListener("fetch", (e) => {
  const { pathname } = new URL(e.request.url);
  if (e.request.mode === "navigate" && pathname === "/") e.respondWith(page(e));
  else if (pathname.startsWith("/v/")) e.respondWith(caches.match(e.request).then((kept) => kept ?? fetch(e.request)));
});

/** The page as the computer sends it now, or the kept one when nobody answers. */
async function page(e) {
  let answer;
  try {
    answer = await fetch(e.request, { signal: AbortSignal.timeout(PATIENCE) });
  } catch { /* no answer: see below */ }
  if (answer && answer.status < 500) {
    e.waitUntil(renew(answer.clone()));
    return answer;
  }
  return (await caches.match("/")) ?? answer ?? Response.error();
}

/** It may have another language by now. One of another build brings its own keeper. */
async function renew(answer) {
  if (answer.ok && (await answer.clone().text()).includes(`data-build="${BUILD}"`)) await (await caches.open(KEPT)).put("/", answer);
}
