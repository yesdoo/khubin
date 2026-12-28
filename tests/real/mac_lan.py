"""What macOS does with a program like ours that wants to reach other computers in the local network. An experiment on a throw-away Mac."""
from __future__ import annotations

import json
import os
import plistlib
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import uuid
from pathlib import Path
from typing import Any

if os.environ.get("KHUBIN_REAL_DESKTOP") != "yes" or sys.platform != "darwin":
    raise SystemExit("Only for a throw-away Mac.")

import Quartz as Q  # noqa: E402

from khubin.driver.mac import a11y_api as ax  # noqa: E402
from tests.real import mac_app as M  # noqa: E402

HERE = Path(__file__).resolve().parent
OURS = "io.github.yesdoo.khubin" + os.environ.get("LAN_ID", "")
PORT, PLAIN = 8000, 8011       # the second is not touched by the packet filter
PANE = "x-apple.systempreferences:com.apple.preference.security?Privacy_LocalNetwork"
ABOUT = ("AXRole", "AXSubrole", "AXTitle", "AXDescription", "AXValue", "AXIdentifier", "AXPosition", "AXSize", "AXEnabled", "AXChildren")
sh = lambda text, **k: M.run("/bin/bash", "-c", text, must=False, **k)          # noqa: E731


def say(text: str) -> None:
    print(text, flush=True)


def until(true: Any, seconds: float, pause: float = 0.1) -> Any:
    end = time.monotonic() + seconds
    while not (found := true()) and time.monotonic() < end:
        time.sleep(pause)
    return found


# ---------------------------------------------------------------- what is on the screen


def things(pid: int, most: int = 2500) -> list[dict]:
    out: list[dict] = []
    try:
        ax.patience(3.0)
        waiting = list(ax.get(ax.app(pid), "AXWindows") or [])
        while waiting and len(out) < most:
            el = waiting.pop(0)
            d = ax.several(el, ABOUT)
            waiting[:0] = d.pop("AXChildren", None) or []
            (x, y), (w, h) = d.get("AXPosition") or (0, 0), d.get("AXSize") or (0, 0)
            name = str(d.get("AXTitle") or d.get("AXDescription") or d.get("AXValue") or "").strip()
            out.append({"role": d.get("AXRole", ""), "sub": d.get("AXSubrole"), "name": name, "value": d.get("AXValue"), "id": d.get("AXIdentifier"),
                        "x": x, "y": y, "w": w, "h": h, "el": el})
    except (ax.NoAnswer, ax.NotAllowed) as e:
        say(f"     [reading: {type(e).__name__}]")
    return out


def windows() -> dict[int, dict]:
    return {w["kCGWindowNumber"]: w for w in Q.CGWindowListCopyWindowInfo(Q.kCGWindowListOptionOnScreenOnly, Q.kCGNullWindowID)}


known: set[int] = set()


def questions() -> list[dict]:
    """Windows of macOS that were not there before, and lie above others."""
    return [w for n, w in windows().items() if n not in known and w.get("kCGWindowLayer", 0) > 0 and w["kCGWindowBounds"]["Height"] > 60
            and w.get("kCGWindowOwnerName") not in ("Dock", "Window Server", "Control Center", "SystemUIServer", "Spotlight", "Notification Center", "Wallpaper", "WindowManager")]


def see(name: str) -> None:
    M.run("/usr/sbin/screencapture", "-x", M.out / f"{name}.png", must=False, seconds=20)


def click(x: float, y: float) -> None:
    source = Q.CGEventSourceCreate(Q.kCGEventSourceStateHIDSystemState)
    for kind in (Q.kCGEventMouseMoved, Q.kCGEventLeftMouseDown, Q.kCGEventLeftMouseUp):
        e = Q.CGEventCreateMouseEvent(source, kind, (x, y), 0)
        if kind != Q.kCGEventMouseMoved:
            Q.CGEventSetIntegerValueField(e, Q.kCGMouseEventClickState, 1)
        Q.CGEventPost(Q.kCGHIDEventTap, e)
        time.sleep(0.08)
    time.sleep(0.2)


