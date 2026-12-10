"""Offline tests for the step 3 app features (no game, no Claude: backend "fake").

Part 1 (in-process): the spoken commands that skip Claude, the history store, the feedback log.
Part 2 (the real assist.py in a subprocess, WAV files instead of the mic, a fake mod on spare ports pressing
push-to-talk): progress status, a new question replacing one mid-thinking, a tap cancelling, "pin that" with a
summary, "got it", "that's wrong", a typed question, dismiss while thinking, history requests, a thumbs-up key, and
the time limit (a second run with time_limit 5 and a 20 s fake answer).

  python tools/test_step3.py [--wavs <dir with w1..w7 wavs>] [--keep]
"""

import argparse
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from websockets.asyncio.client import connect

APP = Path(__file__).resolve().parent.parent
# MODDECODER_TEST_PORT_OFFSET moves every test port, so test runs in two worktrees at once don't collide
WS_PORT = 18781 + int(os.environ.get("MODDECODER_TEST_PORT_OFFSET", "0"))
TOOLS_PORT = WS_PORT + 1
sys.path.insert(0, str(APP))
sys.path.insert(0, str(APP / "tools"))
from fake_mod import STATE, FakeMod  # noqa: E402
from history import Feedback, History, local_command  # noqa: E402

results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"\n      {detail}" if detail else ""), flush=True)


# ---------- part 1 ----------

def part1(tmp):
    cases = {"Got it.": "dismiss", "Okay, got it": "dismiss", "Close that.": "dismiss", "Thanks!": "dismiss",
             "Pin that.": "pin", "pin it": "pin", "Save that as a note.": "pin", "That's wrong.": "wrong",
             "No, that's not right": "wrong", "How do I make a piston?": None,
             "Got it, now how do I make a piston?": None, "pin the furnace to the wall": None}
    bad = {t: (local_command(t), want) for t, want in cases.items() if local_command(t) != want}
    check("spoken commands: dismiss / pin / wrong recognised, questions not", not bad, str(bad) if bad else "")
    h = History(tmp / "history.jsonl", keep=3)
    for i in range(5):
        h.add("server:a", f"id{i}", f"q{i}", f"a{i}")
    h.add("local:b", "other", "qb", "ab")
    items = h.for_world("server:a")
    check("history keeps the last N per world, newest first", [i["id"] for i in items] == ["id4", "id3", "id2"]
          and h.for_world("local:b")[0]["id"] == "other", str([i["id"] for i in items]))
    h.rate("id3", -1)
    h.delete("id2")
    h2 = History(tmp / "history.jsonl", keep=3)  # reload from disk
    check("rate and delete persist", [(i["id"], i.get("rating")) for i in h2.for_world("server:a")] ==
          [("id4", None), ("id3", -1)])
    f = Feedback(tmp / "feedback.jsonl")
    f.add(type="answer", id="x", q="q", a="a", timings={"whisper": 1.2})
    f.add(type="rating", id="x", value=1, source="key")
    lines = [json.loads(l) for l in (tmp / "feedback.jsonl").read_text().splitlines()]
    check("feedback log appends answers and ratings", [l["type"] for l in lines] == ["answer", "rating"])


# ---------- part 2 ----------

class App:
    def __init__(self, tmp, name, settings, wavs):
        self.dir = tmp / name
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
        self.log_path = self.dir / "app.log"
        self.p = subprocess.Popen(
            [sys.executable, "-u", "assist.py", "--settings", str(self.dir / "settings.json"), "--work",
             str(self.dir / "work"), "--wav-in", ",".join(str(w) for w in wavs),
             "--tts-out", str(self.dir / "speech-{n}.wav")],
            cwd=APP, stdout=open(self.log_path, "w", encoding="utf-8"), stderr=subprocess.STDOUT)
        t0 = time.time()
        while "ready. hold" not in self.log() and time.time() - t0 < 120:
            if self.p.poll() is not None:
                raise SystemExit("app exited:\n" + self.log())
            time.sleep(0.2)

    def log(self):
        return self.log_path.read_text(encoding="utf-8") if self.log_path.exists() else ""

    def feedback(self):
        p = self.dir / "work" / "feedback.jsonl"
        return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []

    def stop(self):
        self.p.terminate()
        self.p.wait(10)


