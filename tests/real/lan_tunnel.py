"""As root: a tunnel with addresses as Tailscale's, 100.64.0.0/10. Writes down what comes into it."""
import socket
import struct
import subprocess
import sys

s = socket.socket(socket.PF_SYSTEM, socket.SOCK_DGRAM, socket.SYSPROTO_CONTROL)
s.connect("com.apple.net.utun_control")
name = s.getsockopt(socket.SYSPROTO_CONTROL, 2, 32).rstrip(b"\0").decode()
subprocess.run(["/sbin/ifconfig", name, "inet", "100.64.0.1", "100.64.0.1", "netmask", "255.255.255.255", "up"], check=True)
subprocess.run(["/sbin/route", "-n", "add", "-net", "100.64.0.0/10", "-interface", name], check=True)
print("the tunnel is", name, flush=True)
while True:
    whole = s.recv(65535)
    packet = whole[4:]
    if packet[:1] != b"E" and packet[0] >> 4 != 4:
        continue
    head = (packet[0] & 15) * 4
    to = ".".join(map(str, packet[16:20]))
    port = struct.unpack("!H", packet[head + 2:head + 4])[0]
    if to == "100.64.0.1":                      # our own address there: back it goes, as Tailscale does it
        s.send(whole)
        continue
    print(f"came into the tunnel: protocol {packet[9]} to {to}:{port}", flush=True)
    sys.stdout.flush()