def question(name: str, seconds: float = 4) -> dict | None:
    """The question of macOS, when there is one: its words, its buttons, and a picture."""
    w = until(questions, seconds)
    if not w:
        return None
    w = w[0]
    time.sleep(0.8)
    see(name)
    all_ = things(w["kCGWindowOwnerPID"])
    texts = [t["name"] for t in all_ if t["role"] == "AXStaticText" and t["name"]]
    buttons = {t["name"]: t for t in all_ if t["role"] == "AXButton" and t["name"]}
    say(f"  ?? {w['kCGWindowOwnerName']} asks (layer {w['kCGWindowLayer']}, {dict(w['kCGWindowBounds'])}): {texts} buttons {list(buttons)}")
    return {"window": w, "texts": texts, "buttons": buttons}


def press(q: dict, *names: str) -> bool:
    b = next((q["buttons"][n] for n in names if n in q["buttons"]), None)
    if not b:
        say(f"     no button {names} there")
        return False
    click(b["x"] + b["w"] / 2, b["y"] + b["h"] / 2)
    gone = until(lambda: q["window"]["kCGWindowNumber"] not in windows(), 5)
    say(f"  -> pressed {b['name']!r}, the question is {'gone' if gone else 'STILL THERE'}")
    return bool(gone)


NO, YES = ("Don’t Allow", "Don't Allow", "ไม่อนุญาต"), ("Allow", "OK", "อนุญาต", "ตกลง")


# ---------------------------------------------------------------- the app


class Signer:
    def __init__(self) -> None:
        f = Path(tempfile.mkdtemp())
        M.run(M.PACKAGING / "make_certificate.sh", f / "made")
        chain, word = f / "probe.keychain-db", (f / "made/password.txt").read_text().strip()
        self.sha1 = sh(f"openssl x509 -in {f}/made/certificate.pem -outform DER | shasum -a 1").split()[0].upper()
        old = re.findall(r'"([^"]+)"', M.run("security", "list-keychains", "-d", "user"))
        M.run("security", "create-keychain", "-p", "probe", chain)
        M.run("security", "set-keychain-settings", "-lut", "7200", chain)
        M.run("security", "unlock-keychain", "-p", "probe", chain)
        M.run("security", "import", f / "made/khubin.p12", "-k", chain, "-f", "pkcs12", "-P", word, "-T", "/usr/bin/codesign")
        M.run("security", "set-key-partition-list", "-S", "apple-tool:,apple:,codesign:", "-s", "-k", "probe", chain)
        M.run("security", "list-keychains", "-d", "user", "-s", chain, *old)

    def sign(self, app: Path, id_: str) -> None:
        M.run("codesign", "--force", "--sign", self.sha1, "--options", "runtime", "--timestamp=none", "--entitlements", M.PACKAGING / "Khubin.selfsigned.entitlements",
              "--identifier", id_, app, seconds=120)


def new_uuid(program: Path) -> str:
    """The linker gives every program a number of its own. Another build of the launcher has another one."""
    data, place = bytearray(program.read_bytes()), 32
    for _ in range(struct.unpack("<I", data[16:20])[0]):
        kind, size = struct.unpack("<2I", data[place:place + 8])
        if kind == 0x1B:
            data[place + 8:place + 24] = uuid.uuid4().bytes
            program.write_bytes(data)
            return M.run("dwarfdump", "--uuid", program, must=False)
        place += size
    raise SystemExit("the launcher has no LC_UUID")


