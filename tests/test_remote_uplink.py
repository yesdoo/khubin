"""The voice on lines of every kind: the page's own uplink.js on made-up lines, with a clock of its own. Stop must never wait
long behind the voice, and the voice must use what the line can carry."""
import pytest

from tests.remote_pages.browser import browser
from tests.remote_pages.kit import page_server

# Speaks for 5 s, 20 ms at a time, after 400 ms that come at once; `after`: another line from the third second on.
SPEAK = """async ({ module, kbit, rtt, after }) => {
  const { Uplink } = await import(module);
  let clock = 0;
  const events = [];
  const at = (when, act) => events.push({ when, act });
  const real = performance.now;
  performance.now = () => clock;
  let free = 0, arrived = 0, last = 0, small = 0, hopeless = false;
  const waits = [], order = [];
  const line = { kbit, rtt };
  const up = new Uplink((message) => {
    const packets = (message.length - 1) / (message[0] === 2 ? 320 : 163);
    if (message[0] === 3) small += packets;
    free = Math.max(free, clock) + (message.length + 150) * 8 / line.kbit;      // 150: what WebSocket, TLS, TCP and WireGuard add
    const there = free + line.rtt / 2;
    at(there, () => { arrived += packets; last = clock; });
    at(there + line.rtt / 2, () => up.confirmed());
  });
  for (let when = 0; when <= 5000; when += 20) for (let n = when ? 1 : 20; n; n -= 1) at(when, () => { hopeless ||= !up.push(new ArrayBuffer(320)); });
  for (let when = 110; when <= 5000; when += 50) at(when, () => waits.push(Math.max(0, free - clock)));          // Stop, pressed now
  if (after) at(3000, () => Object.assign(line, after));
  at(5001, () => up.then(() => order.push(arrived)));
  while (events.length) {
    events.sort((a, b) => a.when - b.when);                                                 // stable: first come, first served
    const { when, act } = events.shift();
    clock = Math.max(clock, when);
    act();
  }
  performance.now = real;
  waits.sort((a, b) => a - b);
  return { arrived, late: last - line.rtt / 2 - 5000, stop: waits[Math.floor(0.95 * waits.length)], small: small / arrived, hopeless, ended: order.length };
}"""


async def test_voice_and_stop_on_every_kind_of_line():
    async with page_server() as r, browser("chrome") as b:
        page = await b.new_page()
        await page.goto(r.origin)
        wrong = []
        #      kbit/s, there and back in ms, ms that the voice may be late, share of it that may go in 4 bits
        for kbit, rtt, late, small in ((5000, 20, 50, 0), (1000, 150, 50, 0), (1000, 500, 100, 0.4), (256, 30, 100, 0), (256, 300, 200, 0.4), (192, 150, 250, 0.1), (160, 30, 400, 0.2),
                                       (128, 30, 1200, 0.5), (128, 300, 1500, 0.8), (96, 100, 1600, 0.9), (64, 50, 4000, 1), (1000, 1200, 3000, 1)):
            got = await page.evaluate(SPEAK, {"module": f"/v/{r._build}/uplink.js", "kbit": kbit, "rtt": rtt})
            print(kbit, rtt, {k: round(v, 2) for k, v in got.items()})
            if got["arrived"] != 270 or got["ended"] != 1 or got["hopeless"] or got["late"] > late or got["small"] > small or got["stop"] > 350:
                wrong.append((kbit, rtt, got))
        assert not wrong


@pytest.mark.parametrize("before, after, late", [((5000, 20), (400, 300), 200), ((5000, 20), (128, 200), 1200), ((400, 300), (5000, 20), 50)])
async def test_the_way_changes_in_the_middle_of_a_sentence(before, after, late):
    """From Wi-Fi to mobile data and back: with Tailscale the line stays the same, only the way is another."""
    async with page_server() as r, browser("chrome") as b:
        page = await b.new_page()
        await page.goto(r.origin)
        got = await page.evaluate(SPEAK, {"module": f"/v/{r._build}/uplink.js", "kbit": before[0], "rtt": before[1], "after": {"kbit": after[0], "rtt": after[1]}})
        assert got["arrived"] == 270 and got["late"] < late and got["stop"] < 350, got


async def test_a_line_that_carries_nothing_is_given_up():
    async with page_server() as r, browser("chrome") as b:
        page = await b.new_page()
        await page.goto(r.origin)
        assert await page.evaluate("""async (module) => {
            const { Uplink } = await import(module);
            const up = new Uplink(() => {});
            let packets = 0;
            while (up.push(new ArrayBuffer(320))) packets += 1;
            const lost = up.reset();
            return [packets > 450 && packets < 520, lost, up.reset()] }""", f"/v/{r._build}/uplink.js") == [True, True, False]
