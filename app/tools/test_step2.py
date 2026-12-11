"""Offline test of the app's mod link (no game, no mic, no Claude): the real assist.py code in-process against
tools/fake_mod.py's FakeMod on spare ports. Checks the state snapshot reaching Claude's context, request/reply,
checklist ticking from inventory pushes (items and tags), recipes.py through the tools endpoint, and the fallbacks
when the mod goes away.

  python tools/test_step2.py
"""

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp(prefix="moddecoder-test-"))
# MODDECODER_TEST_PORT_OFFSET moves every test port, so test runs in two worktrees at once don't collide
_OFF = int(os.environ.get("MODDECODER_TEST_PORT_OFFSET", "0"))
WS_PORT, TOOLS_PORT = 18771 + _OFF, 18772 + _OFF
(TMP / "settings.json").write_text(json.dumps({
    "hotkeys": [], "overlay": "", "world_ssh": "", "mod_ws": f"127.0.0.1:{WS_PORT}", "tools_port": TOOLS_PORT,
    "checklist_speak": False, "checklist_poll": 30}), encoding="utf-8")
sys.argv = ["assist.py", "--settings", str(TMP / "settings.json"), "--work", str(TMP / "work"), "--ws-test"]
sys.path.insert(0, str(APP))
sys.path.insert(0, str(APP / "tools"))
import assist  # noqa: E402  (the real app module; --ws-test: no overlay POST)
from fake_mod import FakeMod  # noqa: E402

results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"\n      {detail}" if detail else ""), flush=True)


def recipes_py(*args, tools=f"http://127.0.0.1:{TOOLS_PORT}"):
    env = {**os.environ, "MODDECODER_TOOLS": tools}
    r = subprocess.run([sys.executable, str(APP / "recipes.py"), *args], capture_output=True, text=True, env=env,
                       timeout=60)
    return (r.stdout + r.stderr).strip()