class App:
    def __init__(self, clean: Path, signer: Signer, name: str, id_: str, version: str = "0.9.0", fresh: bool = True):
        self.path, self.name, self.id, self.n = Path(f"/Applications/{name}.app"), name, id_, 0
        new = Path(tempfile.mkdtemp(dir="/Applications", prefix=".probe-")) / f"{name}.app"
        M.run("ditto", clean, new)
        info = plistlib.loads((new / "Contents/Info.plist").read_bytes())
        info |= {"CFBundleIdentifier": id_, "CFBundleName": name, "CFBundleDisplayName": name, "CFBundleShortVersionString": version, "CFBundleVersion": version.replace(".", "00")}
        (new / "Contents/Info.plist").write_bytes(plistlib.dumps(info))
        shutil.copy(HERE / "lan_probe.py", new / "Contents/Resources/app/khubin/lan_probe.py")
        number = new_uuid(new / "Contents/MacOS/Khubin") if fresh else M.run("dwarfdump", "--uuid", new / "Contents/MacOS/Khubin", must=False)
        signer.sign(new, id_)
        if self.path.exists():
            self.path.rename(new.with_name("old.app"))
        new.rename(self.path)
        shutil.rmtree(new.parent, ignore_errors=True)
        say(f"  made {self.path} {id_} {version}: {number}; {M.run('codesign', '--verify', '--strict', '--verbose=1', self.path, must=False)[-60:]}")

    def start(self) -> None:
        self.folder, self.n = Path(tempfile.mkdtemp()), 0
        M.run("open", "-n", self.path, "--args", "-m", "khubin.lan_probe", self.folder)
        until(lambda: (self.folder / "pid").exists(), 30)
        say(f"  {self.name} runs as {(self.folder / 'pid').read_text() if (self.folder / 'pid').exists() else 'NOTHING'}")

    def quit(self) -> None:
        (self.folder / "quit").touch()
        time.sleep(1)

    def send(self, do: str, *with_: Any) -> int:
        self.n += 1
        file = self.folder / f"ask-{self.n:03}.json"
        file.with_suffix(".part").write_text(json.dumps({"do": do, "with": with_}))
        file.with_suffix(".part").rename(file)
        return self.n

    def said(self, n: int, seconds: float = 40) -> dict:
        file = self.folder / f"said-{n:03}.json"
        until(file.exists, seconds, 0.02)
        a = json.loads(file.read_text()) if file.exists() else {"said": "NO ANSWER"}
        a.setdefault("ms", -1)
        return a

    def ask(self, do: str, *with_: Any, note: str = "", seconds: float = 40) -> dict:
        a = self.said(self.send(do, *with_), seconds)
        more = {k: v for k, v in a.items() if k not in ("do", "with", "said", "ms", "at")}
        say(f"     {note or do:<34} {' '.join(map(str, with_)):<34} {a['ms']:>8} ms  {a['said']}" + (f"  {json.dumps(more, ensure_ascii=False)}" if more else ""))
        return a


# ---------------------------------------------------------------- the network


def serve(port: int) -> None:
    s = socket.create_server(("0.0.0.0", port), backlog=50)
    body = b'{"object":"list","data":[{"id":"stand-in","object":"model"}]}'

    def talk(c: socket.socket) -> None:
        with c:
            while data := c.recv(65536):
                if b"/stay" in data:
                    c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
                    continue
                c.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
                return

    def wait() -> None:
        while True:
            threading.Thread(target=talk, args=(s.accept()[0],), daemon=True).start()
    threading.Thread(target=wait, daemon=True).start()


