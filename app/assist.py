"""ModDecoder app: the voice co-pilot. Hold a key, ask out loud, get a spoken answer about what is on your screen.

Hold the push-to-talk key (default: Home), ask your question, let go. The key is either the global Windows hotkey
polled here ("hotkeys" in settings.json) or the ModDecoder mod's own keybind (Controls > ModDecoder), which the mod
sends over its WebSocket connection (ws://127.0.0.1:8771, "mod_ws" in settings.json). Both take the same path.
It then:
  1. grabs a screenshot of the Minecraft window (never takes focus, reads the screen only) plus a sharp
     close-up around the mouse / crosshair, and gets what you're looking at: from the ModDecoder mod when it is
     connected (block, block state, held items, open screen, inventory: what the client knows), otherwise from
     the server (/mdlook from kubejs/md_look.js over RCON: the block, its data, and the AE2 network's controller,
     power, channels, CPUs and offline devices; skipped when you're not on that server).
  2. turns your question into text on this PC (faster-whisper, CPU)
  3. asks Claude with the screenshot, the pack name, the notes in context/*.md and the last few questions
  4. reads the answer in your headset (Edge voice) and shows it in the answer box: drawn in game by the ModDecoder
     mod when it is connected, and/or POSTed to an external overlay ("overlay" in settings.json) when one is running

Pressing the key again stops the current question (its voice, and its answer if it's still coming) and a new
question replaces it; a quick tap (under half a second) only cancels. While Claude works, the box shows what it's
doing ("Checking recipes... 12 s"); after "time_limit" seconds it gives up, says so and restarts the session.
Spoken commands that never need Claude: "got it" / "close that" (hide the answer), "pin that" (pin the last answer
as a note in the corner; Claude shortens it to two lines), "that's wrong" (rate the last answer down).
Every question is kept in work/history.jsonl (last ~50 per world; the mod's history screen shows them) and
work/feedback.jsonl (question, answer, timings, outcome, ratings: material for an eval set).
Checklists (checklist.py): "make a checklist for building a turbine" puts the steps on screen; "check off the
casings" / "tick off step three" / "hide the checklist" work without Claude; steps that need items tick
themselves off once your inventory has them (/mdinv polled every few seconds).
Nothing here goes to a stream on its own: the voice is only in your headset. The in-game answer box is part of
the game picture, so a capture of the game window shows it.

Claude backend (settings "backend"):
  "auto" -> the API if a key is set (ANTHROPIC_API_KEY or api_key.txt next to this file, ~3 s), else the
            claude CLI with your Claude Code sign-in (~7 s)
  "api" / "cli" to force one.
  "local" -> a local model on any OpenAI-compatible server (Ollama, LM Studio, llama.cpp, vLLM): "local_url",
            "local_model". Nothing goes to Claude then (also not the pinned-note summaries); no web search.

Run:  python assist.py           (normal)
      python assist.py --test "why is my crafting CPU not starting"   (no mic: one typed question)
      python assist.py --ws-test      (no mic, no Claude, no overlay POST: only the mod WebSocket; holding the
                                       mod's push-to-talk key shows listening -> thinking -> a canned answer)
Test options (combine with the normal run):
      --settings <file>   read settings from this file instead of settings.json (never written)
      --work <dir>        logs, screenshots and the checklist go here instead of work/
      --wav-in <file>     while push-to-talk is held, "hear" this WAV (played in at real time) instead of the mic;
                          a,b,c = one file per key press, in turn
      --tts-out <file>    write each spoken answer to this WAV instead of playing it ("{n}" in the name: numbered)
      --shot-in <image>   use this image as the game screenshot (tests: never captures the screen)
Settings: settings.json next to this file (made on first run).
"""

import asyncio
import base64
import ctypes
import io
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _arg(name):
    """Value after a --flag on the command line, or None."""
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv[:-1] else None


WORK = Path(_arg("--work")).resolve() if _arg("--work") else HERE / "work"  # screenshots, logs, checklist
WORK.mkdir(parents=True, exist_ok=True)

SETTINGS = Path(_arg("--settings")) if _arg("--settings") else HERE / "settings.json"
WAV_IN = _arg("--wav-in")
SHOT_IN = _arg("--shot-in")
TTS_OUT = _arg("--tts-out")

DEFAULTS = {
    "hotkeys": ["HOME"],  # any one of these, held = talk. "CTRL+ALT+F" style combos work too. [] = only the mod's key
    "pack": "",      # e.g. "My Pack 1.0 (Minecraft 26.1.2, NeoForge)"; "" = "a modded Minecraft pack"
    "backend": "auto",
    "model": "claude-opus-5-5",
    "effort": "low",
    "whisper_model": "small.en",
    "live_transcript": True,  # show your words in the answer box while you're still holding the key
    "live_every": 0.7,        # seconds between live transcript updates
    "live_whisper_model": "base.en",  # smaller model for the live words (~1 s a pass vs ~3.5 s for small.en)
    "voice": "en-US-JennyNeural",  # Multilingual voices take ~2 s longer to start every new sentence
    "mic": "",       # part of the input device name; "" = Windows default mic
    "speaker": "",   # part of the output device name; "" = Windows default output (your headset)
    "overlay": "http://127.0.0.1:8770/assist",  # optional external answer box (POST); "" = off
    "mod_ws": "127.0.0.1:8771",  # WebSocket server the ModDecoder mod connects to; "" = off
    "tools_port": 8772,          # local HTTP endpoint recipes.py uses to ask the mod (JEI recipes); 0 = off
    "history": 6,    # earlier questions + answers it remembers
    "context_files": ["context/*.md"],
    # World data from the server you're playing on: /mdlook (kubejs/md_look.js, installed on that server) over one
    # SSH connection kept open. "" ssh = off. Only asked while a Minecraft window is open.
    "world_ssh": "",    # ssh host (an alias from ~/.ssh/config works)
    "world_rcon": "",   # command on that host that runs one RCON command given as its last argument
    "player": "",       # your Minecraft name, for /mdlook and /mdinv
    "recipes_export_dir": "",  # recipes.py update: the server's kubejs/export folder (copied over world_ssh)
    "checklist_poll": 4,      # seconds between inventory checks while a checklist step needs items
    "ae2_drives": [],         # [[x, y, z], ...] ME Drives whose items also count for the checklist (ae2count.py)
    "ae2_dim": "minecraft:overworld",
    "ae2_poll": 15,           # seconds between AE2 drive reads
    "checklist_speak": True,  # say "Checked off ..." when the inventory ticks a step
    "time_limit": 45,         # seconds: an answer that takes longer is abandoned ("That took too long, ask again")
    "tap_seconds": 0.45,      # a press shorter than this only cancels (stops the voice / the answer)
    "history_keep": 50,       # questions kept per world in work/history.jsonl
    "note_summary_timeout": 15,  # seconds to wait for Claude's two-line version of a pinned note
    "fake_delay": 3,          # backend "fake" (tests): seconds before its canned answer
    "fake_tool": "",          # backend "fake": pretend to use this tool first ("Bash", "WebSearch")
    # backend "local": a model on an OpenAI-compatible server (Ollama, LM Studio, llama.cpp llama-server, vLLM)
    "local_url": "http://127.0.0.1:11434/v1",  # Ollama; LM Studio: http://127.0.0.1:1234/v1
    "local_model": "",        # as the server names it, e.g. "bonsai-2:9b"
    "local_api_key": "",      # only if your server wants one (sent as a Bearer token)
    "local_vision": "auto",   # send the screenshot: true / false / "auto" (try, stop if the model refuses)
    "local_tools": True,      # recipe lookups as function tools (needs a model with tool support)
    "local_max_tokens": 800,
    "local_timeout": 60,      # seconds the server may go quiet before the answer is given up
}

VK = {"XBUTTON1": 0x05, "XBUTTON2": 0x06, "MBUTTON": 0x04, "SCROLL": 0x91, "PAUSE": 0x13, "INSERT": 0x2D,
      "HOME": 0x24, "END": 0x23, "PGUP": 0x21, "PGDN": 0x22, "CTRL": 0x11, "ALT": 0x12, "SHIFT": 0x10,
      "RALT": 0xA5, "RCTRL": 0xA3, "CAPSLOCK": 0x14, "NUMPAD0": 0x60}
