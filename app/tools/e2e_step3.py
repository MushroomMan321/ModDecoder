"""In-game run for the step 3 features: drives a dev client (keys posted to the game window, screenshots of that
window only) and watches the app's WebSocket. The idle guard (tools/idle.py) is checked before every input; if the
owner touches the PC, it stops sending input and exits.

  python tools/e2e_step3.py --out ../test-output/step3 --part a|b [--own-input-at <epoch>]

Part a (real app): a question; the dismiss key; a question replaced mid-thinking by another; a tap cancelling;
"pin that" -> note; the history screen; the checklist panel ticking (items given over RCON by the caller); the
settings screen (/moddecoder config typed into chat).
Part b (app with backend "fake", time_limit 5): a typed question (/moddecoder ask) hitting the time limit.
"""

import argparse
import json
import sys
import time
from pathlib import Path

import e2e_drive as d
import win32gui

WM_CHAR = 0x0102
KEYS = {"home": (0x24, 0x47, True), "end": (0x23, 0x4F, True), "pgup": (0x21, 0x49, True),
        "esc": (0x1B, 0x01, False), "t": (0x54, 0x14, False), "enter": (0x0D, 0x1C, False)}


class Run:
    def __init__(self, out, url):
        self.out = Path(out)
        self.out.mkdir(parents=True, exist_ok=True)
        self.hwnd = d.find_window()
        if not self.hwnd:
            raise SystemExit("no Minecraft window")
        self.w = d.Watcher(url)
        self.events = []
        self.t0 = time.time()

    def ev(self, name, **kw):
        self.events.append({"t": round(time.time(), 3), "event": name, **kw})
        print(f"{time.strftime('%H:%M:%S')} {name} {kw if kw else ''}", flush=True)

    def key(self, name, up_after=0.08):
        vk, scan, ext = KEYS[name]
        d.guard(name)
        d.post_key(self.hwnd, vk, scan, False, ext)
        time.sleep(up_after)
        d.post_key(self.hwnd, vk, scan, True, ext)

    def hold(self, seconds):
        vk, scan, ext = KEYS["home"]
        d.guard("Home down")
        t = time.time()
        d.post_key(self.hwnd, vk, scan, False, ext)
        time.sleep(seconds)
        d.post_key(self.hwnd, vk, scan, True, ext)  # always let go
        return t, time.time()

    def type_chat(self, text):
        self.key("t")
        time.sleep(0.6)
        for ch in text:
            d.guard("typing")
            d.user32.PostMessageW(self.hwnd, WM_CHAR, ord(ch), 1)
            time.sleep(0.02)
        time.sleep(0.2)
        self.key("enter")

    def shot(self, name):
        time.sleep(0.25)
        f = d.shot(self.hwnd, self.out / f"{name}.png")
        self.ev("screenshot", file=f)

    def box(self, pred, after, timeout):
        return self.w.wait_for(lambda m: m.get("type") == "assist" and pred(m), after, timeout)

    def save(self, name):
        (self.out / f"{name}-events.json").write_text(json.dumps(
            {"events": self.events, "messages": [{"t": round(t, 3), **m} for t, m in self.w.msgs]}, indent=1),
            encoding="utf-8")