class Mod(FakeMod):
    """FakeMod that timestamps everything it receives and can press push-to-talk."""

    def __init__(self, url):
        super().__init__(url, log=lambda *a: None)
        self.msgs = []

    async def connect_and(self, script):
        async with connect(self.url) as ws:
            self.ws = ws
            await self.send({"type": "hello", "mc": "26.1.2", "mods": ["Minecraft", "ModDecoder"], "recipes": "JEI",
                             "world": {"key": "server:test", "name": "Test server"},
                             "prefs": {"screenshot": True, "world_state": True}})

            async def receive():
                async for raw in ws:
                    msg = json.loads(raw)
                    self.msgs.append((time.time(), msg))
                    reply = self.answer(msg)
                    if reply:
                        await self.send(reply)
            task = asyncio.create_task(receive())
            try:
                await script(self)
            finally:
                task.cancel()

    async def press(self, hold):
        await self.send({**STATE, "reason": "ptt"})
        await self.send({"type": "ptt", "down": True})
        t = time.time()
        await asyncio.sleep(hold)
        await self.send({"type": "ptt", "down": False})
        return t

    async def wait_for(self, pred, after, timeout):
        end = time.time() + timeout
        while time.time() < end:
            for t, m in list(self.msgs):
                if t >= after and pred(m):
                    return t, m
            await asyncio.sleep(0.05)
        return None, None

    def box(self, after=0.0, qid=None):
        return [(t, m) for t, m in self.msgs if m.get("type") == "assist" and t >= after
                and (qid is None or m.get("qid") == qid)]


def is_final(m):
    return m.get("type") == "assist" and m.get("state") == "answer" and "Nothing was sent to Claude" in m.get("a", "")


async def scenario(mod, app):
    # 1. a question with progress
    t = await mod.press(3.4)
    tl, first = await mod.wait_for(lambda m: m.get("type") == "assist" and m.get("state") == "listening"
                                   and m.get("qid"), t, 3)
    q1 = first["qid"] if first else None
    ta, fin = await mod.wait_for(lambda m: is_final(m) and m.get("qid") == q1, t, 30)
    statuses = [m.get("status") for _, m in mod.box(t, q1) if m.get("status")]
    check("1. progress status while Claude 'checks recipes', counting up, then the answer",
          fin and any(s.startswith("Checking recipes...") for s in statuses) and len(set(statuses)) >= 3,
          f"statuses: {statuses[:8]}  answer: {fin and fin['a'][:60]!r}")

    # 2. a new question mid-thinking replaces the old one
    t2 = await mod.press(3.6)
    _, m2 = await mod.wait_for(lambda m: m.get("type") == "assist" and (m.get("status") or "").startswith("Checking"),
                               t2 + 3.6, 20)
    q2 = m2 and m2.get("qid")
    t3 = await mod.press(3.4)
    _, fin3 = await mod.wait_for(lambda m: is_final(m) and m.get("qid") != q2, t3, 30)
    await asyncio.sleep(5)
    late = [m for tt, m in mod.box(t3, q2)]
    check("2. a second question mid-thinking replaces the first: its answer never shows",
          q2 and fin3 and not late and "smelt iron ore" in fin3["a"].lower(),
          f"q2 messages after the new press: {len(late)}; final: {fin3 and fin3['a'][:70]!r}")
    q3 = fin3 and fin3.get("qid")

    # 3. a tap while thinking cancels
    t4 = await mod.press(3.4)
    _, m4 = await mod.wait_for(lambda m: m.get("type") == "assist" and (m.get("status") or "").startswith("Checking"),
                               t4 + 3.4, 20)
    q4 = m4 and m4.get("qid")
    t_tap = await mod.press(0.15)
    th, hide = await mod.wait_for(lambda m: m.get("type") == "assist" and m.get("state") == "hide", t_tap, 3)
    await asyncio.sleep(6)
    late = mod.box(t_tap + 0.3, q4)
    check("3. a tap while thinking cancels: box hidden, the answer never shows",
          q4 and hide and not late and not [m for _, m in mod.box(t_tap) if is_final(m)],
          f"hide after {th - t_tap:.2f}s" if th else "no hide")

    # 4. "pin that" pins the last answer (q3) with no Claude call; then the summary replaces it
    t5 = await mod.press(2.8)
    _, add = await mod.wait_for(lambda m: m.get("type") == "note" and m.get("action") == "add", t5, 15)
    _, upd = await mod.wait_for(lambda m: m.get("type") == "note" and m.get("action") == "update", t5, 25)
    check("4. 'pin that' -> note with the full answer, then a short summary",
          add and add["id"] == q3 and "smelt iron ore" in add["text"].lower() and upd and upd["id"] == q3
          and len(upd["text"]) < len(add["text"]), f"add: {add and add['text'][:50]!r} / update: {upd and upd['text']!r}")

    # 5. "got it" hides with no Claude call
    t6 = await mod.press(2.8)
    _, hid = await mod.wait_for(lambda m: m.get("type") == "assist" and m.get("state") == "hide", t6 + 2.8, 10)
    no_claude = not [m for _, m in mod.box(t6) if m.get("status", "").startswith("Checking")]
    check("5. 'got it' hides the box, no Claude call", hid and no_claude)

    # 6. "that's wrong" rates the last answer down
    t7 = await mod.press(2.8)
    _, noted = await mod.wait_for(lambda m: m.get("type") == "assist" and "marked wrong" in m.get("a", ""), t7, 12)
    await asyncio.sleep(0.5)
    ratings = [f for f in app.feedback() if f.get("type") == "rating"]
    check("6. 'that's wrong' rates the last answer -1 (feedback.jsonl)", noted and ratings
          and ratings[-1]["id"] == q3 and ratings[-1]["value"] == -1, str(ratings[-1:]))

    # 7. a typed question (the mod's text box / /moddecoder ask)
    t8 = time.time()
    await mod.send({"type": "ask", "text": "how do I make a torch"})
    _, fin8 = await mod.wait_for(is_final, t8, 20)
    check("7. typed question answered", fin8 and "make a torch" in fin8["a"])
    # The fake backend shows its last words ~50 ms before it returns; a question sent in that gap cancels this one
    # (then it isn't "answered" for 9-11). Let it finish first.
    await asyncio.sleep(0.5)

    # 8. dismiss while thinking: hidden and the answer never pops back
    t9 = time.time()
    await mod.send({"type": "ask", "text": "how do I make a lantern"})
    _, m9 = await mod.wait_for(lambda m: m.get("type") == "assist" and (m.get("status") or "").startswith("Checking"),
                               t9, 15)
    q9 = m9 and m9.get("qid")
    td = time.time()
    await mod.send({"type": "dismiss"})
    await asyncio.sleep(6)
    check("8. dismiss while thinking: hidden, and the answer never shows",
          q9 and not mod.box(td + 0.3, q9) and any(m.get("state") == "hide" for _, m in mod.box(td)))

    # 9. thumbs-up key rates the last answer (the torch one)
    await mod.send({"type": "rate", "value": 1, "source": "key"})
    await asyncio.sleep(0.5)
    r = [f for f in app.feedback() if f.get("type") == "rating"][-1]
    check("9. thumbs-up key rates the last answer +1", r["value"] == 1 and r["id"] == (fin8 and fin8.get("qid")))

    # 10. history for this world
    t10 = time.time()
    await mod.send({"type": "history_req", "rid": 7})
    _, hist = await mod.wait_for(lambda m: m.get("type") == "history" and m.get("rid") == 7, t10, 5)
    qs = [i["q"] for i in (hist or {}).get("items", [])]
    check("10. history request: this world's answers, newest first, cancelled ones left out",
          hist and hist["world"] == "server:test" and qs[0].lower().startswith("how do i make a torch")
          and any("piston" in q.lower() for q in qs) and not any("lantern" in q for q in qs)
          and any(i.get("rating") == -1 for i in hist["items"]), str(qs))
    outcomes = [f["outcome"] for f in app.feedback() if f.get("type") == "answer"]
    check("11. feedback.jsonl has every question with its outcome", sum(o.startswith("answered") for o in outcomes) >= 3
          and sum(o.startswith("cancelled") for o in outcomes) >= 2, str(outcomes))