VK.update({f"F{i}": 0x6F + i for i in range(1, 25)})
VK.update({c: ord(c) for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"})

# Mod words Whisper would otherwise mishear.
VOCAB = ("Minecraft modpack. AE2, Applied Energistics, ME controller, ME drive, pattern provider, molecular assembler, "
         "crafting CPU, co-processor, channels, smart cable, dense cable, P2P tunnel, interface, storage bus, "
         "export bus, import bus, cell, quantum ring, Mekanism, Powah, Oritech, Create, Colossal Reactors, "
         "turbine, RF, FE per tick, JEI, EMI, FTB Quests. Checklist, check off, tick off.")


def log(*a):
    line = time.strftime("%H:%M:%S ") + " ".join(str(x) for x in a)
    print(line, flush=True)
    with open(WORK / "assist.log", "a", encoding="utf-8") as f:
        f.write(line + "\n")


def load_settings():
    s = dict(DEFAULTS)
    if SETTINGS.exists():
        s.update(json.loads(SETTINGS.read_text(encoding="utf-8-sig")))
    elif not _arg("--settings"):
        SETTINGS.write_text(json.dumps(DEFAULTS, indent=2), encoding="utf-8")
    return s


S = load_settings()


# ---------- overlay ----------

_overlay_q = queue.Queue()


def _overlay_worker():
    while True:
        url, body = _overlay_q.get()
        try:
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"},
                                         method="POST")
            urllib.request.urlopen(req, timeout=1).read()
        except Exception:
            pass  # overlay not running: the voice still works


threading.Thread(target=_overlay_worker, daemon=True).start()


def overlay(state, q="", a="", status=None, qid=None):
    """Shows the answer box: POSTs to the external overlay (if any) and sends the same state to connected mods.
    status: a progress line ("Checking recipes... 12 s"); qid: the question's id (pin / rate in the mod)."""
    if S["overlay"] and not WS_TEST:
        _overlay_q.put((S["overlay"], json.dumps({"state": state, "q": q, "a": a}).encode()))  # never blocks
    msg = {"type": "assist", "state": state, "q": q, "a": a}
    if status:
        msg["status"] = status
    if qid:
        msg["qid"] = qid
    MODS.send(msg)


def overlay_checklist(data):
    if S["overlay"] and not WS_TEST:
        _overlay_q.put((S["overlay"].rsplit("/", 1)[0] + "/checklist", json.dumps(data).encode()))
    MODS.send({"type": "checklist", "data": data})  # the mod ignores this for now


# ---------- the ModDecoder mod (WebSocket server, default ws://127.0.0.1:8771) ----------

WS_TEST = "--ws-test" in sys.argv


class ModLink:
    """WebSocket server the in-game mod connects to.

    To the mod: the answer box state ({"type": "assist", ...}) and checklist changes; requests with an "id" that the
    mod answers with the same id: {"type": "state_req"}, {"type": "recipes_req", "item"|"find": ...},
    {"type": "tag_count", "tag": "#..."}.
    From the mod: hello (Minecraft version, mod names, recipe source), its push-to-talk key ({"type": "ptt"}), a
    "state" snapshot just before every key press, "inv" pushes ({"items": {id: n}, "tags": {"#tag": n}}) when
    the inventory changes, and "rules" (does the server require the Decoder Headset, and does the player have it).
    Runs its own asyncio loop in a daemon thread; send() and request() are safe from any thread.
    """

    def __init__(self):
        self.loop = None
        self.clients = set()
        self.ptt = {}           # connection -> key held
        self.hello = None       # the last hello a mod sent (Minecraft version, mod names: later, speech hints)
        self.primary = None     # the connection that sent the last hello: requests go there
        self.recipes = None     # the mod's recipe source ("JEI", "REI", "RRV", "vanilla", "vanilla (server)") or None
        self.last = None        # last assist state, sent to a mod when it connects (if still current)
        self.last_at = 0.0
        self.checklist = None   # last checklist sent: the poller pushes it every few seconds, mods get changes only
        self.state, self.state_at = None, 0.0      # last "state" snapshot from the mod
        self.inv, self.inv_tags, self.inv_at = None, {}, 0.0  # last inventory push
        self.curios = {}        # {slot type: {id: n}}: what's in the player's Curios slots (also counted in inv)
        self.inv_event = threading.Event()         # set on every inventory push (the checklist wakes up)
        self.world = None       # {"key": "server:host:port" | "local:World name", "name": ...} from the mod
        self.prefs = {}         # the mod's settings that concern the app: {"screenshot": bool, "world_state": bool}
        self.rules = {}         # the server's headset rules as the mod sees them: {"server_has_mod", "required",
        #                         "slot": "any"|"head", "has_headset"}; the mod itself blocks questions without one
        self.pending = {}       # request id -> [Event, reply]
        self.next_id = 0
        self.lock = threading.Lock()

    def start(self, addr, tools_port=None):
        if not addr:
            return
        host, _, port = addr.rpartition(":")
        ready = threading.Event()
        threading.Thread(target=lambda: asyncio.run(self._serve(host or "127.0.0.1", int(port), ready)),
                         daemon=True).start()
        ready.wait(5)
        if tools_port:
            start_tools(int(tools_port))

    async def _serve(self, host, port, ready):
        from websockets.asyncio.server import serve
        self.loop = asyncio.get_running_loop()
        try:
            async with serve(self._client, host, port, max_size=1 << 22) as server:
                log(f"mod link: listening on ws://{host}:{port}")
                ready.set()
                await server.serve_forever()
        except OSError as e:
            log(f"mod link: can't listen on {host}:{port} ({e}); the in-game box and key are off")
            ready.set()

    async def _client(self, ws):
        self.clients.add(ws)
        log("mod link: client connected")
        try:
            last, age = self.last, time.time() - self.last_at
            # a box in progress, or an answer the mod would still be showing (it hides answers after ~30 s)
            if last and last.get("state") != "hide" and (last.get("state") != "answer" or age < 25):
                await ws.send(json.dumps(last))
            if self.checklist:
                await ws.send(json.dumps(self.checklist))
            async for raw in ws:
                try:
                    msg = json.loads(raw)
                except ValueError:
                    continue
                self._on_message(ws, msg)
        except Exception as e:
            log("mod link: connection error:", repr(e))
        finally:
            self.clients.discard(ws)
            with self.lock:
                self.ptt.pop(ws, None)  # a mod that goes away mid-press lets go of the key
                if self.primary is ws:
                    self.primary = None
                    self.inv, self.inv_tags, self.state, self.recipes = None, {}, None, None
                    self.curios = {}
                    self.world, self.prefs, self.rules = None, {}, {}
            log("mod link: client disconnected")

    def _on_message(self, ws, msg):
        kind = msg.get("type")
        if kind == "ptt":
            with self.lock:
                self.ptt[ws] = bool(msg.get("down"))
            log("mod link: key", "down" if msg.get("down") else "up")
        elif kind == "hello":
            with self.lock:
                self.hello, self.primary = msg, ws
                self.recipes = msg.get("recipes")
                self.world = msg.get("world")
                self.prefs = msg.get("prefs") or {}
            log(f"mod link: hello from Minecraft {msg.get('mc')} with {len(msg.get('mods') or [])} mods"
                f" (recipes: {self.recipes or 'none'})")
        elif kind == "world":
            self.world = msg if msg.get("key") else None
            log(f"mod link: world {self.world_key()}")
        elif kind == "prefs":
            self.prefs = {k: v for k, v in msg.items() if k != "type"}
            log(f"mod link: prefs {self.prefs}")
        elif kind == "rules":
            self.rules = {k: v for k, v in msg.items() if k != "type"}
            r = self.rules
            log("mod link: server rules: " + ("headset required" + (" (worn)" if r.get("slot") == "head" else "")
                                              + (", player has one" if r.get("has_headset") else ", player has none")
                                              if r.get("required") else "no headset needed"))
        elif kind in ("ask", "dismiss", "pin", "rate", "history_req", "history_delete"):
            def reply(m, ws=ws):
                self.send_to(ws, m)
            threading.Thread(target=_on_mod_event, args=(kind, msg, reply), daemon=True).start()
        elif kind == "caps":
            self.recipes = msg.get("recipes")
            log(f"mod link: recipe source {self.recipes or 'none'}")
        elif kind == "state":
            self.state, self.state_at = msg, time.time()
        elif kind == "inv":
            self.inv, self.inv_at = msg.get("items") or {}, time.time()
            self.curios = msg.get("curios") or {}
            self.inv_tags.update(msg.get("tags") or {})
            self.inv_event.set()
        if "id" in msg and kind in ("state", "recipes", "tag_count"):
            with self.lock:
                p = self.pending.get(msg["id"])
            if p:
                p[1] = msg
                p[0].set()

    def world_key(self):
        return (self.world or {}).get("key") or "unknown"

    def send_to(self, ws, msg):
        if self.loop is None:
            return
        data = json.dumps(msg)

        async def go():
            try:
                await ws.send(data)
            except Exception:
                pass
        asyncio.run_coroutine_threadsafe(go(), self.loop)

    def connected(self):
        with self.lock:
            return self.primary is not None and self.primary in self.clients

    def held(self):
        with self.lock:
            return any(self.ptt.values())

    def request(self, msg, timeout=5.0):
        """Sends msg (with a new "id") to the mod and waits for its reply; None if no mod or no answer in time."""
        with self.lock:
            ws = self.primary
            if ws is None or self.loop is None:
                return None
            self.next_id += 1
            rid = self.next_id
            entry = [threading.Event(), None]
            self.pending[rid] = entry
        data = json.dumps({**msg, "id": rid})

        async def go():
            try:
                await ws.send(data)
            except Exception:
                entry[0].set()
        asyncio.run_coroutine_threadsafe(go(), self.loop)
        entry[0].wait(timeout)
        with self.lock:
            self.pending.pop(rid, None)
        return entry[1]

    def fresh_state(self, max_age):
        return self.state if self.state and time.time() - self.state_at <= max_age else None

    def send(self, msg):
        if msg.get("type") == "assist":
            self.last, self.last_at = msg, time.time()
        elif msg.get("type") == "checklist":
            if msg == self.checklist:
                return
            self.checklist = msg
        if self.loop is None or not self.clients:
            return
        data = json.dumps(msg)

        def go():
            from websockets.asyncio.server import broadcast
            broadcast(set(self.clients), data)
        self.loop.call_soon_threadsafe(go)


MODS = ModLink()


def start_tools(port):
    """Local HTTP endpoint for tools run by Claude (recipes.py): GET /status, /recipes?item=<id>, /find?q=<words>,
    /state. Answers come from the connected mod; 503 when there is none. Only on 127.0.0.1."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from urllib.parse import parse_qs, urlparse

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            if u.path == "/status":
                return self._json(200, {"mod": MODS.connected(), "recipes": MODS.recipes,
                                        "mc": (MODS.hello or {}).get("mc"), "rules": MODS.rules})
            if not MODS.connected():
                return self._json(503, {"error": "no mod connected"})
            t = time.time()
            if u.path == "/recipes" and q.get("item"):
                reply = MODS.request({"type": "recipes_req", "item": q["item"]}, 10)
            elif u.path == "/find" and q.get("q"):
                reply = MODS.request({"type": "recipes_req", "find": q["q"]}, 10)
            elif u.path == "/state":
                reply = MODS.request({"type": "state_req"}, 3)
                if reply is not None:
                    reply = {**reply, "rules": MODS.rules, "inventory": MODS.inv or {}, "curios": MODS.curios}
            else:
                return self._json(404, {"error": "unknown path"})
            what = q.get("item") or q.get("q") or ""
            got = ("no answer" if not reply else reply.get("error") or
                   f"{len(reply.get('recipes') or reply.get('items') or [])} results"
                   + (f" from {reply['source']}" if reply.get("source") else ""))
            log(f"tools: {u.path} {what} -> {got} ({(time.time() - t) * 1000:.0f} ms)")
            return self._json(200, reply) if reply else self._json(504, {"error": "the mod didn't answer"})

        def _json(self, code, obj):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    try:
        srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError as e:
        log(f"tools endpoint: can't listen on 127.0.0.1:{port} ({e}); recipes.py uses the local export")
        return
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    os.environ["MODDECODER_TOOLS"] = f"http://127.0.0.1:{port}"  # for recipes.py, run by the Claude session
    log(f"tools endpoint: http://127.0.0.1:{port} (recipes.py asks the mod through it)")


def format_state(st, inv=None, curios=None):
    """The mod's state snapshot as short lines for Claude's message."""
    if not st or not st.get("in_world"):
        return None

    def item(x):
        if not x or x.get("id") in (None, "minecraft:air"):
            return "nothing"
        return f"{x.get('count', 1)} {x.get('name')} ({x.get('id')})"

    p = st.get("pos") or ["?", "?", "?"]
    lines = [f"player: at {p[0]} {p[1]} {p[2]} in {st.get('dimension')} (biome {st.get('biome')}), "
             f"{st.get('game_mode', '?')} mode, facing {st.get('facing')} (pitch {st.get('pitch')})",
             f"holding: main hand {item(st.get('main_hand'))}; off hand {item(st.get('off_hand'))}"]
    b = st.get("block")
    if b:
        bp = b.get("pos") or ["?", "?", "?"]
        props = ", ".join(f"{k}={v}" for k, v in (b.get("state") or {}).items())
        line = (f"looking at block: {b.get('name')} ({b.get('id')}, from {b.get('mod')}) at {bp[0]} {bp[1]} {bp[2]}"
                + (f"; {props}" if props else ""))
        if b.get("custom_name"):
            line += f"; named \"{b['custom_name']}\""
        if b.get("contents"):
            line += "; contents: " + ", ".join(f"{n} {k}" for k, n in b["contents"].items())
        lines.append(line)
        if b.get("neighbors"):
            lines.append("beside that block: " + ", ".join(f"{d}={i}" for d, i in b["neighbors"].items()))
    e = st.get("entity")
    if e:
        hp = f", health {e['health']}/{e.get('max_health')}" if "health" in e else ""
        lines.append(f"looking at entity: {e.get('name')} ({e.get('type')}{hp})")
    if not b and not e:
        lines.append("looking at: nothing in reach")
    s = st.get("screen")
    if s:
        line = f"open screen: \"{s.get('title')}\" ({s.get('class', '').rsplit('.', 1)[-1]})"
        if s.get("slots"):
            line += "; its slots: " + ", ".join(f"{n} {k}" for k, n in s["slots"].items())
        if "lit" in s:
            line += f"; lit={s['lit']}, cook progress {s.get('cook_progress')}, fuel left {s.get('fuel_left')}"
        lines.append(line)
    else:
        lines.append("open screen: none")
    if st.get("nearby"):
        lines.append("blocks within 4 of the player: " + ", ".join(f"{n} {k}" for k, n in st["nearby"].items()))
    if inv:
        top = sorted(inv.items(), key=lambda kv: -kv[1])[:40]
        lines.append("inventory: " + " ".join(f"{k}={n}" for k, n in top))
    if curios:
        lines.append("worn in Curios slots (counted in the inventory too): " + ", ".join(
            f"{slot}: " + " ".join(f"{k}={n}" for k, n in items.items()) for slot, items in curios.items()))
    return "\n".join(lines)


# ---------- hotkey (polling, no hook: nothing is swallowed and focus never changes) ----------

_user32 = ctypes.windll.user32


def _down(vk):
    return bool(_user32.GetAsyncKeyState(vk) & 0x8000)


def _combos():
    out = []
    for hk in S["hotkeys"]:
        out.append([VK[p.strip().upper()] for p in hk.split("+")])
    return out


def hotkey_held(combos):
    """The push-to-talk key: a global hotkey, or the mod's keybind (same path either way)."""
    return MODS.held() or any(all(_down(v) for v in c) for c in combos)


# ---------- screenshot ----------

def _minecraft_window():
    """The Minecraft window's handle, or None."""
    import win32gui
    found = []

    def cb(h, _):
        if win32gui.IsWindowVisible(h) and not win32gui.IsIconic(h):
            t = win32gui.GetWindowText(h)
            # "Minecraft* 26.1.2", or a pack's own title: "FTB Evolution 2 - Minecraft 26.1.2"
            if t.startswith("Minecraft") or "Minecraft*" in t or re.search(r" - Minecraft \d", t):
                found.append(h)
    win32gui.EnumWindows(cb, None)
    if not found:
        return None
    l, t, r, b = win32gui.GetWindowRect(found[0])
    return found[0] if r - l > 200 and b - t > 200 else None


def _minecraft_rect():
    import win32gui
    h = _minecraft_window()
    return win32gui.GetWindowRect(h) if h else None


def _grab_window(hwnd):
    """The window's own client area (PrintWindow), even with other windows on top of it: nothing but the game
    goes to Claude. None if it can't (then the caller falls back to the screen)."""
    import win32gui
    import win32ui
    from PIL import Image
    l, t, r, b = win32gui.GetClientRect(hwnd)
    w, h = r - l, b - t
    if w < 200 or h < 200:
        return None
    hdc = win32gui.GetWindowDC(hwnd)
    mfc = win32ui.CreateDCFromHandle(hdc)
    mem = mfc.CreateCompatibleDC()
    bmp = win32ui.CreateBitmap()
    try:
        bmp.CreateCompatibleBitmap(mfc, w, h)
        mem.SelectObject(bmp)
        if not ctypes.windll.user32.PrintWindow(hwnd, mem.GetSafeHdc(), 3):  # PW_CLIENTONLY | PW_RENDERFULLCONTENT
            return None
        img = Image.frombuffer("RGB", (w, h), bmp.GetBitmapBits(True), "raw", "BGRX", 0, 1)
        # one flat colour (white or black): nothing was captured, e.g. the window is completely covered
        return None if all(lo == hi for lo, hi in img.getextrema()) else img
    finally:
        win32gui.DeleteObject(bmp.GetHandle())
        mem.DeleteDC()
        mfc.DeleteDC()
        win32gui.ReleaseDC(hwnd, hdc)


try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)  # real pixels for window rects, cursor and grabs
except Exception:
    pass

