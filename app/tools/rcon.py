"""Minimal Minecraft RCON client, for setting up end-to-end test worlds (give items, place blocks, teleport).

  python tools/rcon.py --port 25575 --password-file <server.properties> "give Dev minecraft:cobblestone 3" ...

The password is read from the server's own server.properties (rcon.password), so it never appears on a command line.
"""

import argparse
import socket
import struct
import sys


def _packet(rid, kind, body):
    data = struct.pack("<ii", rid, kind) + body.encode("utf-8") + b"\x00\x00"
    return struct.pack("<i", len(data)) + data


def _read(sock):
    head = b""
    while len(head) < 4:
        chunk = sock.recv(4 - len(head))
        if not chunk:
            raise ConnectionError("RCON closed")
        head += chunk
    (n,) = struct.unpack("<i", head)
    data = b""
    while len(data) < n:
        chunk = sock.recv(n - len(data))
        if not chunk:
            raise ConnectionError("RCON closed")
        data += chunk
    rid, kind = struct.unpack("<ii", data[:8])
    return rid, kind, data[8:-2].decode("utf-8", "replace")


class Rcon:
    def __init__(self, host, port, password):
        self.sock = socket.create_connection((host, port), timeout=10)
        self.sock.sendall(_packet(1, 3, password))
        rid, _, _ = _read(self.sock)
        if rid == -1:
            raise PermissionError("RCON login refused")

    def run(self, command):
        self.sock.sendall(_packet(2, 2, command))
        return _read(self.sock)[2]

    def close(self):
        self.sock.close()


def password_from(props):
    for line in open(props, encoding="utf-8"):
        if line.startswith("rcon.password="):
            return line.split("=", 1)[1].strip()
    raise SystemExit(f"no rcon.password in {props}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=25575)
    ap.add_argument("--password-file", required=True, help="the server's server.properties")
    ap.add_argument("commands", nargs="+")
    a = ap.parse_args()
    r = Rcon(a.host, a.port, password_from(a.password_file))
    for c in a.commands:
        print(f"> {c}\n{r.run(c)}", flush=True)
    r.close()
    sys.exit(0)