async def scenario_timeout(mod, app):
    t = time.time()
    await mod.send({"type": "ask", "text": "why is this so slow"})
    tt, msg = await mod.wait_for(lambda m: m.get("type") == "assist" and "took too long" in m.get("a", ""), t, 20)
    statuses = [m.get("status") for _, m in mod.box(t) if m.get("status")]
    check("12. time limit (5 s): 'That took too long, ask again' after ~5 s, progress shown until then",
          tt and 4.5 <= tt - t <= 8 and statuses, f"after {tt - t:.1f}s; last status {statuses[-1:]}" if tt else "none")
    await asyncio.sleep(1)
    spoken = [l for l in app.log().splitlines() if "tts-out" in l]
    check("13. ... and it is said out loud", spoken, spoken[-1:] if spoken else "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wavs", default=str(APP.parent / "test-output" / "step3"))
    ap.add_argument("--keep", action="store_true")
    a = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="moddecoder-step3-"))
    part1(tmp)
    w = {int(p.name[1]): p for p in Path(a.wavs).glob("w[1-7]-*.wav")}
    base = {"hotkeys": [], "overlay": "", "world_ssh": "", "mod_ws": f"127.0.0.1:{WS_PORT}",
            "tools_port": TOOLS_PORT,
            "backend": "fake", "fake_delay": 4, "fake_tool": "Bash", "live_transcript": False,
            "checklist_speak": False, "time_limit": 30, "checklist_poll": 30}
    # one clip per press, in order (the tap uses one too)
    app = App(tmp, "run", base, [w[1], w[2], w[3], w[4], w[6], w[5], w[6], w[7]])
    try:
        mod = Mod(f"ws://127.0.0.1:{WS_PORT}")
        asyncio.run(mod.connect_and(lambda m: scenario(m, app)))
    finally:
        app.stop()
    app2 = App(tmp, "timeout", {**base, "time_limit": 5, "fake_delay": 20}, [w[1]])
    try:
        mod = Mod(f"ws://127.0.0.1:{WS_PORT}")
        asyncio.run(mod.connect_and(lambda m: scenario_timeout(m, app2)))
    finally:
        app2.stop()
    print(f"\n{sum(results)}/{len(results)} passed   (logs: {tmp})")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
