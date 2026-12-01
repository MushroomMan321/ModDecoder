"""End-to-end test driver: presses the real push-to-talk key in a running Minecraft window and screenshots the HUD.

Needs a running client with the ModDecoder mod and a running app (assist.py, e.g. with --wav-in/--tts-out). It:
  1. finds the Minecraft window (GLFW) and brings it to the front
  2. listens to the app's WebSocket as an extra, passive client (it never sends ptt) to time each state
  3. screenshots the window's client area: idle, Listening (key held), Thinking, answer, after the box hides
  4. sends a real Home key down / up with SendInput (scan code + extended flag, as a keyboard would)

  python tools/e2e_drive.py --out ../test-output --hold 3.8 [--hide-wait 32]
"""

import argparse
import ctypes
import json
import threading
import time
from ctypes import wintypes
from pathlib import Path

import win32gui
from PIL import ImageGrab
from websockets.sync.client import connect

ctypes.windll.shcore.SetProcessDpiAwareness(2)
user32 = ctypes.windll.user32

# ---------- SendInput ----------

INPUT_KEYBOARD, KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_SCANCODE = 1, 0x1, 0x2, 0x8
VK_HOME, SC_HOME, VK_MENU = 0x24, 0x47, 0x12


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _U(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


def key(vk, scan, up, extended):
    flags = (KEYEVENTF_KEYUP if up else 0) | (KEYEVENTF_EXTENDEDKEY if extended else 0)
    inp = INPUT(type=INPUT_KEYBOARD, u=_U(ki=KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)))
    sent = user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
    if sent != 1:
        raise OSError(f"SendInput failed ({ctypes.get_last_error()})")


# ---------- window ----------

def find_window():
    found = []

    def cb(h, _):
        if win32gui.IsWindowVisible(h) and win32gui.GetClassName(h).startswith("GLFW") \
                and "Minecraft" in win32gui.GetWindowText(h):
            found.append(h)
    win32gui.EnumWindows(cb, None)
    return found[0] if found else None


def focus(hwnd):
    if win32gui.IsIconic(hwnd):
        win32gui.ShowWindow(hwnd, 9)  # SW_RESTORE
    for _ in range(5):
        key(VK_MENU, 0, False, False)  # an Alt tap lets a background process take the foreground
        user32.SetForegroundWindow(hwnd)
        key(VK_MENU, 0, True, False)
        time.sleep(0.3)
        if user32.GetForegroundWindow() == hwnd:
            return True
    return False


def client_bbox(hwnd):
    l, t, r, b = win32gui.GetClientRect(hwnd)
    x0, y0 = win32gui.ClientToScreen(hwnd, (l, t))
    x1, y1 = win32gui.ClientToScreen(hwnd, (r, b))
    return x0, y0, x1, y1


def shot(hwnd, path):
    img = ImageGrab.grab(bbox=client_bbox(hwnd), all_screens=True)
    img.save(path)
    return str(path)


# ---------- passive WebSocket watcher ----------

class Watcher:
    def __init__(self, url):
        self.msgs = []  # (time, dict)
        self.cv = threading.Condition()
        self.ws = connect(url)
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            for raw in self.ws:
                msg = json.loads(raw)
                with self.cv:
                    self.msgs.append((time.time(), msg))
                    self.cv.notify_all()
        except Exception:
            pass

    def wait_for(self, pred, after, timeout):
        end = time.time() + timeout
        with self.cv:
            while True:
                for t, m in self.msgs:
                    if t >= after and pred(m):
                        return t, m
                left = end - time.time()
                if left <= 0:
                    return None, None
                self.cv.wait(left)

    def quiet_since(self, seconds):
        """No assist message (the answer box) for this long. Other types (checklist) don't count."""
        with self.cv:
            box = [t for t, m in self.msgs if m.get("type") == "assist"]
            return not box or time.time() - box[-1] >= seconds