CROP_W, CROP_H = 900, 560  # close-up at full resolution around the mouse (GUIs) or the crosshair (in world)


def screenshot():
    """Returns {"images": [whole game shrunk, sharp close-up], "world": None (filled in by the world lookup)}."""
    if SHOT_IN:  # tests: a fixed picture instead of the screen
        return {"images": [Path(SHOT_IN), Path(SHOT_IN)], "world": None, "minecraft": True}
    import win32api
    import win32gui
    from PIL import ImageGrab
    hwnd = _minecraft_window()
    game = None
    if hwnd:
        try:
            game = _grab_window(hwnd)
        except Exception as e:
            log("window capture failed, using the screen:", repr(e))
        if game is not None:
            l, t = win32gui.ClientToScreen(hwnd, (0, 0))
            r, b = l + game.width, t + game.height
    if game is None and hwnd and win32gui.GetForegroundWindow() != hwnd:
        # the game window can't be captured and isn't in front: a crop of the screen would show other windows
        log("no screenshot: the game window couldn't be captured and isn't in front")
        return {"images": [], "world": None, "minecraft": True,
                "no_screenshot": "the game window was covered by other windows, so it couldn't be captured"}
    if game is None:
        desk = ImageGrab.grab(all_screens=True).convert("RGB")
        vx, vy = win32api.GetSystemMetrics(76), win32api.GetSystemMetrics(77)  # virtual desktop origin
        if hwnd:
            l, t, r, b = win32gui.GetWindowRect(hwnd)
        else:  # another game or no Minecraft window: the monitor the mouse is on
            mon = win32api.GetMonitorInfo(win32api.MonitorFromPoint(win32gui.GetCursorPos(), 2))["Monitor"]
            l, t, r, b = mon
        game = desk.crop((l - vx, t - vy, r - vx, b - vy))
    full = game.copy()
    full.thumbnail((1568, 1568))
    full_path = WORK / "shot.jpg"
    full.save(full_path, quality=85)

    st = MODS.fresh_state(3.0) if MODS.connected() else None
    if st and st.get("in_world") and not st.get("screen"):
        cx, cy = (r - l) // 2, (b - t) // 2  # the mod says no menu is open: the crosshair is in the middle
    else:
        cx, cy = win32gui.GetCursorPos()  # a menu: around the mouse (in world it sits on the crosshair anyway)
        cx, cy = min(max(cx - l, 0), r - l), min(max(cy - t, 0), b - t)
    w, h = min(CROP_W, r - l), min(CROP_H, b - t)
    x0 = min(max(cx - w // 2, 0), (r - l) - w)
    y0 = min(max(cy - h // 2, 0), (b - t) - h)
    crop_path = WORK / "shot_zoom.jpg"
    game.crop((x0, y0, x0 + w, y0 + h)).save(crop_path, quality=90)
    return {"images": [full_path, crop_path], "world": None, "minecraft": bool(hwnd)}


class WorldLink:
    """`/mdlook <player>` on the game server, over one SSH connection kept open (~0.05 s per lookup)."""

    def __init__(self):
        self.p = None
        self.lock = threading.Lock()

    def _start(self):
        loop = ("while IFS= read -r l; do l=${l%$'\\r'}; " + S["world_rcon"] + " \"$l\" 2>&1; echo __MDEND__; done")
        self.p = subprocess.Popen(["ssh", "-T", "-o", "ConnectTimeout=5", "-o", "ServerAliveInterval=30",
                                   S["world_ssh"], loop], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, text=True, encoding="utf-8")

    def look(self):
        return self.run(f"mdlook {S['player']}")

    def run(self, command):
        with self.lock:
            if self.p is None or self.p.poll() is not None:
                self._start()
            self.p.stdin.write(command + "\n")
            self.p.stdin.flush()
            out = []
            for line in self.p.stdout:
                if line.strip() == "__MDEND__":
                    break
                out.append(line.rstrip())
            else:
                self.p = None
            text = "\n".join(out).strip()
            if not text or "not online" in text or "Unknown or incomplete command" in text or "Traceback" in text:
                return None  # playing somewhere else, or the script isn't on this server
            return text


WORLD = WorldLink()


def add_world(shot):
    """Starts the world lookup next to the recording; handle() waits for it (at most 2 s).
    With the mod connected: its state snapshot (sent with the key press) and inventory. Otherwise /mdlook."""
    shot["world_done"] = threading.Event()
    if MODS.connected() and MODS.prefs.get("world_state") is False:
        shot["world_done"].set()  # turned off in the mod's settings: no world data at all
        return
    if MODS.connected():
        def from_mod():
            t = time.time()
            st = MODS.fresh_state(3.0) or MODS.request({"type": "state_req"}, 1.5)
            shot["world"] = format_state(st, MODS.inv, MODS.curios)
            shot["world_source"] = "mod"
            log(f"world data from the mod {'yes' if shot['world'] else 'none'} ({time.time() - t:.2f}s)")
            shot["world_done"].set()
        threading.Thread(target=from_mod, daemon=True).start()
        return
    if not S.get("world_ssh") or not shot.get("minecraft"):
        shot["world_done"].set()
        return

    def run():
        t = time.time()
        try:
            shot["world"] = WORLD.look()
            log(f"world data {'yes' if shot['world'] else 'none'} ({time.time() - t:.2f}s)")
        except Exception as e:
            log("world lookup failed:", repr(e))
        shot["world_done"].set()
    threading.Thread(target=run, daemon=True).start()


def message_content(question, shot):
    """The user message: both images, any world info, then the question."""
    blocks = []
    for p in shot.get("images") or []:
        blocks.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                   "data": base64.standard_b64encode(p.read_bytes()).decode()}})
    if shot.get("images"):
        text = ("Image 1: their whole game screen (shrunk). Image 2: a full-resolution close-up around their mouse "
                "cursor, or the crosshair when no menu is open; read small text and item names there.\n")
    else:
        text = (f"No screenshot this time ({shot.get('no_screenshot') or 'they turned screenshots off'}); "
                "go by the game data.\n")
    if shot.get("world"):
        src = ("the game (the ModDecoder mod: what their client knows)" if shot.get("world_source") == "mod"
               else "the server")
        text += (f"World data from {src} at the moment they asked (exact, trust it over the picture):\n"
                 + shot["world"] + "\n")
    text += CHECK.prompt_text()
    blocks.append({"type": "text", "text": text + "Question: " + question})
    return blocks


# ---------- mic + whisper ----------

def log_mics():
    """Logs the mic in use and the other mics, so "mic" in settings.json is easy to set."""
    try:
        import sounddevice as sd
        api = sd.query_hostapis(sd.default.hostapi)["name"]
        names = [d["name"] for d in sd.query_devices()
                 if d["max_input_channels"] > 0 and sd.query_hostapis(d["hostapi"])["name"] == api]
        i = _device("input", S["mic"])
        using = sd.query_devices(i if i is not None else sd.default.device[0])["name"]
        log(f"mic: {using} (others: {', '.join(n for n in names if n != using) or 'none'})")
    except Exception as e:
        log("mic: couldn't list the mics:", repr(e))


def _device(kind, part):
    if not part:
        return None
    import sounddevice as sd
    for i, d in enumerate(sd.query_devices()):
        if part.lower() in d["name"].lower() and d[f"max_{kind}_channels"] > 0:
            return i
    log(f"no {kind} device matching {part!r}, using the default")
    return None


class WavRecorder:
    """--wav-in: stands in for the mic. From start() it feeds the WAV in at real time (16 kHz mono), so the live
    transcript and the final transcription see exactly what a mic would have heard while the key was held."""

    def __init__(self, paths):
        import numpy as np
        import soundfile as sf
        self.clips, self.next = [], 0
        for path in paths.split(","):
            data, sr = sf.read(path, dtype="float32", always_2d=True)
            data = data.mean(axis=1)
            if sr != 16000:  # linear resample: plenty for speech recognition
                n = int(len(data) * 16000 / sr)
                data = np.interp(np.linspace(0, len(data) - 1, n), np.arange(len(data)), data).astype("float32")
            self.clips.append(data)
            log(f"wav-in: {path} ({len(data) / 16000:.2f}s) replaces the mic")
        self.audio = self.clips[0]
        self.frames = []
        self.done = threading.Event()

    def start(self):
        self.audio = self.clips[self.next % len(self.clips)]  # one clip per key press, in turn
        self.next += 1
        self.frames = []
        self.done = threading.Event()
        threading.Thread(target=self._feed, args=(self.done, self.frames), daemon=True).start()

    def _feed(self, done, frames):
        step = 1600  # 0.1 s blocks, like a sound card callback
        t0 = time.time()
        for i in range(0, len(self.audio), step):
            if done.is_set():
                return
            frames.append(self.audio[i:i + step].reshape(-1, 1))
            time.sleep(max(0.0, t0 + (i + step) / 16000 - time.time()))

    def snapshot(self):
        import numpy as np
        frames = list(self.frames)
        return np.concatenate(frames)[:, 0] if frames else np.zeros(0, dtype="float32")

    def stop(self):
        self.done.set()
        return self.snapshot()


class Recorder:
    def __init__(self):
        import sounddevice as sd
        self.sd = sd
        self.frames = []
        self.stream = None

    def start(self):
        self.frames = []
        self.stream = self.sd.InputStream(samplerate=16000, channels=1, dtype="float32",
                                          device=_device("input", S["mic"]),
                                          callback=lambda d, n, t, st: self.frames.append(d.copy()))
        self.stream.start()

    def snapshot(self):
        import numpy as np
        frames = list(self.frames)
        return np.concatenate(frames)[:, 0] if frames else np.zeros(0, dtype="float32")

    def stop(self):
        import numpy as np
        self.stream.stop()
        self.stream.close()
        return np.concatenate(self.frames)[:, 0] if self.frames else np.zeros(0, dtype="float32")


_whisper = {}  # model name -> WhisperModel
_whisper_locks = {}
_whisper_guard = threading.Lock()


def transcribe(audio, cancel=None, model=None):
    """Audio to text. With cancel (an Event), gives up between segments once it is set and returns None.
    model defaults to whisper_model (the accurate one, used for the question that gets asked)."""
    name = model or S["whisper_model"]
    with _whisper_guard:
        lock = _whisper_locks.setdefault(name, threading.Lock())
    with lock:
        if name not in _whisper:
            from faster_whisper import WhisperModel
            _whisper[name] = WhisperModel(name, device="cpu", compute_type="int8")
        segs, _ = _whisper[name].transcribe(audio, language="en", beam_size=1, initial_prompt=VOCAB, vad_filter=True)
        out = []
        for s in segs:
            if cancel is not None and cancel.is_set():
                return None
            out.append(s.text.strip())
    return " ".join(out).strip()


class LiveTranscript:
    """While the key is held, re-transcribes what's been said so far and shows it in the answer box.
    The final, full transcription after you let go is still the one that gets asked."""

    def __init__(self, rec, job=None):
        self.rec = rec
        self.job = job
        self.done = threading.Event()
        self.text = ""
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        heard = 0
        while not self.done.wait(S["live_every"]):
            audio = self.rec.snapshot()
            if len(audio) < 16000 * 0.6 or len(audio) == heard:
                continue
            heard = len(audio)
            try:
                text = transcribe(audio, cancel=self.done, model=S["live_whisper_model"])
            except Exception as e:
                log("live transcript failed:", repr(e))
                return
            if text and not self.done.is_set():
                self.text = text
                if self.job is None or self.job.live():
                    overlay("listening", text, qid=self.job.id if self.job else None)

    def stop(self):
        """Returns the words shown so far without waiting for a pass that is still running: the final transcription
        starts at once and runs alongside it (it can't be stopped mid-pass and took up to 3 s under load). Measured
        with a busy CPU: 3.3 s from letting go to the final text instead of 4.6 s."""
        self.done.set()
        return self.text


# ---------- Claude ----------

def _context_notes():
    parts = []
    for pattern in S["context_files"]:
        base = HERE
        for p in sorted(base.glob(pattern)) if any(c in pattern for c in "*?") else [base / pattern]:
            p = p.resolve()
            if p.exists():
                parts.append(f"<notes file=\"{p.name}\">\n{p.read_text(encoding='utf-8')}\n</notes>")
    return "\n\n".join(parts)


def system_prompt():
    return (
        f"You are a voice co-pilot for a Minecraft streamer who is live right now, playing "
        f"{S['pack'] or 'a modded Minecraft pack'}. "
        "They hold a key, ask a question out loud and you answer in their headset, so they never have to "
        "leave the game to read a guide.\n"
        "Every question comes with a screenshot of their game at the moment they asked. Look at it first: "
        "name what you see when it matters (a block, a GUI, an error, a missing cable or channel) and debug "
        "their actual setup, not a generic one.\n"
        "Your reply is read aloud by a text-to-speech voice:\n"
        "- One to three short sentences, about 50 words at most, unless they ask for steps. For steps, give at "
        "most the next three, then stop; they will ask for more.\n"
        "- Plain spoken words only: no markdown, lists, symbols, emoji or URLs. Say numbers with what they "
        "count (\"eight channels\", \"two thousand FE a tick\").\n"
        "- If you cannot tell from the screenshot, say what to point the camera at or what to open. If you are "
        "not sure a mod works the way you think in this pack's version, say so in a few words instead of "
        "guessing. Wrong confident advice on a live stream is worse than \"check JEI for that recipe\".\n"
        "Checklist: one checklist can be on their screen; each message shows it with step numbers. When they ask "
        "for a checklist, a plan or the steps for a build, say one short sentence out loud (\"I put the eight "
        "steps on your checklist\"), then on a new line write @@CHECKLIST and one line of JSON. That line is never "
        "read aloud, so it is the one exception to the plain-words rule. Formats:\n"
        '@@CHECKLIST {"set": {"title": "Turbine", "items": [{"text": "Craft 34 turbine casings", '
        '"need": {"mod:item_id": 34}}, {"text": "Place the controller"}]}}\n'
        '@@CHECKLIST {"check": [2]} and the same with "uncheck", "remove" (step numbers), "add" (items), '
        '"rename" (a title), or {"clear": true}, {"hide": true}, {"show": true}. Several ops can go in a list.\n'
        "Steps: up to twelve, each under eight words, in build order. Give \"need\" only for steps that are about "
        "having items (gather, craft), with the item's registry id and the full count: it ticks itself off when "
        "their inventory holds that many and shows their progress. When any variant of an item will do (steel from "
        "any mod, any planks, any glass), use the item tag with a # instead of an id: {\"#c:ingots/steel\": 140}; "
        "any item in the tag counts. Only use ids and tags you are sure of (the inventory in "
        "the world data shows exact ids); leave need out otherwise. If you are unsure of a recipe or a count in "
        "this pack, make the step \"Check the recipe in JEI\" instead of guessing.\n"
        "Notes: when they ask you to save, pin, note or remember something, pin it as a note in the corner of "
        "their screen: say a few words (\"Pinned it.\"), then on its own line write @@CHECKLIST {\"note\": "
        "\"ME controller: 1 engineering processor, 4 fluix crystals\"} with the note itself, under ninety "
        "characters. That works even when the thing to save came from an earlier answer.\n"
        "Recipes: you can look up this pack's real recipes (the server's, so what JEI shows) with the Bash tool, "
        "and that is the only command you may run: `python ../recipes.py find <words>` for an item id, "
        "`python ../recipes.py show <id>` for the recipes and machines that make it, and "
        "`python ../recipes.py need <id> <count> [<id> <count> ...]` for the crafting steps and the totals to "
        "gather. Use it before you put recipe counts or ids in a checklist, and when they ask what something "
        "needs or how it's made; not for other questions. Before the first lookup, write one short sentence such "
        "as \"Let me check the recipes.\" so they hear something. Put the totals in the checklist's need "
        "(tags stay tags, e.g. {\"#c:ingots/graphite\": 155}), and say which machine a non-crafting part comes "
        "from.\n"
        + "Web search: you can search the web only when they ask you to (\"look it up\", \"search the web\", "
          "\"google it\"); those questions reach a version of you that has search. Otherwise answer from what you "
          "know and the notes; if that isn't enough, say so and suggest they ask you to look it up.\n" +
        "Notes the streamer collected (versions may differ from the pack they are playing):\n\n"
        + _context_notes()
    )


def _have_api_key():
    if os.environ.get("ANTHROPIC_API_KEY"):
        return True
    kf = HERE / "api_key.txt"
    if kf.exists() and kf.read_text().strip():
        os.environ["ANTHROPIC_API_KEY"] = kf.read_text().strip()
        return True
    return False


history = []  # [(question, answer)]


def ask_api(question, shot):
    import anthropic
    client = anthropic.Anthropic()
    msgs = []
    for q, a in history[-S["history"]:]:
        msgs += [{"role": "user", "content": q}, {"role": "assistant", "content": a}]
    msgs.append({"role": "user", "content": message_content(question, shot)})
    resp = client.messages.create(
        model=S["model"], max_tokens=4000,
        system=[{"type": "text", "text": system_prompt(), "cache_control": {"type": "ephemeral"}}],
        thinking={"type": "adaptive"},
        output_config={"effort": S["effort"]},
        messages=msgs,
        extra_headers={"anthropic-beta": "server-side-fallback-2026-07-01"},
        extra_body={"fallbacks": "default"},
    )
    if resp.stop_reason == "refusal":
        return "I can't help with that one."
    return " ".join(b.text for b in resp.content if b.type == "text").strip()


class CliSession:
    """One `claude -p` process kept open for the whole stream (stream-json in and out).

    Saves the ~2-3 s start-up per question, sends the screenshot inside the message (no extra turn to open a
    file), remembers earlier questions itself, and streams the answer so the voice can start on sentence one.
    Restarted after `cli_max_questions` questions so the screenshots it keeps don't slow it down.
    """

    def __init__(self, name="claude", system=None, effort=None, system_file="system.txt", tools=(), allowed=None):
        self.in_use = False     # mid-answer (a cancelled question kills the session then)
        self.p = None
        self.count = 0
        self.lock = threading.Lock()
        self.name = name
        self.system = system or system_prompt   # called at each (re)start
        self.effort = effort                    # None = settings "effort"
        self.system_file = system_file
        self.tools = list(tools)                # built-in tools it may use, e.g. ["WebSearch", "WebFetch"]
        self.allowed = list(allowed) if allowed is not None else self.tools  # permission rules (others are denied)

    def _start(self):
        self.close()
        sp = WORK / self.system_file
        sp.write_text(self.system(), encoding="utf-8")
        cmd = ["claude", "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
               "--include-partial-messages", "--model", S["model"], "--effort", self.effort or S["effort"],
               "--tools", ",".join(self.tools) or "",
               *(["--allowedTools", *self.allowed] if self.allowed else []),
               "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence",
               "--system-prompt-file", str(sp)]
        self.p = subprocess.Popen(subprocess.list2cmdline(cmd), shell=True, cwd=WORK, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
        self.count = 0
        log(f"{self.name} session started")

    def close(self):
        if self.p and self.p.poll() is None:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.p.pid)], capture_output=True)
        self.p = None

    def warm(self):
        with self.lock:
            self._start()

    def ask(self, question, shot, on_text, content=None):
        """Streams answer text to on_text(delta); returns the whole answer. content replaces the usual message."""
        with self.lock:
            if self.p is None or self.p.poll() is not None or self.count >= S.get("cli_max_questions", 15):
                self._start()
            self.count += 1
            self.in_use = True
            msg = {"type": "user", "message": {"role": "user",
                                               "content": content or message_content(question, shot)}}
            p = self.p
            p.stdin.write(json.dumps(msg) + "\n")
            p.stdin.flush()
            watchdog = threading.Timer(150, self.close)  # a stuck answer kills the session (recipe lookups take ~45 s)
            watchdog.start()
            streamed = []
            try:
                for line in p.stdout:
                    try:
                        ev = json.loads(line)
                    except ValueError:
                        continue
                    if ev.get("type") == "stream_event":
                        e = ev.get("event", {})
                        d = e.get("delta", {})
                        if e.get("type") == "content_block_delta" and d.get("type") == "text_delta":
                            ACTIVITY.pop("tool", None)
                            streamed.append(d["text"])
                            on_text(d["text"])
                        elif e.get("type") == "content_block_start" and \
                                (e.get("content_block") or {}).get("type") in ("tool_use", "server_tool_use"):
                            ACTIVITY["tool"] = e["content_block"].get("name") or "a tool"  # progress in the box
                    elif ev.get("type") == "assistant":  # a whole message: log the commands Claude runs
                        for blk in (ev.get("message") or {}).get("content") or []:
                            if isinstance(blk, dict) and blk.get("type") == "tool_use":
                                inp = blk.get("input") or {}
                                log(f"{self.name} used {blk.get('name')}:",
                                    str(inp.get("command") or inp.get("query") or inp)[:200])
                    elif ev.get("type") == "result":
                        if ev.get("is_error"):
                            log(f"{self.name} error:", str(ev.get("result"))[:300])
                        text = "".join(streamed).strip()
                        if not text:  # nothing streamed: speak the final result instead
                            text = str(ev.get("result") or "").strip()
                            on_text(text)
                        return text
            finally:
                watchdog.cancel()
                self.in_use = False
            self.p = None
            log(f"{self.name} session ended mid-answer")
            on_text("Sorry, Claude didn't answer. Ask again.")
            return ""