def part_a(r):
    r.shot("a01-idle")
    # 1. a question (real Claude), answer on screen
    t_down, t_up = r.hold(3.6)
    r.ev("Q1 released", held=round(t_up - t_down, 2))
    t, m = r.box(lambda m: m.get("state") == "thinking", t_up, 10)
    r.shot("a02-q1-thinking")
    t, m = r.box(lambda m: m.get("state") == "answer", t_up, 60)
    while not r.w.quiet_since(3):
        time.sleep(0.2)
    last = [m for _, m in r.w.msgs if m.get("type") == "assist" and m.get("state") == "answer"][-1]
    r.ev("Q1 answer", after_up=round(t - t_up, 2) if t else None, a=last.get("a"))
    r.shot("a03-q1-answer")
    # 2. the dismiss key closes it
    td = time.time()
    r.key("end")
    th, _ = r.box(lambda m: m.get("state") == "hide", td, 5)
    r.ev("dismiss key", app_hide_after=round(th - td, 2) if th else None)
    r.shot("a04-after-dismiss-key")
    # 3. a question replaced mid-thinking by another
    t_down, t_up = r.hold(3.6)
    ta, ma = r.box(lambda m: m.get("state") == "thinking" and (m.get("status") or "").startswith(("Thinking", "Checking")),
                   t_up, 20)
    qa = ma and ma.get("qid")
    r.ev("QA thinking", qid=qa, q=ma and ma.get("q"), status=ma and ma.get("status"))
    r.shot("a05-qa-thinking-status")
    t_down2, t_up2 = r.hold(3.8)
    tb, mb = r.box(lambda m: m.get("state") == "thinking" and m.get("qid") not in (None, qa)
                   and (m.get("status") or "").startswith(("Thinking", "Checking")), t_up2, 20)
    r.shot("a06-qb-thinking")
    tb2, _ = r.box(lambda m: m.get("state") == "answer" and m.get("qid") == (mb or {}).get("qid"), t_up2, 60)
    while not r.w.quiet_since(3):
        time.sleep(0.2)
    late_a = [m for t, m in r.w.msgs if t > t_down2 + 0.3 and m.get("qid") == qa]
    lastb = [m for _, m in r.w.msgs if m.get("type") == "assist" and m.get("state") == "answer"][-1]
    r.ev("QB answer (QA replaced)", qa_messages_after_new_press=len(late_a), q=lastb.get("q"), a=lastb.get("a"),
         after_up=round(tb2 - t_up2, 2) if tb2 else None)
    r.shot("a07-qb-answer")
    # 4. "pin that" -> note in the corner (no Claude for the command; Claude shortens the note)
    t_down, t_up = r.hold(3.0)
    tn, note = r.w.wait_for(lambda m: m.get("type") == "note" and m.get("action") == "add", t_up, 20)
    r.ev("note added", text=note and note.get("text")[:80])
    r.shot("a08-pinned-full")
    tu, upd = r.w.wait_for(lambda m: m.get("type") == "note" and m.get("action") == "update", t_up, 30)
    r.ev("note summarised", after_up=round(tu - t_up, 2) if tu else None, text=upd and upd.get("text"))
    r.shot("a09-pinned-summary")
    # 5. a tap cancels while thinking
    t_down, t_up = r.hold(3.6)
    tc, mc = r.box(lambda m: m.get("state") == "thinking" and (m.get("status") or "").startswith(("Thinking", "Checking")),
                   t_up, 20)
    qc = mc and mc.get("qid")
    r.shot("a10-qc-thinking")
    t_tap, t_tap_up = r.hold(0.15)
    th, _ = r.box(lambda m: m.get("state") == "hide", t_tap, 5)
    r.shot("a11-after-tap")
    time.sleep(10)
    late = [m for t, m in r.w.msgs if t > t_tap_up + 0.3 and m.get("qid") == qc]
    r.ev("tap cancel", hide_after=round(th - t_tap, 2) if th else None, qc_messages_after_tap=len(late))
    r.shot("a12-10s-after-tap")
    # 6. history screen
    r.key("pgup")
    time.sleep(1.5)
    r.shot("a13-history")
    r.key("esc")
    time.sleep(0.5)


def part_a_settings(r):
    r.type_chat("/moddecoder config")
    time.sleep(1.5)
    r.shot("a20-settings")
    r.key("esc")
    time.sleep(0.6)
    r.shot("a21-settings-closed")


def part_b(r):
    t = time.time()
    r.type_chat("/moddecoder ask why is this taking so long")
    tt, m = r.box(lambda m: (m.get("status") or "").startswith("Checking"), t, 15)
    time.sleep(2.2)
    r.shot("b01-progress")
    tl, ml = r.box(lambda m: "took too long" in m.get("a", ""), t, 30)
    r.ev("time limit", after_ask=round(tl - t, 2) if tl else None, a=ml and ml.get("a"))
    r.shot("b02-too-long")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--part", required=True, choices=["a", "settings", "b"])
    ap.add_argument("--url", default="ws://127.0.0.1:8771")
    ap.add_argument("--own-input-at", type=float, default=0)
    a = ap.parse_args()
    d.GUARD.update(on=True, min_idle=600)
    if a.own_input_at:
        d._injected["last"] = a.own_input_at
    d.PRINTWINDOW["on"] = True
    # keep the display on while this runs (an idle PC turns it off, and then the game's frames aren't composed:
    # every capture is stale). Not user input: it doesn't reset the idle timer.
    import ctypes
    ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x2)
    r = Run(a.out, a.url)
    r.ev("window", title=win32gui.GetWindowText(r.hwnd), foreground=win32gui.GetWindowText(d.user32.GetForegroundWindow()))
    try:
        {"a": part_a, "settings": part_a_settings, "b": part_b}[a.part](r)
    except d.OwnerActive as e:
        r.ev("ABORTED: the owner is using the PC", before=str(e))
        r.save(f"part-{a.part}")
        sys.exit(3)
    r.save(f"part-{a.part}")


if __name__ == "__main__":
    main()