def main(a):
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    log = {"events": []}

    def ev(name, **kw):
        log["events"].append({"t": round(time.time(), 3), "event": name, **kw})
        print(f"{time.strftime('%H:%M:%S')} {name} {kw if kw else ''}", flush=True)

    hwnd = find_window()
    if not hwnd:
        raise SystemExit("no Minecraft window found")
    if a.size:
        cw, ch = (int(x) for x in a.size.split("x"))
        l, t, r, b = win32gui.GetWindowRect(hwnd)
        cl, ct, cr, cb = win32gui.GetClientRect(hwnd)
        win32gui.MoveWindow(hwnd, l, t, cw + (r - l) - cr, ch + (b - t) - cb, True)  # client area = cw x ch
        time.sleep(1.5)
    ev("window", title=win32gui.GetWindowText(hwnd), bbox=client_bbox(hwnd))
    w = Watcher(a.url)
    ev("watcher connected", url=a.url)
    if not focus(hwnd):
        ev("FOCUS FAILED", foreground=win32gui.GetWindowText(user32.GetForegroundWindow()))
        raise SystemExit(2)
    ev("focused")
    time.sleep(1.0)
    ev("screenshot", file=shot(hwnd, out / "1-idle.png"))

    t_down = time.time()
    key(VK_HOME, SC_HOME, False, True)
    ev("HOME down (SendInput)")
    t_l, m = w.wait_for(lambda m: m.get("state") == "listening", t_down, 5)
    ev("listening received" if t_l else "NO listening state", after_s=round(t_l - t_down, 2) if t_l else None)
    time.sleep(max(0.0, a.hold - 1.0 - (time.time() - t_down)))
    ev("screenshot", file=shot(hwnd, out / "2-listening.png"))
    time.sleep(max(0.0, a.hold - (time.time() - t_down)))
    key(VK_HOME, SC_HOME, True, True)
    t_up = time.time()
    ev("HOME up (SendInput)", held_s=round(t_up - t_down, 2))

    t_th, m = w.wait_for(lambda m: m.get("state") == "thinking", t_up, 20)
    if t_th:
        time.sleep(0.25)  # a frame or two for the HUD
        ev("thinking received", after_up_s=round(t_th - t_up, 2), q=m.get("q"))
        ev("screenshot", file=shot(hwnd, out / "3-thinking.png"))
    # the final question text arrives as a second "thinking" once whisper's full pass is done
    t_q, mq = w.wait_for(lambda m: m.get("state") == "thinking" and m.get("q") not in ("", "..."), t_up, 60)
    if t_q:
        ev("transcript (thinking q)", after_up_s=round(t_q - t_up, 2), q=mq.get("q"))
        time.sleep(0.25)
        ev("screenshot", file=shot(hwnd, out / "3b-thinking-question.png"))

    t_a, m = w.wait_for(lambda m: m.get("state") == "answer", t_up, a.answer_timeout)
    if not t_a:
        ev("NO answer within timeout")
    else:
        ev("first answer text", after_up_s=round(t_a - t_up, 2))
        while not w.quiet_since(4):  # streamed: wait until it stops growing
            time.sleep(0.25)
        t_last, last = [x for x in w.msgs if x[1].get("type") == "assist" and x[1].get("state") == "answer"][-1]
        ev("final answer", after_up_s=round(t_last - t_up, 2), q=last.get("q"), a=last.get("a"))
        ev("screenshot", file=shot(hwnd, out / "4-answer.png"))
        wait = t_last + a.hide_wait - time.time()
        ev(f"waiting {wait:.0f}s for the box to hide by itself")
        time.sleep(max(0.0, wait))
        ev("screenshot", file=shot(hwnd, out / "5-after-hide.png"))
    log["messages"] = [{"t": round(t, 3), **m} for t, m in w.msgs]
    log["t_down"], log["t_up"] = t_down, t_up
    (out / "e2e-events.json").write_text(json.dumps(log, indent=2), encoding="utf-8")
    w.ws.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="test-output")
    ap.add_argument("--url", default="ws://127.0.0.1:8771")
    ap.add_argument("--hold", type=float, default=3.8, help="seconds to hold Home")
    ap.add_argument("--answer-timeout", type=float, default=150)
    ap.add_argument("--size", default="", help="resize the game's client area first, e.g. 1280x720")
    ap.add_argument("--hide-wait", type=float, default=32, help="seconds after the last answer update")
    main(ap.parse_args())