ACTIVITY = {}  # {"tool": name} while Claude is using a tool (the box shows "Checking recipes... 12 s")


# The answer session may run only the recipe lookup (recipes.py, the pack's real recipes: what JEI shows).
CLI = CliSession(tools=["Bash"], allowed=["Bash(python ../recipes.py:*)"])

# Web search only when they ask for it ("look it up", "search the web", "google it"...): those questions go to a
# second kept-open session that has the WebSearch and WebFetch tools; every other question has no tools at all.
SEARCH_ASKED = re.compile(
    r"\b(?:look(?:s|ing)? (?:it |that |this |them )?up|google|googl(?:e|ing)|web ?search|"
    r"search (?:the )?(?:web|internet|online|it|that|for (?:it|that))|(?:look|check|search) (?:it |that )?online|"
    r"(?:on|from) the (?:web|internet)|check the wiki)\b", re.I)


def search_system_prompt():
    return (system_prompt() + "\nThey asked you to look this up, so use web search for this answer (two searches "
            "at most; WebFetch a page only if the search results don't answer it). Before the first search, write "
            "one short sentence such as \"Let me look that up.\" so they hear something while you search. Then "
            "answer by the same spoken rules: no URLs or site names read out unless they ask where it came from, "
            "and say if the sources disagree or are for another version of the pack or mod. Don't add a list of "
            "sources or links at the end; everything you write is read aloud.\n")