class Net:
    def __init__(self, port: int = 0) -> None:
        """port: of a server on this Mac that the computer in the LAN shall be; 0: one of ours"""
        self.card = re.search(r"interface: (\S+)", sh("route -n get default"))[1]
        self.gateway = re.search(r"gateway: (\S+)", sh("route -n get default"))[1]
        self.own = sh(f"ipconfig getifaddr {self.card}")
        a = self.own.rsplit(".", 1)
        free = [f"{a[0]}.{n}" for n in (200, 201, 202, 203, 204, 205) if n != int(a[1])]
        free = [x for x in free if "1 packets received" not in sh(f"ping -c1 -t1 {x}")]
        self.lan, self.off = free[0], free[1]           # the first gets a server through the packet filter, nobody is at the second
        self.routed, self.tail = "10.99.0.2", "100.64.0.2"
        say(f"  card {self.card}, own address {self.own}, router {self.gateway}; the computer in the LAN will be {self.lan}, a missing one {self.off}")
        if not port:
            serve(PORT)
            serve(PLAIN)
        out = open(M.out / "tunnel.txt", "w")
        subprocess.Popen(["sudo", sys.executable, HERE / "lan_tunnel.py"], stdout=out, stderr=out, stdin=subprocess.DEVNULL)
        until(lambda: "the tunnel is" in (M.out / "tunnel.txt").read_text(), 5)
        there = (self.lan, self.routed, self.tail)
        rules = "".join(f"rdr pass on lo0 inet proto tcp from any to {x} port {PORT} -> 127.0.0.1 port {port or PORT}\n" for x in there)
        rules += "".join(f"pass out quick route-to (lo0 127.0.0.1) inet proto tcp from any to {x} port {PORT} keep state\n" for x in there)
        rules = f"rdr pass on lo0 inet proto tcp from any to {self.lan} port 8099 -> 127.0.0.1 port 8099\n" + rules           # there nobody listens
        rules += f"pass out quick route-to (lo0 127.0.0.1) inet proto tcp from any to {self.lan} port 8099 keep state\n"
        (M.out / "pf.conf").write_text(rules)
        say("  pf: " + sh(f"sudo pfctl -f {M.out}/pf.conf; sudo pfctl -e").replace("\n", " | ")[-300:])
        for x in (*there, self.own):
            say(f"  as root, which may do everything: {x}: " + sh(f"sudo curl -s -m 5 -o /dev/null -w '%{{http_code}} after %{{time_connect}} s, code %{{exitcode}}' http://{x}:{PORT}/v1/models"))
        say(f"  as root, the missing one: " + sh(f"sudo curl -sS -m 20 -w ' %{{time_total}} s, code %{{exitcode}}' http://{self.off}:{PORT}/v1/models"))
        sh("sudo killall dns-sd")
        self.names = subprocess.Popen(["sudo", "dns-sd", "-P", "Khubin try", "_khubintry._tcp", "local", str(PORT), "khubin-try.local", self.lan],
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        sh("echo '100.64.0.2 computer.tail1234.ts.net' | sudo tee -a /etc/hosts")
        time.sleep(1.5)
        say("  as root, the name: " + sh("sudo dscacheutil -q host -a name khubin-try.local").replace("\n", " "))


def facts() -> None:
    M.step(f"macOS {sh('sw_vers -productVersion')} ({sh('sw_vers -buildVersion')}), {sh('csrutil status')}")
    say("  exceptions that this image has: " + sh("defaults read /Library/Preferences/com.apple.network.local-network; defaults read com.apple.network.local-network").replace("\n", " "))
    (M.out / "network.txt").write_text(sh("ifconfig; netstat -rn -f inet; scutil --dns; scutil --proxy; arp -an"))
    say("  name servers: " + " ".join(sorted(set(re.findall(r"nameserver\[\d\] : (\S+)", sh("scutil --dns"))))))
    say("  this Mac is called " + sh("scutil --get LocalHostName") + ".local")


def own_words() -> None:
    M.step("The words of macOS itself, in English and Thai")
    places = "/System/Library/ExtensionKit/Extensions /System/Library/Frameworks/NetworkExtension.framework /System/Library/CoreServices/UserNotificationCenter.app " \
             "/System/Library/PrivateFrameworks/TCC.framework /System/Library/PrivateFrameworks/PrivacySettingsUI.framework /usr/libexec"
    files = sh(f"grep -rlai --include='*.loctable' --include='*.strings' 'local network' {places} 2>/dev/null", seconds=100).splitlines()
    say(f"  {len(files)} files: {files[:12]}")
    for f in files[:12]:
        try:
            d = plistlib.loads(Path(f).read_bytes())
        except Exception as e:
            say(f"  {f}: {type(e).__name__}")
            continue
        for key, en in (d.get("en") or {}).items():
            if isinstance(en, str) and re.search("local network", en, re.I):
                say(f"  {Path(f).parent.parent.parent.name}/{Path(f).name} {key!r}: {en!r} | {(d.get('th') or {}).get(key)!r}")
    for f in files:
        if "NetworkExtension.framework" in f:
            d = plistlib.loads(Path(f).read_bytes())
            say("  buttons and the like: " + str({k: (v, (d.get("th") or {}).get(k)) for k, v in (d.get("en") or {}).items() if isinstance(v, str) and re.search("allow", k + v, re.I) and len(v) < 60}))
    ext = "/System/Library/ExtensionKit/Extensions/SecurityPrivacyExtension.appex/Contents/MacOS/SecurityPrivacyExtension"
    say("  anchors: " + " ".join(sorted(set(sh(f"strings -a {ext} | grep -E '^Privacy_|LocalNetwork'").split()))))


# ---------------------------------------------------------------- System Settings


def settings_pid() -> int:
    return int((M.run("pgrep", "-x", "System Settings", must=False).split() or ["0"])[0])


def pane(name: str, address: str = PANE, wait: float = 5) -> list[dict]:
    M.run("open", address, must=False)
    time.sleep(wait)
    see(name)
    found = things(settings_pid())
    (M.out / f"{name}.txt").write_text("\n".join(f"{t['role']} {t['sub']} {t['id']} {t['name']!r} value={t['value']!r} {t['x']:.0f} {t['y']:.0f} {t['w']:.0f}x{t['h']:.0f}" for t in found))
    title = [t["name"] for t in found if t["role"] == "AXWindow"] + [t["name"] for t in found if t["role"] == "AXHeading"]
    texts = [t["name"] for t in found if t["role"] == "AXStaticText" and t["x"] > (found[0]["x"] + 210 if found else 0)][:14]
    say(f"  {address.split('?')[-1]} shows {title}: {texts}")
    return found


def local_network(name: str) -> None:
    """The row in Privacy & Security, wherever this macOS has it."""
    found = pane(name)
    row = next((t for t in found if re.match(r"(Local Network|เครือข่ายในพื้นที่)", t["name"]) and t["role"] in ("AXButton", "AXRow", "AXCell", "AXStaticText") and t["w"] > 40), None)
    if any(t["role"] in ("AXCheckBox", "AXSwitch") or t["sub"] == "AXSwitch" for t in found):
        say("  the address has led to the switches themselves")
        return
    if not row:
        say("     NO ROW for the local network")
        return
    say(f"  its row: {row['role']} {row['id']} {row['name']!r}, {row['y'] - found[0]['y']:.0f} points below the upper edge of the window")
    ax.act(row["el"], "AXScrollToVisible")
    time.sleep(0.8)
    see(name + "-row")
    if not ax.act(row["el"], "AXPress"):
        row = next(t for t in things(settings_pid()) if t["name"] == row["name"] and t["role"] == row["role"])
        click(row["x"] + row["w"] / 2, row["y"] + row["h"] / 2)
    time.sleep(2)
    see(name + "-list")
    found = things(settings_pid())
    (M.out / f"{name}-list.txt").write_text("\n".join(f"{t['role']} {t['sub']} {t['id']} {t['name']!r} value={t['value']!r} {t['x']:.0f} {t['y']:.0f} {t['w']:.0f}x{t['h']:.0f}" for t in found))
    say(f"  the list: {[t['name'] for t in found if t['role'] in ('AXWindow', 'AXStaticText', 'AXButton') and t['x'] > found[0]['x'] + 210 and t['name']][:16]}")


def switches() -> list[tuple[str, dict]]:
    """(the text in the same row, the switch)"""
    found = things(settings_pid())
    edge = next((t["x"] + t["w"] for t in found if t["role"] == "AXOutline"), 0)
    found = [t for t in found if t["x"] >= edge]
    out = []
    for s in found:
        if s["role"] in ("AXCheckBox", "AXSwitch") or s["sub"] == "AXSwitch":
            beside = [t["name"] for t in found if t["role"] == "AXStaticText" and abs((t["y"] + t["h"] / 2) - (s["y"] + s["h"] / 2)) < 12 and t["name"]]
            out.append((s["name"] if s["name"] and s["name"] not in ("0", "1") else " ".join(beside), s))
    return out


def switch(app: str, on: bool, picture: str, wait: float = 1.2) -> None:
    all_ = switches()
    say(f"  switches: {[(n, s['value']) for n, s in all_]}")
    s = next((s for n, s in all_ if n == app or n.startswith(app + ",")), None)
    if not s:
        say(f"     NO SWITCH for {app}")
        return
    if bool(s["value"]) != on:
        click(s["x"] + s["w"] / 2, s["y"] + s["h"] / 2)
        if wait:
            time.sleep(wait)
        else:
            return
    see(picture)
    q = questions()
    say(f"  the switch of {app} is now {[(n, s['value']) for n, s in switches()]}" + (f", and somebody asks: {[w['kCGWindowOwnerName'] for w in q]}" if q else ", without any password"))


# ---------------------------------------------------------------- the parts


def quiet(a: App, net: Net) -> None:
    for note, do, *with_ in (("this computer itself", "tcp", "127.0.0.1", PLAIN), ("its own address in the LAN", "tcp", net.own, PLAIN), ("a private address behind the router", "tcp", net.routed, PORT),
                             ("Tailscale's kind of address", "tcp", net.tail, PORT), ("a name of Tailscale", "tcp", "computer.tail1234.ts.net", PORT), ("the internet", "tcp", "1.1.1.1", 443), ("a name of the internet", "name", "example.com")):
        a.ask(do, *with_, note=note)
        if q := question("unexpected-" + re.sub(r"\W+", "-", note), 1.2):
            say(f"  !! {note}: macOS asks")
            press(q, *YES)


def lan(a: App, net: Net, times: int = 1, note: str = "a computer in the LAN") -> dict:
    for i in range(times):
        r = a.ask("tcp", net.lan, PORT, note=note)
        if i + 1 < times:
            time.sleep(1)
    return r


def refused_then_allowed(clean: Path, signer: Signer, net: Net) -> App:
    M.step("Khubin itself, signed with a certificate of our own: what needs the permission")
    a = App(clean, signer, "Khubin", OURS)
    a.start()
    quiet(a, net)
    M.step("The router")
    a.ask("tcp", net.gateway, 53, note="the router, port 53")
    a.ask("tcp", net.gateway, 9, note="the router, a closed port")
    q = question("router", 2.5)
    say(f"  the router alone: {'macOS asks' if q else 'no question'}")
    M.step("A computer in the LAN, for the first time")
    waiting, blocked = a.send("nw", net.lan, PORT, 25), a.send("tcp", net.lan, PORT, None)
    lan(a, net, note="the first try")
    q = q or question("question", 5)
    say("  while macOS asks:")
    lan(a, net, 4)
    a.ask("http", f"http://{net.lan}:{PORT}/v1", note="what aiohttp says")
    a.ask("words", f"http://{net.lan}:{PORT}/v1", note="what a person reads today")
    say(f"     the one that blocks: {a.said(blocked, 1)}")
    if q:
        press(q, *NO)
    say(f"     Apple's own framework, from the first try on: {a.said(waiting, 30)['said']}")
    M.step("Refused")
    lan(a, net, 4)
    say(f"  does macOS ask again? {'YES' if question('again', 2) else 'no'}")
    a.ask("http", f"http://{net.lan}:{PORT}/v1", note="what aiohttp says")
    a.ask("words", f"http://{net.lan}:{PORT}/v1", note="what a person reads today")
    a.ask("nw", net.lan, PORT, 3, note="Apple's own framework")
    a.ask("udp", net.lan, note="UDP")
    a.ask("tcp", net.off, PORT, 12, note="a computer that is off")
    a.ask("name", "khubin-try.local", note="a .local name")
    a.ask("words", f"http://khubin-try.local:{PORT}/v1", note="what a person reads today")
    a.ask("name", sh("scutil --get LocalHostName") + ".local", note="the .local name of this Mac")
    a.ask("tcp", net.gateway, 53, note="the router, port 53")
    quiet(a, net)
    M.step("The router when it is not the name server")
    card = M.run("networksetup", "-listallnetworkservices", must=False).splitlines()[-1]
    say("  " + sh(f"sudo networksetup -setdnsservers '{card}' 1.1.1.1; sleep 2; scutil --dns | grep nameserver | sort -u").replace("\n", " "))
    a.ask("tcp", net.gateway, 53, note="the router, port 53")
    a.ask("tcp", net.gateway, 9, note="the router, a closed port")
    say("  " + sh(f"sudo networksetup -setdnsservers '{card}' empty; sleep 2; scutil --dns | grep nameserver | sort -u").replace("\n", " "))
    a.ask("tcp", net.gateway, 53, 2, note="the router, name server again")
    M.step("In System Settings")
    local_network("settings-refused")
    switch("Khubin", True, "settings-switched-on")
    say("  right after it was switched on, the same process:")
    lan(a, net, 3)
    a.ask("nw", net.lan, PORT, 3, note="Apple's own framework")
    a.ask("tcp", net.off, PORT, 12, note="a computer that is off")
    a.ask("tcp", net.off, PORT, None, note="the same, blocking", seconds=90)
    a.ask("words", f"http://{net.off}:{PORT}/v1", note="what a person reads then")
    a.ask("tcp", net.gateway, 9, note="the router, a closed port")
    a.ask("name", "khubin-try.local", note="a .local name")
    a.ask("words", f"http://khubin-try.local:{PORT}/v1", note="with the name")
    a.ask("name", "nobody-is-called-this.local", note="a .local name of nobody")
    M.step("Switched off while a connection is open")
    held = a.send("hold", net.lan, PORT, 12)
    time.sleep(3)
    switch("Khubin", False, "settings-switched-off")
    say(f"     the open connection: {a.said(held)['said']}")
    lan(a, net, 2)
    M.step("Khubin started anew while it is refused")
    a.quit()
    a.start()
    lan(a, net, 2)
    say(f"  does macOS ask again? {'YES' if question('again-new-process', 2) else 'no'}")
    switch("Khubin", True, "settings-on-again")
    lan(a, net, 1)
    a.quit()
    return a


def updated(clean: Path, signer: Signer, net: Net) -> None:
    for version, fresh in (("0.9.1", True), ("0.9.2", True)):
        M.step(f"An update to {version}: another build of the launcher, the same certificate")
        a = App(clean, signer, "Khubin", OURS, version, fresh)
        a.start()
        lan(a, net, 3)
        q = question(f"after-update-{version}", 2)
        say(f"  does macOS ask again? {'YES' if q else 'no'}")
        if q:
            press(q, *YES)
            lan(a, net, 2)
        a.quit()
    local_network("settings-after-update")
    say(f"  switches: {[(n, s['value']) for n, s in switches()]}")


def by_name_and_allowed(clean: Path, signer: Signer, net: Net) -> None:
    M.step("Another app, which begins with a .local name, and the person allows it")
    a = App(clean, signer, "Khubin B", OURS + ".b")
    a.start()
    a.ask("name", "khubin-try.local", note="a .local name, the first try")
    q = question("question-name", 5)
    say(f"  a .local name alone: {'macOS asks' if q else 'no question'}")
    waiting, blocked = a.send("nw", net.lan, PORT, 25), a.send("tcp", net.lan, PORT, None)
    lan(a, net, 2)
    q = q or question("question-name-2", 4)
    a.ask("name", "khubin-try.local", note="a .local name while macOS asks")
    if q:
        t = time.monotonic()
        press(q, *YES)
        for _ in range(4):
            say(f"  {time.monotonic() - t:.1f} s after the yes:")
            lan(a, net)
            time.sleep(0.3)
    a.ask("name", "khubin-try.local", note="a .local name")
    say(f"     the one that blocks: {a.said(blocked, 2)}")
    say(f"     Apple's own framework, from the first try on: {a.said(waiting, 45)['said']}")
    for i in range(3):
        a.ask("tcp", net.off, PORT, 6, note="a computer that is off")
    a.ask("nw", net.off, PORT, 6, note="the same with Apple's framework")
    a.ask("tcp", net.off, PORT, None, note="the same, blocking", seconds=90)
    a.ask("tcp", net.off, PORT, 6, note="and right after it")
    a.ask("words", f"http://{net.off}:{PORT}/v1", note="what a person reads then")
    a.ask("tcp", net.lan, 8099, note="on, but nothing at this port")
    a.ask("name", "nobody-is-called-this.local", note="a .local name of nobody")
    a.quit()
    for n in (1, 2):
        M.step(f"An update of an app that is allowed, number {n}: another build of the launcher, the same certificate")
        a = App(clean, signer, "Khubin B", OURS + ".b", f"0.9.{n}")
        a.start()
        lan(a, net, 4)
        q = question(f"after-update-allowed-{n}", 2)
        say(f"  does macOS ask again? {'YES' if q else 'no'}")
        if q:
            press(q, *YES)
            lan(a, net, 2)
        a.quit()


def name_first(clean: Path, signer: Signer, net: Net) -> None:
    M.step("An app that begins with a .local name which this Mac has to ask others for")
    a = App(clean, signer, "Khubin D", OURS + ".d")
    a.start()
    first = a.send("name", "nobody-is-called-this.local")
    q = question("question-name-first", 6)
    say(f"  a .local name alone: {'macOS asks' if q else 'no question'}")
    say(f"     the first try: {a.said(first, 40)}")
    lan(a, net, 1, note="a computer in the LAN")
    q = q or question("question-name-first-2", 3)
    pending = a.send("name", "khubin-try.local")
    time.sleep(3)
    if q:
        t = time.time()
        press(q, *YES)
        r = a.said(pending, 60)
        say(f"     looked up while macOS asked: {r['said']}, {r['at'] + r['ms'] / 1000 - t:.1f} s after the yes")
    a.quit()


def final(clean: Path, signer: Signer, net: Net) -> None:
    M.step("The finished patch in the app, without its window")
    root = HERE.parents[1]
    shutil.rmtree(clean / "Contents/Resources/app/khubin")
    shutil.copytree(root / "khubin", clean / "Contents/Resources/app/khubin", ignore=shutil.ignore_patterns("__pycache__"))
    name, there, off = (f"http://{x}:{PORT}/v1" for x in ("khubin-try.local", net.lan, net.off))
    for letter, address, wait, answer, then in (("E", name, 20, YES, False), ("F", name, 3, NO, False), ("G", there, 3, NO, True), ("H", off, 3, YES, False)):
        a = App(clean, signer, f"Khubin {letter}", f"{OURS}.{letter.lower()}")
        a.start()
        n = a.send("connect", address)
        q = question(f"final-{letter}", 8)
        say(f"  {address}: {'macOS asks' if q else 'NO QUESTION'}")
        time.sleep(wait)
        t = time.time()
        if q:
            press(q, *answer)
        if then:
            time.sleep(3)
            local_network(f"final-{letter}-settings")
            t = time.time()
            switch(a.name, True, f"final-{letter}-on", 0)
        r = a.said(n, 170)
        say(f"     {'switched on' if then else answer[0]} after {wait} s -> {r.get('at', 0) + r['ms'] / 1000 - t:.1f} s later: {json.dumps(r, ensure_ascii=False)}")
        a.quit()


def in_thai(clean: Path, signer: Signer, net: Net) -> None:
    M.step("In Thai")
    M.run("defaults", "write", "-g", "AppleLanguages", "-array", "th-TH", "en-US")
    sh("sudo defaults write /Library/Preferences/.GlobalPreferences AppleLanguages -array th-TH en-US; sudo killall cfprefsd nehelper; killall cfprefsd 'System Settings' UserNotificationCenter")
    time.sleep(2)
    a = App(clean, signer, "Khubin C", OURS + ".c")
    a.start()
    lan(a, net, 1)
    q = question("question-thai", 5)
    lan(a, net, 1)
    if q:
        press(q, *YES)
    local_network("settings-thai")
    say(f"  switches: {[(n, s['value']) for n, s in switches()]}")
    a.quit()
    M.run("defaults", "delete", "-g", "AppleLanguages", must=False)
    M.run("killall", "System Settings", must=False)


def main() -> None:
    file, M.out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    M.out.mkdir(parents=True, exist_ok=True)
    since = time.strftime("%Y-%m-%d %H:%M:%S")
    facts()
    place, clean = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp()) / "clean.app"
    M.run("hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", place, file)
    M.run("ditto", place / "Khubin.app", clean)
    M.run("hdiutil", "detach", "-force", place, must=False)
    say("  the finished app: " + M.run("dwarfdump", "--uuid", clean / "Contents/MacOS/Khubin", must=False))
    signer, net = Signer(), Net()
    wanted = sys.argv[3:]
    see("start")
    known.update(windows())
    for part in (own_words, refused_then_allowed, updated, by_name_and_allowed, name_first, in_thai, final):
        if wanted and part.__name__ not in wanted:
            continue
        try:
            part() if part is own_words else part(clean, signer, net)
        except BaseException:
            traceback.print_exc()
            see(f"broken-{int(time.time())}")
    M.step("What macOS has written down")
    (M.out / "state.txt").write_text(sh("sudo plutil -p /Library/Preferences/com.apple.networkextension.plist; sudo ls -l /Library/Preferences | grep -i networkext")[-400_000:])
    (M.out / "log.txt").write_text(sh(f"sudo log show --start '{since}' --info --style compact --predicate 'process == \"nehelper\" OR process == \"UserNotificationCenter\"'", seconds=90)[-600_000:])
    say(sh("ls -l /Library/Preferences | grep -i networkext"))
    say((M.out / "tunnel.txt").read_text()[-600:])


if __name__ == "__main__":
    main()
    sys.stdout.flush()
    os._exit(0)
