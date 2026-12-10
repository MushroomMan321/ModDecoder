"""Offline tests for backend "local" (no real model): the real assist.py against tools/fake_openai.py (an
OpenAI-compatible stand-in) and a fake mod with JEI recipes, on spare ports. Typed questions, a fixed screenshot.

  python tools/test_local.py

Run A (normal server): streamed answer reaching the mod, think/markdown stripped, screenshot sent (vision auto),
recipe tool loop through the mod's JEI data with "Checking recipes" progress, checklist ops written the weak-model
way, pin summary by the local model (no Claude), "look it up" (no web search), cancel mid-stream, a new question
replacing a streaming one, no Claude session started at all.
Run B (server rejects images and tools): falls back once, says so in the log, stops sending them.
Run C (local_vision false, time_limit 4): no screenshot and the prompt says why; the time limit aborts the stream.
"""

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP / "tools"))
from test_step3 import Mod, check, results  # noqa: E402

# MODDECODER_TEST_PORT_OFFSET moves every test port, so test runs in two worktrees at once don't collide
_OFF = int(os.environ.get("MODDECODER_TEST_PORT_OFFSET", "0"))
FAKE_PORT, WS_PORT, TOOLS_PORT = 18790 + _OFF, 18781 + _OFF, 18782 + _OFF