SEARCH_CLI = CliSession("web-search", system=search_system_prompt, system_file="system_search.txt",
                        tools=["WebSearch", "WebFetch"])


class NoSources:
    """Web search answers end with a "Sources:" list of links: keep it out of the voice and the box.
    Also puts a space back where the text resumes after a search ("Let me look that up.I found...")."""

    def __init__(self, out):
        self.out, self.line, self.done, self.last = out, "", False, ""

    def _emit(self, text):
        if self.last and self.last[-1] in ".!?" and text[:1].isalnum():
            text = " " + text
        if text:
            self.last = text
            self.out(text)

    def feed(self, delta):
        if self.done:
            return
        self.line += delta
        while "\n" in self.line:
            head, self.line = self.line.split("\n", 1)
            if head.strip().lstrip("*#").lower().startswith("sources"):
                self.done = True
                return
            self._emit(head + "\n")
        if len(self.line) > 12 and not self.line.strip().lstrip("*#").lower().startswith("sources"):
            self._emit(self.line)
            self.line = ""

    def finish(self):
        if not self.done and self.line and not self.line.strip().lstrip("*#").lower().startswith("sources"):
            self._emit(self.line)
        self.line = ""


def ask_cli(question, shot, on_text=lambda t: None):
    if SEARCH_ASKED.search(question):
        log("web search asked")
        f = NoSources(on_text)
        a = SEARCH_CLI.ask(question, shot, f.feed)
        f.finish()
        a = re.split(r"\n\s*[*#]*\s*sources\b", a, flags=re.I)[0].strip()
        return re.sub(r"([.!?])(?=[A-Za-z])", r"\1 ", a)
    a = CLI.ask(question, shot, on_text)
    return re.sub(r"([.!?])(?=[A-Z])", r"\1 ", a)  # "Let me check the recipes.I put..." after a lookup


from checklist import Checklist, SpokenFilter, parse_inv, split_answer  # noqa: E402
from history import Feedback, History, local_command, new_id  # noqa: E402
import local_llm  # noqa: E402
HISTORY = History(WORK / "history.jsonl", keep=int(S.get("history_keep", 50)))
FEEDBACK = Feedback(WORK / "feedback.jsonl")
CHECK = Checklist(WORK / "checklist.json", overlay_checklist, log)


_bad_tags = set()


def count_tag(tag):
    """How many items in the player's inventory are in an item tag ("#c:ingots/steel"), via vanilla
    `execute if items`. None if the server didn't answer or doesn't know the tag (logged once)."""
    if tag in _bad_tags or not re.fullmatch(r"#[a-z0-9_.-]+:[a-z0-9_./-]+", tag):
        return None
    out = WORLD.run(f"execute if items entity {S['player']} container.* {tag}") or ""
    m = re.search(r"Count: (\d+)", out)
    if m:
        return int(m.group(1))
    if out.startswith("Test failed"):
        return 0
    if "Unknown item tag" in out:
        _bad_tags.add(tag)
        log(f"checklist: the server has no item tag {tag}")
    return None


from ae2count import count_drives  # noqa: E402
_ae2 = {"at": 0.0, "items": None, "warned": False}


def _ae2_counts(counts):
    """Adds what's in the AE2 drives (ae2count.py, over RCON), read every ae2_poll seconds."""
    if not (S.get("world_ssh") and S.get("ae2_drives")):
        return
    if time.time() - _ae2["at"] >= S.get("ae2_poll", 15):
        _ae2["at"] = time.time()
        got = count_drives(WORLD.run, S["ae2_drives"], S.get("ae2_dim", "minecraft:overworld"))
        if got is None:
            if _ae2["items"] is not None or not _ae2["warned"]:
                log("checklist: no AE2 drive answered at", S["ae2_drives"])
            _ae2["warned"] = True
        _ae2["items"] = got
    for k, v in (_ae2["items"] or {}).items():
        if not k.startswith("#"):
            counts[k] = counts.get(k, 0) + v


def inventory_counts():
    """{id or #tag: n} for the checklist, or None. The mod's inventory pushes when it's connected (tags it doesn't
    count yet are asked once, then come with every push); else /mdinv and `execute if items` over RCON."""
    if MODS.connected() and MODS.inv is not None:
        counts = dict(MODS.inv)
        for tag in CHECK.needed_tags():
            if tag not in MODS.inv_tags:
                r = MODS.request({"type": "tag_count", "tag": tag}, 2)
                if r and r.get("count") is not None:
                    MODS.inv_tags[tag] = r["count"]
                elif r:
                    log(f"checklist: the mod can't count {tag}")
            if tag in MODS.inv_tags:
                counts[tag] = MODS.inv_tags[tag]
        _ae2_counts(counts)
        return counts
    if not (S.get("world_ssh") and _minecraft_rect()):
        return None
    counts = parse_inv(WORLD.run(f"mdinv {S['player']}"))
    if counts is None:
        return None  # not on that server
    for tag in CHECK.needed_tags():
        n = count_tag(tag)
        if n is not None:
            counts[tag] = n
    _ae2_counts(counts)
    return counts


def checklist_step():
    """One pass: redraw the checklist and tick off "need" steps the inventory now covers."""
    CHECK.push()  # also redraws it after the overlay restarts
    if not CHECK.wants_inventory():
        return []
    counts = inventory_counts()
    if counts is None:
        return []
    done = CHECK.update_inventory(counts)
    for text in done:
        log("checklist: inventory ticked", text)
    if done and S.get("checklist_speak"):
        # said in the background: the next inventory push must not wait for the voice
        threading.Thread(target=_say_checked, args=(done,), daemon=True).start()
    return done


_say_lock = threading.Lock()


def _say_checked(texts):
    with _say_lock:  # announcements queue behind each other...
        if busy.acquire(blocking=False):  # ...but never talk over an answer
            try:
                speak(" ".join(f"Checked off {t}." for t in texts))
            finally:
                busy.release()


def checklist_poller():
    """Keeps the overlay in sync and ticks off "need" steps: at once on each inventory push from the mod, else
    every checklist_poll seconds."""
    while True:
        MODS.inv_event.wait(S["checklist_poll"])
        MODS.inv_event.clear()
        try:
            checklist_step()
        except Exception as e:
            log("checklist poll failed:", repr(e))


# ---------- local models (backend "local": any OpenAI-compatible server) ----------

LOCAL = {"vision": None, "tools": None, "hold": {}}  # what the server turned out to accept; the live request


def local_system_prompt(tools):
    """A shorter, more explicit prompt for local models (they follow long prompts less well)."""
    recipes = (
        "Recipes: you have tools that read this pack's real recipes (what JEI shows): recipes_find (words -> item "
        "ids), recipes_show (an item id -> the recipes and machines that make it) and recipes_need (item ids and "
        "counts -> crafting steps and totals). Use them when they ask what something needs or how it's made, and "
        "before putting recipe counts in a checklist. Before the first lookup, write \"Let me check the recipes.\"\n"
        if tools else
        "Recipes: you can't look recipes up. If you're not sure of a recipe in this pack, say \"check JEI\".\n")
    return (
        f"You are a voice co-pilot for someone playing {S['pack'] or 'a modded Minecraft pack'}. They ask out "
        "loud and your reply is read aloud in their headset.\n"
        "Rules for every reply:\n"
        "- One to three short sentences, at most 50 words. Plain spoken words: no markdown, no lists, no "
        "asterisks, no emoji, no links.\n"
        "- The game data in the message is exact. Trust it over the picture and over what you remember.\n"
        "- If you are not sure how something works in this modpack, say so briefly instead of guessing.\n"
        "- You can't search the web.\n"
        + recipes +
        "Checklist: only when they ask for a checklist, a plan or build steps, or to change the checklist. Say one "
        "short sentence, then on its own line write @@CHECKLIST followed by one line of JSON with double quotes. "
        "Examples:\n"
        '@@CHECKLIST {"set": {"title": "Piston", "items": [{"text": "Get 4 cobblestone", "need": '
        '{"minecraft:cobblestone": 4}}, {"text": "Craft the piston"}]}}\n'
        '@@CHECKLIST {"check": [2]}   (also "uncheck" or "remove" with step numbers)\n'
        '@@CHECKLIST {"hide": true}   (also {"show": true} or {"clear": true})\n'
        "Use \"need\" only with item ids you see in the game data or a recipe tool result (or a tag like "
        "\"#c:ingots/iron\"); otherwise leave it out.\n"
        "Notes: when they ask you to save, pin, note or remember something, pin it as a note in the corner of "
        "their screen: say a few words (\"Pinned it.\"), then on its own line write @@CHECKLIST {\"note\": "
        "\"ME controller: 1 engineering processor, 4 fluix crystals\"} with the note itself, under ninety "
        "characters. That works even when the thing to save came from an earlier answer.\n"
        "Notes about this pack (may be for another version):\n\n" + _context_notes()
    )


