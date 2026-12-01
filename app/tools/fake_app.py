"""Pretends to be the app, for testing the mod in a dev client: serves ws://127.0.0.1:8771 and cycles the answer box
listening -> thinking -> answer -> hide every few seconds. Prints everything the mod sends (hello, ptt).

  python tools/fake_app.py                 port 8771, 3 s per state
  python tools/fake_app.py --port 8771 --every 2 --cycles 1
"""

import argparse
import asyncio
import json
import time

from websockets.asyncio.server import broadcast, serve

Q = "why is my crafting CPU not starting"
A = ("Your ME controller has no power: the energy acceptor next to it isn't connected. Run a cable from your "
     "generator to the acceptor and the crafting CPU will start once the network boots.")
STATES = [("listening", "", ""), ("listening", Q[:18], ""), ("thinking", Q, ""), ("answer", Q, A), ("hide", "", "")]


async def main(port, every, cycles):
    t0 = time.time()
    clients = set()

    def show(direction, msg):
        print(f"{time.time() - t0:5.2f}s {direction} {msg}", flush=True)

    async def client(ws):
        clients.add(ws)
        show("--", "mod connected")
        try:
            async for raw in ws:
                try:
                    msg = json.loads(raw)
                except ValueError:
                    msg = raw
                if isinstance(msg, dict) and msg.get("type") == "hello":
                    mods = msg.get("mods") or []
                    show("<-", f"hello mc={msg.get('mc')} mods={len(mods)}: {', '.join(mods[:8])}"
                               + (" ..." if len(mods) > 8 else ""))
                else:
                    show("<-", raw)
        finally:
            clients.discard(ws)
            show("--", "mod disconnected")

    async with serve(client, "127.0.0.1", port):
        show("--", f"listening on ws://127.0.0.1:{port}")
        n = 0
        while cycles <= 0 or n < cycles:
            for state, q, a in STATES:
                await asyncio.sleep(every)
                msg = json.dumps({"type": "assist", "state": state, "q": q, "a": a})
                broadcast(set(clients), msg)
                show("->", f"{msg}  (to {len(clients)} client(s))")
            n += 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8771)
    ap.add_argument("--every", type=float, default=3, help="seconds per state")
    ap.add_argument("--cycles", type=int, default=0, help="stop after this many cycles; 0 = run until Ctrl+C")
    a = ap.parse_args()
    try:
        asyncio.run(main(a.port, a.every, a.cycles))
    except KeyboardInterrupt:
        pass