def fake_server(*flags):
    p = subprocess.Popen([sys.executable, "-u", str(APP / "tools" / "fake_openai.py"), "--port", str(FAKE_PORT),
                          *flags], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    p.stdout.readline()  # "fake OpenAI-compatible server on ..."
    return p


def fake_requests():
    with urllib.request.urlopen(f"http://127.0.0.1:{FAKE_PORT}/requests", timeout=5) as r:
        return json.loads(r.read())


class App:
    def __init__(self, tmp, name, settings, shot):
        self.dir = tmp / name
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
        self.log_path = self.dir / "app.log"
        self.p = subprocess.Popen(
            [sys.executable, "-u", "assist.py", "--settings", str(self.dir / "settings.json"), "--work",
             str(self.dir / "work"), "--shot-in", str(shot), "--tts-out", str(self.dir / "speech-{n}.wav")],
            cwd=APP, stdout=open(self.log_path, "w", encoding="utf-8"), stderr=subprocess.STDOUT)
        t0 = time.time()
        while "ready. hold" not in self.log() and time.time() - t0 < 120:
            if self.p.poll() is not None:
                raise SystemExit("app exited:\n" + self.log())
            time.sleep(0.2)

    def log(self):
        return self.log_path.read_text(encoding="utf-8") if self.log_path.exists() else ""

    def stop(self):
        self.p.terminate()
        self.p.wait(10)


def finals(mod, after, qid=None):
    return [m for t, m in mod.msgs if t >= after and m.get("type") == "assist" and m.get("state") == "answer"
            and (qid is None or m.get("qid") == qid)]


async def ask(mod, text, settle=2.0, timeout=30):
    """Sends a typed question; returns (start time, qid, last answer text) once answers stop changing."""
    t = time.time()
    await mod.send({"type": "ask", "text": text})
    _, first = await mod.wait_for(lambda m: m.get("type") == "assist" and m.get("qid") and m.get("q") == text, t, 15)
    qid = first and first.get("qid")
    end = time.time() + timeout
    while time.time() < end:
        fs = finals(mod, t, qid)
        if fs and time.time() - max(tt for tt, m in mod.msgs if m.get("qid") == qid) > settle:
            return t, qid, fs[-1]["a"]
        await asyncio.sleep(0.1)
    fs = finals(mod, t, qid)
    return t, qid, fs[-1]["a"] if fs else None


async def run_a(mod, app):
    check("A0. the local model is warmed up at start (no Claude session)",
          "local model fake-local ready" in app.log(), [l for l in app.log().splitlines() if "local" in l][:3])
    t, qid, a = await ask(mod, "what is this block")
    updates = len(finals(mod, t, qid))
    req = [r for r in fake_requests() if "what is this block" in r["question"]][-1]
    check("A1. answer streamed into the box (several updates), <think> and markdown removed",
          a and "This is the fake local model" in a and "<think>" not in a and "**" not in a and updates >= 3,
          f"{updates} updates; final {a!r}")
    check("A2. screenshot sent as an image (vision auto), API key as Bearer, recipe tools offered",
          req["images"] and req["auth"] == "Bearer test-key" and "recipes_show" in req["tools"], str(req)[:200])

    t, qid, a = await ask(mod, "how do I make a piston", settle=2.5)
    statuses = [m.get("status") for tt, m in mod.msgs if tt >= t and m.get("qid") == qid and m.get("status")]
    rounds = [r for r in fake_requests() if "make a piston" in r["question"]]
    check("A3. recipe tool loop: tool call -> recipes_show through the mod's JEI data -> answer from it",
          a and "#minecraft:planks" in a and len(rounds) == 2 and "#minecraft:planks" in rounds[1]["tool_results"][0]
          and "local model used recipes_show" in app.log(), f"answer {a!r}")
    check("A4. progress while the tool runs: 'Checking recipes... N s'",
          any(s.startswith("Checking recipes") for s in statuses), str(statuses[:6]))

    t, qid, a = await ask(mod, "make a checklist for a piston")
    cl = [m for tt, m in mod.msgs if tt >= t and m.get("type") == "checklist"]
    data = cl[-1]["data"] if cl else {}
    check("A5. checklist op written the weak-model way (```json, single quotes, no marker) still works",
          data.get("title") == "Piston" and len(data.get("items", [])) == 2 and a and "{" not in a and "`" not in a,
          f"box: {a!r}; checklist: {data.get('title')} {len(data.get('items', []))} items")

    t = time.time()
    await mod.send({"type": "pin"})
    _, add = await mod.wait_for(lambda m: m.get("type") == "note" and m.get("action") == "add", t, 10)
    _, upd = await mod.wait_for(lambda m: m.get("type") == "note" and m.get("action") == "update", t, 20)
    summary_req = [r for r in fake_requests() if "pinned note" in r["system"].lower()]
    check("A6. pin: note added, then summarised by the local model", add and upd and "Piston: 3 planks" in upd["text"]
          and summary_req, f"update: {upd and upd['text']!r}")

    t, qid, a = await ask(mod, "look up how bee fishing works")
    req = [r for r in fake_requests() if "bee fishing" in r["question"]][-1]
    check("A7. 'look it up': says web search needs the Claude backend, then answers from what it knows",
          a and a.startswith("Web search needs the Claude backend") and "water bee" in a
          and set(req["tools"]) <= {"recipes_find", "recipes_show", "recipes_need"}, repr(a))

    t, qid, _ = await ask(mod, "a slow question", settle=0.1, timeout=3)
    await asyncio.sleep(1.5)
    n_before = len(finals(mod, t, qid))
    td = time.time()
    await mod.send({"type": "dismiss"})
    await asyncio.sleep(4)
    late = [m for tt, m in mod.msgs if tt > td + 0.3 and m.get("qid") == qid]
    gone = [r for r in fake_requests() if "a slow question" in r["question"]][-1].get("client_went_away")
    check("A8. cancel mid-stream: nothing more from it, and the HTTP stream was closed",
          n_before >= 1 and not late and gone, f"{n_before} updates before, {len(late)} after; server saw close: {gone}")

    t1 = time.time()
    await mod.send({"type": "ask", "text": "another slow question"})
    _, m1 = await mod.wait_for(lambda m: m.get("state") == "answer" and m.get("q") == "another slow question", t1, 10)
    t2, qid2, a2 = await ask(mod, "what is this block now")
    late = [m for tt, m in mod.msgs if tt > t2 + 0.3 and m1 and m.get("qid") == m1.get("qid")]
    check("A9. a new question replaces one that is still streaming", m1 and not late and a2
          and "fake local model" in a2, f"{len(late)} late messages; new answer {a2!r}")
    log = app.log()
    check("A10. no Claude anywhere in local mode (no CLI sessions started)",
          "session started" not in log and "anthropic" not in log.lower(),
          [l for l in log.splitlines() if "session" in l][:3])


async def run_b(mod, app):
    t, qid, a = await ask(mod, "how do I make a piston")
    log = app.log()
    check("B1. server rejects tools and images: falls back, answers, and says so in the log",
          a and "can't look recipes up" in a and "rejected tools" in log and "rejected the screenshot" in log,
          [l for l in log.splitlines() if "rejected" in l])
    t, qid, a = await ask(mod, "what is this block")
    reqs = [r for r in fake_requests() if "what is this block" in r["question"]]
    check("B2. ...and stops sending them (one request, no images, no tools)",
          len(reqs) == 1 and not reqs[0]["images"] and not reqs[0]["tools"] and a, str(reqs)[:200])


async def run_c(mod, app):
    t, qid, a = await ask(mod, "what is this block")
    req = [r for r in fake_requests() if "what is this block" in r["question"]][-1]
    check("C1. local_vision false: no image, and the prompt says the model can't see images",
          not req["images"] and "can't see images" in req["user"] and a, req["user"][:120])
    t = time.time()
    await mod.send({"type": "ask", "text": "one more slow question"})
    tt, m = await mod.wait_for(lambda m: m.get("type") == "assist" and "took too long" in m.get("a", ""), t, 15)
    await asyncio.sleep(1.5)
    gone = [r for r in fake_requests() if "one more slow" in r["question"]][-1].get("client_went_away")
    check("C2. time limit (4 s): 'That took too long, ask again', stream closed",
          tt and 3.5 < tt - t < 7 and gone, f"after {tt - t:.1f}s, server saw close: {gone}" if tt else "none")


def main():
    tmp = Path(tempfile.mkdtemp(prefix="moddecoder-local-"))
    from PIL import Image, ImageDraw
    shot = tmp / "shot.jpg"
    img = Image.new("RGB", (640, 360), (60, 120, 60))
    ImageDraw.Draw(img).text((20, 20), "test screenshot", fill=(255, 255, 255))
    img.save(shot, quality=85)
    base = {"hotkeys": [], "overlay": "", "world_ssh": "", "mod_ws": f"127.0.0.1:{WS_PORT}", "tools_port": TOOLS_PORT,
            "backend": "local", "local_url": f"http://127.0.0.1:{FAKE_PORT}/v1", "local_model": "fake-local",
            "local_api_key": "test-key", "local_vision": "auto", "local_tools": True, "live_transcript": False,
            "checklist_speak": False, "time_limit": 30, "checklist_poll": 30}
    for name, flags, settings, scenario in (
            ("A", [], {}, run_a),
            ("B", ["--reject-images", "--reject-tools"], {}, run_b),
            ("C", [], {"local_vision": False, "time_limit": 4}, run_c)):
        srv = fake_server(*flags)
        try:
            app = App(tmp, name, {**base, **settings}, shot)
            try:
                mod = Mod(f"ws://127.0.0.1:{WS_PORT}")
                asyncio.run(mod.connect_and(lambda m: scenario(m, app)))
            finally:
                app.stop()
        finally:
            srv.terminate()
            srv.wait(10)
    print(f"\n{sum(results)}/{len(results)} passed   (logs: {tmp})")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