RECIPE_TOOLS = [
    {"type": "function", "function": {
        "name": "recipes_find", "description": "Find item ids by name in this modpack.",
        "parameters": {"type": "object", "properties": {"words": {"type": "string", "description": "e.g. turbine casing"}},
                       "required": ["words"]}}},
    {"type": "function", "function": {
        "name": "recipes_show", "description": "The recipes and machines that make an item (what JEI shows).",
        "parameters": {"type": "object", "properties": {"item": {"type": "string", "description": "item id, e.g. minecraft:piston"}},
                       "required": ["item"]}}},
    {"type": "function", "function": {
        "name": "recipes_need", "description": "Crafting steps and the total raw materials for some items.",
        "parameters": {"type": "object", "properties": {"items": {"type": "array", "items": {
            "type": "object", "properties": {"item": {"type": "string"}, "count": {"type": "integer"}},
            "required": ["item"]}}}, "required": ["items"]}}},
]


def run_recipe_tool(name, args):
    """The same lookups as `python recipes.py find|show|need`, in-process: through the mod's JEI data (the tools
    endpoint) when a mod is connected, else the recipe export."""
    import recipes as R
    R.TOOLS = os.environ.get("MODDECODER_TOOLS", R.TOOLS)
    try:
        if name == "recipes_find":
            out = R.find(str(args.get("words", "")).split())
        elif name == "recipes_show":
            out = R.show(str(args.get("item", "")).strip())
        elif name == "recipes_need":
            pairs = [(str(i.get("item", "")), int(i.get("count") or 1)) for i in args.get("items") or []
                     if isinstance(i, dict)]
            out = R.need(pairs) if pairs else "No items given."
        else:
            out = f"Unknown tool {name}."
    except SystemExit as e:  # recipes.py exits with a message when there is no recipe data at all
        out = str(e)
    except Exception as e:
        out = f"The lookup failed: {e!r}"
    return str(out)[:4000]


def local_user_content(question, shot, vision):
    """The same text as the Claude message (screenshot note, game data, checklist, question), as OpenAI parts."""
    if vision and shot.get("images"):
        text = message_content(question, {**shot, "images": [], "no_screenshot": None})[-1]["text"]
        text = text.replace("No screenshot this time (they turned screenshots off); go by the game data.\n",
                            "Image 1: their whole game screen (shrunk). Image 2: a close-up around the crosshair "
                            "or the mouse.\n")
        return [{"type": "text", "text": text}] + [local_llm.image_part(p) for p in shot["images"]]
    why = shot.get("no_screenshot") or ("the local model can't see images" if not vision else "none was taken")
    return message_content(question, {**shot, "images": [], "no_screenshot": why})[-1]["text"]


def _local_payload(messages, tools):
    p = {"model": S["local_model"], "messages": messages, "max_tokens": int(S.get("local_max_tokens") or 800),
         "temperature": 0.3}
    if tools:
        p["tools"] = RECIPE_TOOLS
    return p


def _local_chat(messages, tools, on_text):
    return local_llm.chat(S["local_url"], _local_payload(messages, tools), on_text, S.get("local_api_key") or "",
                          float(S.get("local_timeout") or 60), LOCAL["hold"])


def ask_local(question, shot, on_text):
    """One answer from the local model, streamed to on_text. Recipe tools in a loop (at most 4 rounds); falls back
    once if the server rejects images or tools; no web search (it says so)."""
    vision_setting = S.get("local_vision", "auto")
    vision = vision_setting is True or (vision_setting == "auto" and LOCAL["vision"] is not False)
    tools = bool(S.get("local_tools", True)) and LOCAL["tools"] is not False
    shown = []
    filt = local_llm.ThinkFilter(local_llm.PlainText(lambda t: (shown.append(t), on_text(t))[1]))
    if SEARCH_ASKED.search(question):
        # no web search with a local model: say so first, then answer from what it knows
        on_text("Web search needs the Claude backend, so this is from what I know. ")
        shown.append("Web search needs the Claude backend, so this is from what I know. ")
        question += ("\n(They asked you to look this up, but you can't search the web: answer from what you know "
                     "and don't pretend you searched.)")
    msgs = [{"role": "system", "content": local_system_prompt(tools)}]
    for q, a in history[-S["history"]:]:
        msgs += [{"role": "user", "content": q}, {"role": "assistant", "content": a}]
    msgs.append({"role": "user", "content": local_user_content(question, shot, vision)})
    raw = []
    for rnd in range(5):  # up to 4 rounds of tool calls, then a final answer without tools
        use_tools = tools and rnd < 4
        try:
            r = _local_chat(msgs, use_tools, lambda d: (raw.append(d), ACTIVITY.pop("tool", None), filt.feed(d)))
        except local_llm.LocalError as e:
            if not e.status:
                raise
            if use_tools and LOCAL["tools"] is None and (local_llm.mentions(e, "tool", "function") or not vision):
                LOCAL["tools"] = False
                log(f"local model rejected tools ({e}); answering without recipe lookups from now on")
                tools = False
                msgs[0]["content"] = local_system_prompt(False)
                continue
            if vision and vision_setting == "auto" and LOCAL["vision"] is None:
                LOCAL["vision"] = False
                vision = False
                log(f"local model rejected the screenshot ({e}); sending none from now on")
                msgs[-1] = {"role": "user", "content": local_user_content(question, shot, False)}
                continue
            raise
        if vision and vision_setting == "auto":
            LOCAL["vision"] = True
        if use_tools:
            LOCAL["tools"] = LOCAL["tools"] if LOCAL["tools"] is not None else True
        calls = [c for c in r["tool_calls"] if c.get("name")]
        if r.get("finish") == "length":
            log(f"local model hit local_max_tokens ({S.get('local_max_tokens')}); the answer may be cut off")
        if not calls:
            if os.environ.get("MODDECODER_DEBUG_LOCAL"):
                log("local raw answer:", "".join(raw)[-1500:])
            break
        msgs.append({"role": "assistant", "content": r["text"] or None, "tool_calls": [
            {"id": c["id"] or f"call_{rnd}_{i}", "type": "function",
             "function": {"name": c["name"], "arguments": c["arguments"] or "{}"}} for i, c in enumerate(calls)]})
        ACTIVITY["tool"] = "recipes"  # progress in the box: "Checking recipes... N s"
        for i, c in enumerate(calls):
            try:
                args = json.loads(c["arguments"] or "{}")
            except ValueError:
                args = {}
            result = run_recipe_tool(c["name"], args if isinstance(args, dict) else {})
            log(f"local model used {c['name']}: {json.dumps(args)[:120]} -> {result.splitlines()[0][:100] if result else ''}")
            msgs.append({"role": "tool", "tool_call_id": c["id"] or f"call_{rnd}_{i}", "content": result})
        # "Checking recipes" stays up until the model's next words arrive (cleared in the on_text above)
    filt.finish()
    text = "".join(shown).strip()
    # checklist ops can sit in raw text the filters dropped (a ```json fence without the marker): keep them
    raw_text = "".join(raw)
    if MARK_RE.search(raw_text) and not MARK_RE.search(text):
        text += "\n" + raw_text[MARK_RE.search(raw_text).start():]
    elif "@@" not in text and split_answer(raw_text)[1]:
        text += "\n@@CHECKLIST " + json.dumps(split_answer(raw_text)[1])
    return text


MARK_RE = re.compile(r"@@CHECKLIST", re.I)


def local_complete(system, prompt, max_tokens=200):
    """A short, text-only answer (pinned-note summaries) from the local model."""
    msgs = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
    out = []
    p = _local_payload(msgs, False)
    p["max_tokens"] = max_tokens
    local_llm.chat(S["local_url"], p, out.append, S.get("local_api_key") or "", float(S.get("local_timeout") or 60))
    text = []
    f = local_llm.ThinkFilter(local_llm.PlainText(text.append))
    f.feed("".join(out))
    f.finish()
    return "".join(text).strip()


def local_warm():
    """Loads the model into memory now (Ollama loads on the first request, which can take 10-30 s)."""
    t = time.time()
    try:
        p = _local_payload([{"role": "user", "content": "Reply with OK."}], False)
        p["max_tokens"] = 1
        local_llm.chat(S["local_url"], p, lambda d: None, S.get("local_api_key") or "", 120)
        log(f"local model {S['local_model']} ready at {S['local_url']} ({time.time() - t:.1f}s)")
    except Exception as e:
        log(f"local model not reachable at {S['local_url']} ({e}). Is Ollama / LM Studio running, and is "
            f"\"{S['local_model']}\" downloaded?")


def use_api():
    return S["backend"] == "api" or (S["backend"] == "auto" and _have_api_key())


def ask_fake(question, shot, on_text):
    """backend "fake" (tests): no Claude. Optionally "uses a tool", waits fake_delay seconds, then streams a canned
    answer in a few pieces, like the real session."""
    if S.get("fake_tool"):
        on_text("Let me check. ")
        ACTIVITY["tool"] = S["fake_tool"]
    time.sleep(float(S.get("fake_delay", 3)))
    ACTIVITY.pop("tool", None)
    a = f"This is the fake backend. You asked: {question.rstrip('?.!')}. Nothing was sent to Claude."
    for i in range(0, len(a), 24):
        on_text(a[i:i + 24])
        time.sleep(0.05)
    return ("Let me check. " if S.get("fake_tool") else "") + a


def ask(question, shot, on_text):
    if S["backend"] == "fake":
        return ask_fake(question, shot, on_text)
    if S["backend"] == "local":
        return ask_local(question, shot, on_text)
    if use_api():
        a = ask_api(question, shot)
        on_text(a)
        return a
    return ask_cli(question, shot, on_text)


# ---------- voice ----------



def _synth(text):
    import asyncio
    import edge_tts
    import soundfile as sf

    async def go():
        buf = io.BytesIO()
        async for chunk in edge_tts.Communicate(text, S["voice"]).stream():
            if chunk["type"] == "audio":
                buf.write(chunk["data"])
        return buf.getvalue()

    return sf.read(io.BytesIO(asyncio.run(go())), dtype="float32")


