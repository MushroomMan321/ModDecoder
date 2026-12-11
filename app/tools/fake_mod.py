"""Pretends to be the ModDecoder mod: connects to the app, sends hello, a state snapshot and a push-to-talk press,
pushes its inventory, answers the app's requests (state_req, recipes_req, tag_count) with canned data in the mod's
real formats, and prints everything it gets.

  python tools/fake_mod.py                      ws://127.0.0.1:8771, hold the key 1.5 s, listen 8 s
  python tools/fake_mod.py --url ws://127.0.0.1:8771 --hold 2 --listen 10 [--no-ptt]

Also importable (tools/test_step2.py uses FakeMod directly).
"""

import argparse
import asyncio
import json
import time

from websockets.asyncio.client import connect

STATE = {
    "type": "state", "in_world": True, "dimension": "minecraft:overworld", "biome": "minecraft:plains",
    "pos": [10, -60, 4], "facing": "north", "pitch": 12, "game_mode": "creative",
    "main_hand": {"id": "minecraft:iron_pickaxe", "count": 1, "name": "Iron Pickaxe"},
    "off_hand": {"id": "minecraft:air"},
    "block": {"id": "minecraft:furnace", "name": "Furnace", "mod": "Minecraft", "pos": [10, -60, 2], "side": "south",
              "state": {"facing": "south", "lit": "true"}, "block_entity": "minecraft:furnace"},
}

# What JEI's crafting category gives for a piston in 26.1.2 (the shape JeiRecipeSource sends)
RECIPES = {
    "minecraft:piston": [{
        "type": "minecraft:crafting", "category": "Crafting", "machines": ["minecraft:crafting_table"],
        "inputs": [{"ref": "#minecraft:planks", "count": 3}, {"ref": "#minecraft:stone_crafting_materials", "count": 4},
                   {"ref": "minecraft:iron_ingot", "count": 1}, {"ref": "minecraft:redstone", "count": 1}],
        "makes": 1}],
    "minecraft:iron_ingot": [{
        "type": "minecraft:smelting", "category": "Smelting", "machines": ["minecraft:furnace"],
        "inputs": [{"ref": "minecraft:raw_iron", "count": 1}], "makes": 1}],
    # the shape the no-viewer fallback gives a modded recipe type it can only read generically
    "examplemod:alloy": [{
        "type": "examplemod:alloying", "category": "Alloying", "machines": ["examplemod:alloy_smelter"],
        "inputs": [{"ref": "#c:ingots/iron", "count": 1}, {"ref": "minecraft:coal", "count": 1}], "makes": 1,
        "partial": True}],
}
NAMES = {"minecraft:piston": "Piston", "minecraft:sticky_piston": "Sticky Piston",
         "minecraft:piston_head": "Piston Head", "minecraft:iron_ingot": "Iron Ingot"}
ITEM_TAGS = {"minecraft:iron_ingot": ["#c:ingots/iron", "#c:ingots"], "minecraft:oak_planks": ["#minecraft:planks"]}


class FakeMod:
    def __init__(self, url, log=print):
        self.url, self.log = url, log
        self.inv = {}
        self.ws = None
        self.received = []
        self.watched = set()

    def answer(self, msg):
        kind, rid = msg.get("type"), msg.get("id")
        if kind == "state_req":
            return {**STATE, "id": rid}
        if kind == "recipes_req":
            if "find" in msg:
                words = msg["find"].lower().split()
                items = [{"id": i, "name": n} for i, n in NAMES.items()
                         if all(w in (i + " " + n).lower() for w in words)]
                return {"type": "recipes", "id": rid, "find": msg["find"], "items": items}
            item = msg.get("item", "")
            return {"type": "recipes", "id": rid, "item": item, "source": "JEI", "recipes": RECIPES.get(item, [])}
        if kind == "tag_count":
            tag = msg.get("tag", "")
            self.watched.add(tag)
            return {"type": "tag_count", "id": rid, "tag": tag, "count": self.tag_count(tag)}
        return None

    def tag_count(self, tag):
        return sum(n for i, n in self.inv.items() if tag in ITEM_TAGS.get(i, []))

    async def send(self, msg):
        await self.ws.send(json.dumps(msg))
        self.log("->", json.dumps(msg)[:160])

    async def push_inv(self, items, curios=None):
        """curios: {slot: {id: n}}, also counted in items, as the mod does with Curios installed."""
        self.inv = dict(items)
        msg = {"type": "inv", "items": self.inv, "tags": {t: self.tag_count(t) for t in self.watched}}
        if curios:
            msg["curios"] = curios
        await self.send(msg)

    async def run(self, script):
        """Connects, says hello, then runs `await script(self)` while answering requests in the background."""
        async with connect(self.url) as ws:
            self.ws = ws
            self.log("--", f"connected to {self.url}")
            await self.send({"type": "hello", "mc": "26.1.2", "mods": ["Minecraft", "NeoForge", "JEI", "ModDecoder"],
                             "recipes": "JEI"})

            async def receive():
                async for raw in ws:
                    msg = json.loads(raw)
                    self.received.append(msg)
                    self.log("<-", raw[:160])
                    reply = self.answer(msg)
                    if reply:
                        await self.send(reply)

            reader = asyncio.create_task(receive())
            try:
                await script(self)
            finally:
                reader.cancel()
        self.log("--", "closed")


async def main(url, hold, listen, ptt):
    t0 = time.time()

    def show(direction, msg):
        print(f"{time.time() - t0:5.2f}s {direction} {msg}", flush=True)

    async def script(m):
        await m.push_inv({"minecraft:cobblestone": 2})
        if ptt:
            await m.send({**STATE, "reason": "ptt"})
            await m.send({"type": "ptt", "down": True})
            await asyncio.sleep(hold)
            await m.send({"type": "ptt", "down": False})
        await asyncio.sleep(listen)

    await FakeMod(url, show).run(script)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default="ws://127.0.0.1:8771")
    ap.add_argument("--hold", type=float, default=1.5, help="seconds between ptt down and up")
    ap.add_argument("--listen", type=float, default=8, help="seconds to keep printing after ptt up")
    ap.add_argument("--no-ptt", action="store_true", help="don't press the key: only answer requests")
    a = ap.parse_args()
    asyncio.run(main(a.url, a.hold, a.listen, not a.no_ptt))