def main():
    assist.MODS.start(f"127.0.0.1:{WS_PORT}", TOOLS_PORT)
    mod = FakeMod(f"ws://127.0.0.1:{WS_PORT}", log=lambda *a: None)
    phase = {"step": threading.Event(), "go": None}
    loop_ready = threading.Event()

    async def script(m):
        phase["loop"] = asyncio.get_running_loop()
        loop_ready.set()
        await asyncio.sleep(3600)

    t = threading.Thread(target=lambda: asyncio.run(mod.run(script)), daemon=True)
    t.start()
    loop_ready.wait(5)

    def on_mod(coro):
        return asyncio.run_coroutine_threadsafe(coro, phase["loop"]).result(5)

    # 1. connect + hello
    for _ in range(50):
        if assist.MODS.connected():
            break
        time.sleep(0.05)
    check("mod connects and says hello (recipes: JEI)", assist.MODS.connected() and assist.MODS.recipes == "JEI")

    # 2. state with the key press -> Claude's context
    on_mod(mod.send({**__import__("fake_mod").STATE, "reason": "ptt"}))
    time.sleep(0.2)
    shot = {}
    assist.add_world(shot)
    shot["world_done"].wait(3)
    w = shot.get("world") or ""
    check("ptt state reaches the Claude context (no RCON)",
          shot.get("world_source") == "mod" and "looking at block: Furnace (minecraft:furnace" in w and "lit=true" in w,
          w.replace("\n", "\n      "))
    content = assist.message_content("what is this", {"images": [], "world": w, "world_source": "mod"})
    check("message says the data is from the game", "World data from the game" in content[-1]["text"])

    # 3. stale state -> state_req round trip
    assist.MODS.state_at = 0
    t0 = time.time()
    st = assist.MODS.request({"type": "state_req"}, 2)
    check("state_req round trip", bool(st and st.get("block")), f"{(time.time() - t0) * 1000:.0f} ms")

    # 4. checklist from inventory pushes, incl. a tag
    assist.CHECK.apply([{"set": {"title": "Test", "items": [
        {"text": "Get 3 cobblestone", "need": {"minecraft:cobblestone": 3}},
        {"text": "Get an iron ingot", "need": {"#c:ingots/iron": 1}}]}}])
    on_mod(mod.push_inv({"minecraft:cobblestone": 2}))
    time.sleep(0.2)
    done = assist.checklist_step()
    have = [it.get("have") for it in assist.CHECK.items]
    check("partial inventory: nothing ticked, progress shown", done == [] and have[0] == {"minecraft:cobblestone": 2},
          f"have={have}")
    check("the tag was asked once (tag_count) and is now watched", "#c:ingots/iron" in mod.watched)
    poller = threading.Thread(target=assist.checklist_poller, daemon=True)
    poller.start()
    time.sleep(0.3)
    t_push = time.time()
    on_mod(mod.push_inv({"minecraft:cobblestone": 3, "minecraft:iron_ingot": 1}))
    while time.time() - t_push < 3 and not all(it["done"] for it in assist.CHECK.items):
        time.sleep(0.02)
    lag = time.time() - t_push
    check("both steps tick off from one inventory push (item + tag), not the 30 s poll",
          all(it["done"] for it in assist.CHECK.items) and lag < 1.5, f"{lag * 1000:.0f} ms after the push")

    # 4b. the server's headset rules (mod -> app), shown in /status and /state
    on_mod(mod.send({"type": "rules", "server_has_mod": True, "required": True, "slot": "head",
                     "has_headset": False}))
    time.sleep(0.2)
    import urllib.request
    status = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{TOOLS_PORT}/status", timeout=5).read())
    state = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{TOOLS_PORT}/state", timeout=5).read())
    check("headset rules reach the app and show in /status and /state",
          status.get("rules", {}).get("required") is True and state.get("rules", {}).get("slot") == "head",
          f"status rules={status.get('rules')}")

    # 4c. Curios: a headset worn in a Curios slot is in the inventory counts, listed by slot, in /state and context
    on_mod(mod.push_inv({"minecraft:cobblestone": 3, "moddecoder:decoder_headset": 1},
                        curios={"head": {"moddecoder:decoder_headset": 1}}))
    time.sleep(0.3)
    state = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{TOOLS_PORT}/state", timeout=5).read())
    ctx = assist.format_state(assist.MODS.state or {}, assist.MODS.inv, assist.MODS.curios)
    check("Curios: worn items show in /state (inventory + curios) and in Claude's context",
          state.get("inventory", {}).get("moddecoder:decoder_headset") == 1
          and state.get("curios") == {"head": {"moddecoder:decoder_headset": 1}}
          and "worn in Curios slots (counted in the inventory too): head: moddecoder:decoder_headset=1" in ctx,
          f"curios={state.get('curios')}")

    # 5. recipes.py through the tools endpoint (what the Claude session runs)
    out = recipes_py("show", "minecraft:piston")
    check("recipes.py show -> JEI recipes from the mod", "Crafting in minecraft:crafting_table makes 1" in out
          and "4 #minecraft:stone_crafting_materials" in out, out.replace("\n", "\n      "))
    out = recipes_py("need", "minecraft:piston", "2")
    check("recipes.py need -> totals", "2 minecraft:iron_ingot" in out and "6 #minecraft:planks" in out,
          out.replace("\n", "\n      "))
    out = recipes_py("show", "examplemod:alloy")
    check("a partial recipe (no-viewer fallback, modded type) is labelled as partial",
          "Alloying in examplemod:alloy_smelter (partial:" in out, out.replace("\n", "\n      "))
    out = recipes_py("find", "piston")
    check("recipes.py find -> ids from the game", "minecraft:piston  (Piston)" in out, out.replace("\n", "\n      "))

    # 6. mod gone -> old paths
    on_mod(mod.ws.close())
    time.sleep(0.5)
    check("mod disconnect is noticed", not assist.MODS.connected())
    out = recipes_py("show", "minecraft:piston")
    check("recipes.py falls back to the local export without a mod", "recipe export" in out or "recipes" in out,
          out.replace("\n", "\n      "))
    out = recipes_py("show", "minecraft:piston", tools="http://127.0.0.1:1")
    check("recipes.py falls back when the app isn't running at all", "recipe export" in out or "recipes" in out)
    shot = {"minecraft": False}
    assist.add_world(shot)
    check("no mod: world lookup takes the old path (here: off, no world_ssh)",
          shot["world_done"].is_set() and shot.get("world") is None)

    print(f"\n{sum(results)}/{len(results)} passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