def _synth_hedged(text, after=1.2):
    """Edge TTS answers in ~0.5-1 s (en-US-JennyNeural; "Multilingual" voices take ~2-3 s for text they haven't
    said before), but now and then a request stalls for ~5 s. If this one isn't back after `after` seconds, a second
    identical request is started and whichever finishes first is used."""
    done = threading.Event()
    out = {}

    def run(tag):
        try:
            r = _synth(text)
            out.setdefault("audio", r)
            out.setdefault("by", tag)
        except Exception as e:
            out.setdefault("errors", []).append(e)
            if len(out["errors"]) < 2 and tag == "first" and not done.is_set():
                return  # the hedge (or a retry below) may still succeed
        done.set()

    t0 = time.time()
    threading.Thread(target=run, args=("first",), daemon=True).start()
    if not done.wait(after):
        threading.Thread(target=run, args=("hedge",), daemon=True).start()
        done.wait(20)
    if "audio" not in out:
        raise (out.get("errors") or [TimeoutError("voice: no audio in 20 s")])[0]
    if out["by"] == "hedge":
        log(f"voice: first request stalled; the second one answered ({time.time() - t0:.1f}s)")
    return out["audio"]


def _sentences(text):
    import re
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", text) if p.strip()]
    # first chunk short so the voice starts fast, the rest in pairs
    return parts[:1] + [" ".join(parts[i:i + 2]) for i in range(1, len(parts), 2)]


class Voice:
    """Takes text as it arrives (feed), speaks each sentence as soon as it is complete.
    One thread makes the audio, another plays it, so sentence two is made while sentence one plays."""

    def __init__(self):
        import re
        self.re = re
        self.buf = ""
        self.first_at = None      # first audio ready to play
        self.first_queued = None  # first sentence handed to the synthesizer
        self.last_feed = time.time()
        self.text_q = queue.Queue()
        self.audio_q = queue.Queue()
        self.stop = threading.Event()  # its own: a newer voice must not revive a stopped one
        VOICES.add(self)
        threading.Thread(target=self._make, daemon=True).start()
        self.player = threading.Thread(target=self._play, daemon=True)
        self.player.start()

    def feed(self, delta):
        self.buf += delta
        self.last_feed = time.time()
        while True:
            m = self.re.search(r"[.!?](\s+)", self.buf)
            if not m:
                return
            self.say(self.buf[:m.start() + 1])
            self.buf = self.buf[m.end():]

    def say(self, sentence):
        if sentence.strip():
            self.first_queued = self.first_queued or time.time()
            self.text_q.put(sentence.strip())

    def flush_if_idle(self, seconds):
        """A sentence that ends the text so far is said once no more text came for `seconds` (Claude paused to
        use a tool): it would otherwise wait for the next sentence to start."""
        if self.buf.rstrip().endswith((".", "!", "?")) and time.time() - self.last_feed >= seconds:
            self.say(self.buf)
            self.buf = ""

    def finish(self):
        self.say(self.buf)
        self.buf = ""
        self.text_q.put(None)

    def wait(self):
        self.player.join()

    def _make(self):
        while (t := self.text_q.get()) is not None:
            if self.stop.is_set():
                break
            try:
                self.audio_q.put(_synth_hedged(t))
            except Exception as e:
                log("voice failed:", repr(e))
        self.audio_q.put(None)

    def _play(self):
        import sounddevice as sd
        device = _device("output", S["speaker"])
        saved = []
        while (x := self.audio_q.get()) is not None:
            if self.stop.is_set():
                break
            data, sr = x
            self.first_at = self.first_at or time.time()
            if TTS_OUT:
                saved.append((data, sr))
                continue
            if "--quiet" in sys.argv:
                log(f"(quiet: {len(data) / sr:.1f}s of speech not played)")
                continue
            sd.play(data, sr, device=device)
            sd.wait()
        VOICES.discard(self)
        if TTS_OUT and saved:
            import numpy as np
            import soundfile as sf
            sr = saved[0][1]
            audio = np.concatenate([d for d, r in saved if r == sr])
            global _tts_n
            _tts_n += 1
            out = TTS_OUT.replace("{n}", str(_tts_n))
            sf.write(out, audio, sr)
            log(f"tts-out: {len(audio) / sr:.1f}s of speech written to {out}")


_tts_n = 0


def speak(text):
    v = Voice()
    v.feed(text)
    v.finish()
    v.wait()


VOICES = set()


def stop_speaking():
    for v in list(VOICES):
        v.stop.set()
        v.text_q.put(None)  # wake its threads
    if TTS_OUT:
        return
    import sounddevice as sd
    sd.stop()


# ---------- main ----------

busy = threading.Lock()  # held while a question is answered or a checklist line is spoken


class Job:
    """One question. A newer question, a tap of the key, or the time limit cancels it: its voice stops, its Claude
    answer is abandoned (the session is restarted), and nothing it does afterwards reaches the box."""
    lock = threading.Lock()
    current = None

    def __init__(self, source="voice"):
        self.id = new_id()
        self.source = source
        self.cancelled = threading.Event()
        self.reason = None
        self.phase = "listening"
        self.t_up = time.time()
        self.timings = {}
        with Job.lock:
            Job.current = self

    def live(self):
        return Job.current is self and not self.cancelled.is_set()

    def show(self, state, q="", a="", status=None):
        if self.live():
            overlay(state, q, a, status=status, qid=self.id)


def cancel_current(reason):
    """Stops whatever the current question is doing. Returns True if there was something to stop."""
    with Job.lock:
        job = Job.current
    stop_speaking()
    if not job or job.cancelled.is_set() or job.phase == "done":
        return False
    job.reason = reason
    job.cancelled.set()
    log(f"cancelled ({reason}) during {job.phase}")
    if job.phase == "claude":
        _abandon_sessions()
    return True


def _abandon_sessions():
    """Kills the Claude CLI sessions that are mid-answer (an abandoned answer never shows up later) and opens fresh
    ones in the background, so the next question doesn't wait for the start-up."""
    req = LOCAL["hold"].get("req")
    if req:
        req.abort()  # a local model's answer: just stop the HTTP stream (there is no session to restart)
    for s in (CLI, SEARCH_CLI):
        if s.in_use:
            s.close()
            threading.Thread(target=s.warm, daemon=True).start()


TOOL_STATUS = {"Bash": "Checking recipes", "recipes": "Checking recipes", "WebSearch": "Searching the web",
               "WebFetch": "Reading a web page"}


def _status(elapsed):
    tool = ACTIVITY.get("tool")
    return f"{TOOL_STATUS.get(tool, 'Using ' + tool) if tool else 'Thinking'}... {int(elapsed)} s"


def handle(job, audio_or_text, shot, partial=""):
    """Answers one question (spoken audio or typed text) unless it is cancelled on the way."""
    if not busy.acquire(timeout=15):  # the previous question is unwinding (it was cancelled: normally < 1 s)
        log("previous question didn't let go in 15 s; dropped this one")
        return
    try:
        _handle(job, audio_or_text, shot, partial)
    except Exception as e:
        log("question failed:", repr(e))
    finally:
        if job.phase != "done":
            job.phase = "done"
        busy.release()


def _handle(job, audio_or_text, shot, partial):
    t0 = time.time()
    up = min(job.t_up, t0)  # key-up (a typed question: when it was asked)
    if job.cancelled.is_set():
        return
    if isinstance(audio_or_text, str):
        q = audio_or_text.strip()
    else:
        job.phase = "whisper"
        job.show("thinking", partial or "...", status="Listening back...")
        q = transcribe(audio_or_text, cancel=job.cancelled)
        if q is None or job.cancelled.is_set():
            return
    job.timings["whisper"] = round(time.time() - t0, 2)
    if len(q) < 3:
        peak = 0.0 if isinstance(audio_or_text, str) or len(audio_or_text) == 0 else float(abs(audio_or_text).max())
        log(f"heard nothing (mic peak level {peak:.4f} of 1.0; under 0.001 means the mic is muted or the wrong one)")
        if peak < 0.001:
            hint = ("Your mic is silent. Check it isn't muted, or set \"mic\" in app/settings.json "
                    "to the one you talk into (the app's log lists them at start).")
        else:
            hint = "Didn't catch any words. Hold the key while you talk, then let go."
        job.show("answer", "(nothing heard)", hint)
        return
    log("Q:", q)
    job.q = q
    world = MODS.world_key()

    # ---- commands that never need Claude
    cmd = local_command(q)
    if cmd:
        job.phase = "local"
    if cmd == "dismiss":
        log("dismissed by voice")
        job.show("hide")
        return
    if cmd == "pin":
        pin_answer(None, say=True)
        return
    if cmd == "wrong":
        last = HISTORY.last(world)
        if last:
            rate(last["id"], -1, "voice")
            job.show("answer", q, "Noted: that answer is marked wrong.")
            speak("Noted.")
        else:
            speak("There's no answer to mark.")
        return
    job.show("thinking", q, status="Thinking... 0 s")
    quick = CHECK.local(q)
    if quick:
        log(f"checklist ({time.time() - t0:.1f}s):", quick)
        job.show("answer", q, quick)
        _remember(job, world, q, quick, "local")
        if job.live():
            speak(quick)
        return

    # ---- Claude, in a worker thread so this one can cancel it, time it out and report progress
    if shot.get("world_done"):
        shot["world_done"].wait(2)  # started at key press, normally long done
    if job.cancelled.is_set():
        return
    t1 = time.time()
    job.phase = "claude"
    ACTIVITY.clear()
    voice = Voice()
    shown = []

    def spoken(delta):
        if not job.live():
            return  # an abandoned answer never reaches the voice or the box
        if not shown:
            job.timings["first_text"] = round(time.time() - up, 2)
        voice.feed(delta)
        shown.append(delta)
        job.show("answer", q, "".join(shown), status=None)
    filt = SpokenFilter(spoken)  # the @@CHECKLIST line is acted on, never read out
    result = {}
    done = threading.Event()

    def work():
        try:
            result["a"] = ask(q, shot, filt.feed)
        except Exception as e:
            result["error"] = e
        finally:
            done.set()
    threading.Thread(target=work, daemon=True).start()
    limit = float(S.get("time_limit") or 0)
    last_status = 0.0
    while not done.wait(0.1):
        elapsed = time.time() - t1
        if job.cancelled.is_set():
            if done.is_set():
                break  # it finished just as they pressed: handled below
            _remember(job, world, q, "".join(shown), "cancelled: " + (job.reason or "?"), feedback_only=True)
            return
        if limit and elapsed > limit:
            job.cancelled.set()
            job.reason = "time limit"
            log(f"time limit: no answer after {limit:.0f} s; restarting the Claude session")
            _abandon_sessions()
            stop_speaking()
            msg = "That took too long, ask again."
            overlay("answer", q, msg, qid=job.id)
            _remember(job, world, q, "".join(shown), "timeout", feedback_only=True)
            speak(msg)
            return
        voice.flush_if_idle(0.35)  # "Let me check the recipes." is said now, not after the lookup
        if time.time() - last_status >= 1.0:
            last_status = time.time()
            if shown and not ACTIVITY.get("tool"):
                continue  # text is streaming: the box shows it
            job.show("answer" if shown else "thinking", q, "".join(shown), status=_status(elapsed))
    if job.cancelled.is_set():
        if result.get("a") and job.reason != "time limit":
            # the whole answer was already on screen when the key went down: keep it in history and feedback
            a, _ = split_answer(result["a"])
            history.append((q, a))
            job.timings["claude"] = round(time.time() - t1, 2)
            _remember(job, world, q, a, "answered (then interrupted)")
            log(f"A (interrupted after it was shown):", a)
        return
    a = result.get("a")
    if "error" in result:
        log("ask failed:", repr(result["error"]))
        a = "Sorry, that failed. Check the assistant window."
        voice.feed(a)
    filt.finish()
    voice.finish()
    a, ops = split_answer(a or "")
    for op in ops:
        if isinstance(op, dict) and isinstance(op.get("note"), str) and op["note"].strip():
            add_note(q, op.pop("note").strip())
    ops = [op for op in ops if not (isinstance(op, dict) and not op)]
    if ops:
        try:
            log("checklist:", ", ".join(CHECK.apply(ops)) or "no change")
        except Exception as e:
            log("checklist ops failed:", repr(e), ops)
    t2 = time.time()
    job.timings["claude"] = round(t2 - t1, 2)
    log(f"A ({t1 - t0:.1f}s whisper, {t2 - t1:.1f}s {'local model' if S['backend'] == 'local' else 'claude'}):", a)
    history.append((q, a))
    job.show("answer", q, a)
    job.phase = "speaking"
    _remember(job, world, q, a, "answered", voice=voice)
    voice.wait()
    job.phase = "done"
    if voice.first_at:
        job.timings["first_audio"] = round(voice.first_at - up, 2)
    first = f"{voice.first_at - up:.1f}s" if voice.first_at else "never"
    log(f"voice started {first} after letting go (first text {job.timings.get('first_text', '-')}s, "
        f"first sentence queued {voice.first_queued - up if voice.first_queued else 0:.1f}s), "
        f"done after {time.time() - up:.1f}s")
    FEEDBACK.add(type="timings", id=job.id, timings=job.timings)


