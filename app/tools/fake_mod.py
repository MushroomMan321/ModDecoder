"""Pretends to be the ModDecoder mod: connects to the app, sends hello and a push-to-talk press, prints what it gets.

  python tools/fake_mod.py                      ws://127.0.0.1:8771, hold the key 1.5 s, listen 8 s
  python tools/fake_mod.py --url ws://127.0.0.1:8771 --hold 2 --listen 10
"""

import argparse
import asyncio
import json
import time

from websockets.asyncio.client import connect


async def main(url, hold, listen):
    t0 = time.time()

    def show(direction, msg):
        print(f"{time.time() - t0:5.2f}s {direction} {msg}", flush=True)

    async with connect(url) as ws:
        show("--", f"connected to {url}")

        async def receive():
            async for raw in ws:
                show("<-", raw)

        reader = asyncio.create_task(receive())
        for msg in ({"type": "hello", "mc": "26.1.2", "mods": ["Minecraft", "NeoForge", "ModDecoder (fake)"]},
                    {"type": "ptt", "down": True}):
            await ws.send(json.dumps(msg))
            show("->", json.dumps(msg))
        await asyncio.sleep(hold)
        up = {"type": "ptt", "down": False}
        await ws.send(json.dumps(up))
        show("->", json.dumps(up))
        await asyncio.sleep(listen)
        reader.cancel()
    show("--", "closed")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default="ws://127.0.0.1:8771")
    ap.add_argument("--hold", type=float, default=1.5, help="seconds between ptt down and up")
    ap.add_argument("--listen", type=float, default=8, help="seconds to keep printing after ptt up")
    a = ap.parse_args()
    asyncio.run(main(a.url, a.hold, a.listen))