def _remember(job, world, q, a, outcome, feedback_only=False, voice=None):
    if not feedback_only and a:
        HISTORY.add(world, job.id, q, a)
        LAST["id"] = job.id
    FEEDBACK.add(type="answer", id=job.id, world=world, q=q, a=a, outcome=outcome, source=job.source,
                 timings=dict(job.timings), backend=S["backend"],
                 model=S["local_model"] if S["backend"] == "local" else S["model"])


LAST = {"id": None}  # the last answered question's id (what "pin that" pins)


def rate(qid, value, source):
    if qid and HISTORY.rate(qid, value):
        FEEDBACK.add(type="rating", id=qid, value=value, source=source)
        log(f"rated {qid} {'+1' if value > 0 else '-1'} ({source})")
        return True
    return False


NOTE_SYSTEM = ("You turn a Minecraft co-pilot's spoken answer into a pinned note for the corner of the screen. "
               "Reply with the note only: at most two short lines, under 90 characters in total, keeping the "
               "concrete facts (items, counts, steps). No markdown, no quotes.")
NOTES_CLI = None


def summarize(q, a, timeout):
    """A note of at most two short lines, or None if it isn't quick."""
    prompt = f"Question: {q}\nAnswer: {a}"
    out = {}

    def run():
        global NOTES_CLI
        try:
            if S["backend"] == "fake":
                time.sleep(float(S.get("fake_delay", 2)) / 4)
                out["t"] = " ".join(a.split()[:12])
            elif S["backend"] == "local":  # no hidden Claude calls in local mode
                out["t"] = local_complete(NOTE_SYSTEM, prompt, 120)
            elif use_api():
                import anthropic
                resp = anthropic.Anthropic().messages.create(
                    model=S["model"], max_tokens=200, system=NOTE_SYSTEM, output_config={"effort": "low"},
                    messages=[{"role": "user", "content": prompt}])
                out["t"] = " ".join(b.text for b in resp.content if b.type == "text").strip()
            else:
                if NOTES_CLI is None:
                    NOTES_CLI = CliSession("notes", system=lambda: NOTE_SYSTEM, effort="low",
                                           system_file="system_notes.txt")
                out["t"] = NOTES_CLI.ask(prompt, None, lambda t: None, content=[{"type": "text", "text": prompt}])
        except Exception as e:
            log("note summary failed:", repr(e))
    th = threading.Thread(target=run, daemon=True)
    th.start()
    th.join(timeout)
    text = (out.get("t") or "").strip()
    lines = [l.strip() for l in text.splitlines() if l.strip()][:2]
    return "\n".join(lines) if lines and len(" ".join(lines)) <= 160 else None


def add_note(q, text):
    """Pins a note the model wrote ({"note": "..."} after @@CHECKLIST): "save that as a note"."""
    nid = new_id()
    MODS.send({"type": "note", "action": "add", "id": nid, "q": q, "text": text[:160]})
    log(f"note {nid} pinned by the model: {text!r}")
    FEEDBACK.add(type="pin", id=nid, note=text)


def pin_answer(qid, say=False, q=None, a=None):
    """Pins an answer as a note in the mod's corner: the full answer at once, then Claude's two-line summary."""
    item = HISTORY.get(qid) if qid else HISTORY.get(LAST["id"]) or HISTORY.last(MODS.world_key())
    if not item and a:
        item = {"id": qid or new_id(), "q": q or "", "a": a}
    if not item:
        if say:
            speak("There's nothing to pin yet.")
        return
    nid = item["id"]
    MODS.send({"type": "note", "action": "add", "id": nid, "q": item["q"], "text": item["a"]})
    overlay("hide")
    log(f"pinned {nid}")
    if say:
        threading.Thread(target=speak, args=("Pinned.",), daemon=True).start()
    short = summarize(item["q"], item["a"], float(S.get("note_summary_timeout", 15)))
    if short:
        MODS.send({"type": "note", "action": "update", "id": nid, "text": short})
        log(f"note {nid} summarised: {short!r}")
    else:
        log(f"note {nid}: no quick summary, kept the full answer")
    FEEDBACK.add(type="pin", id=nid, note=short or item["a"])


# ---------- messages from the mod (each runs in its own thread) ----------

def start_question(text, source):
    """A typed question (the mod's text box or /moddecoder ask): same path as a spoken one."""
    cancel_current("new question")
    job = Job(source)
    shot = take_screenshot()
    add_world(shot)
    handle(job, text, shot)


def _on_mod_event(kind, msg, reply):
    if kind == "ask" and str(msg.get("text", "")).strip():
        start_question(str(msg["text"]), "typed")
    elif kind == "dismiss":
        cancel_current("dismissed")  # a dismissed answer that is still coming doesn't pop back up
        overlay("hide")
    elif kind == "pin":
        pin_answer(msg.get("qid"), q=msg.get("q"), a=msg.get("a"))
    elif kind == "rate":
        qid = msg.get("qid") or LAST["id"]
        if not rate(qid, 1 if (msg.get("value") or 0) > 0 else -1, msg.get("source", "key")):
            log("rate: no such answer", qid)
    elif kind == "history_req":
        reply({"type": "history", "rid": msg.get("rid"), "world": MODS.world_key(),
               "items": HISTORY.for_world(MODS.world_key(), int(msg.get("limit") or 50))})
    elif kind == "history_delete":
        HISTORY.delete(msg.get("qid"))


def take_screenshot():
    """The game screenshot, unless the mod's settings say not to send one."""
    if MODS.connected() and MODS.prefs.get("screenshot") is False:
        return {"images": [], "world": None, "minecraft": True,
                "no_screenshot": "they turned screenshots off in the mod's settings"}
    return screenshot()


def ws_test():
    """--ws-test: only the mod link. No mic, Claude, voice, screenshot or overlay POST. Holding the mod's
    push-to-talk key runs the same hold/let-go check as main() (hotkey_held) and shows a canned answer."""
    MODS.start(S["mod_ws"] or "127.0.0.1:8771", S.get("tools_port"))
    combos = []  # the mod's key only, so a key press on this PC can't interfere with the test
    log("ws-test: waiting for the mod's push-to-talk key (Ctrl+C to stop)")
    while True:
        if hotkey_held(combos):
            pressed = time.time()
            overlay("listening")
            while hotkey_held(combos):
                time.sleep(0.02)
            held = time.time() - pressed
            q = f"(ws-test) you held the key for {held:.1f} seconds"
            log(f"ws-test: key released after {held:.2f}s")
            overlay("thinking", q)
            time.sleep(1)
            overlay("answer", q, "This is a canned answer from assist.py --ws-test. No mic or Claude was used.")
            time.sleep(3)
            overlay("hide")
        time.sleep(0.02)


def main():
    if WS_TEST:
        try:
            ws_test()
        except KeyboardInterrupt:
            pass
        return
    MODS.start(S["mod_ws"], S.get("tools_port"))
    if "--test" in sys.argv:
        q = sys.argv[sys.argv.index("--test") + 1]
        shot = screenshot()
        if "--world" in sys.argv:  # pretend Minecraft is open, to test the lookup
            shot["minecraft"] = True
        add_world(shot)
        handle(Job("typed"), q, shot)
        import sounddevice as sd
        sd.wait()
        return

    combos = _combos()
    log("loading speech model...")
    import numpy as np
    transcribe(np.zeros(1600, dtype="float32"))  # warm up so the first question is fast
    if S["live_transcript"]:
        transcribe(np.zeros(1600, dtype="float32"), model=S["live_whisper_model"])
    _synth("Ready.")
    if "multilingual" in S["voice"].lower():
        log(f'voice {S["voice"]}: Multilingual voices start each new sentence ~2 s later than the others; '
            'set "voice" to "en-US-JennyNeural" in settings.json for a faster answer')
    if S["backend"] == "local":
        if not S.get("local_model"):
            log('backend "local" needs "local_model" in settings.json (e.g. "bonsai-2:9b"); see the README')
        threading.Thread(target=local_warm, daemon=True).start()  # load the model now, not on the first question
    elif not use_api() and S["backend"] != "fake":
        CLI.warm()  # open the Claude session now so the first question doesn't pay for it
        threading.Thread(target=SEARCH_CLI.warm, daemon=True).start()  # and the web-search one
    backend = S["backend"] if S["backend"] != "auto" else ("api" if _have_api_key() else "cli")
    if backend == "local":
        backend = f"local ({S.get('local_model')} at {S.get('local_url')})"
    keys = S["hotkeys"] + (["the mod's key"] if S["mod_ws"] else [])
    model = "" if S["backend"] == "local" else f" model={S['model']}"
    log_mics()
    log(f"ready. hold {' or '.join(keys)} and ask. backend={backend}{model} time limit {S.get('time_limit')} s")
    threading.Thread(target=checklist_poller, daemon=True).start()
    rec = WavRecorder(WAV_IN) if WAV_IN else Recorder()
    while True:
        if hotkey_held(combos):
            pressed = time.time()
            # any press stops the current question: its voice, and its answer if it's still coming
            cancel_current("key pressed")
            job = Job("voice")
            shot = take_screenshot()
            add_world(shot)
            rec.start()
            overlay("listening", qid=job.id)
            live = LiveTranscript(rec, job) if S["live_transcript"] else None
            while hotkey_held(combos):
                time.sleep(0.02)
            job.t_up = time.time()  # the timings "after letting go" count from here
            audio = rec.stop()
            partial = live.stop() if live else ""
            if job.t_up - pressed < float(S.get("tap_seconds", 0.45)):
                job.cancelled.set()
                job.phase = "done"
                log("tap: cancelled, box hidden")
                overlay("hide")
                continue
            threading.Thread(target=handle, args=(job, audio, shot, partial), daemon=True).start()
        time.sleep(0.02)


if __name__ == "__main__":
    main()
