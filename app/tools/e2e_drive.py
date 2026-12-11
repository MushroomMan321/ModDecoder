"""End-to-end test driver: presses the real push-to-talk key in a running Minecraft window and screenshots the HUD.

Needs a running client with the ModDecoder mod and a running app (assist.py, e.g. with --wav-in/--tts-out). It:
  1. finds the Minecraft window (GLFW) and brings it to the front
  2. listens to the app's WebSocket as an extra, passive client (it never sends ptt) to time each state
  3. screenshots the window's client area: idle, Listening (key held), Thinking, answer, after the box hides
  4. sends a real Home key down / up with SendInput (scan code + extended flag, as a keyboard would)
     --post-keys: when the window can't be brought to the front (e.g. a system dialog holds the foreground), posts
     WM_KEYDOWN / WM_KEYUP with the same scan code straight to the game window instead: still GLFW -> Minecraft's
     key handling -> the KeyMapping -> the mod, but not the OS input queue. --printwindow captures with PrintWindow
     (works while the window isn't in front).

  python tools/e2e_drive.py --out ../test-output --hold 3.8 [--hide-wait 32]
"""

import argparse
import ctypes
import sys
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


_injected = {"first": None, "last": None}
GUARD = {"on": False, "min_idle": 600.0}


class OwnerActive(Exception):
    pass


def guard(what):
    """Before injecting input: the owner must have been idle >= min_idle before our first injection, and there must
    be no input since our last one (our own SendInput resets the idle timer, so compare against it)."""
    if not GUARD["on"]:
        return
    from idle import idle_seconds
    idle = idle_seconds()
    last_input = time.time() - idle
    if _injected["last"] is None:
        ok = idle >= GUARD["min_idle"]
    else:
        ok = last_input <= _injected["last"] + 1.0
    print(f"{time.strftime('%H:%M:%S')} idle guard before {what}: idle {idle:.1f}s -> {'ok' if ok else 'OWNER ACTIVE'}",
          flush=True)
    if not ok:
        raise OwnerActive(what)


def key(vk, scan, up, extended):
    flags = (KEYEVENTF_KEYUP if up else 0) | (KEYEVENTF_EXTENDEDKEY if extended else 0)
    inp = INPUT(type=INPUT_KEYBOARD, u=_U(ki=KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)))
    sent = user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
    _injected["last"] = time.time()
    if sent != 1:
        raise OSError(f"SendInput failed ({ctypes.get_last_error()})")


def wake_display():
    """A zero-distance mouse move: wakes a display that went to sleep while the PC was idle (screenshots of a
    sleeping display come out white). Counts as our own input for the idle guard."""
    inp = INPUT(type=0, u=_U(mi=MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=0x0001, time=0, dwExtraInfo=0)))
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
    _injected["last"] = time.time()


# ---------- window ----------

WM_KEYDOWN, WM_KEYUP = 0x0100, 0x0101


def post_key(hwnd, vk, scan, up, extended):
    """The message a keyboard press would produce, posted to the window (no focus needed, not real input)."""
    lp = 1 | (scan << 16) | ((1 << 24) if extended else 0)
    if up:
        lp |= (1 << 30) | (1 << 31)
    if not user32.PostMessageW(hwnd, WM_KEYUP if up else WM_KEYDOWN, vk, ctypes.c_long(lp & 0xFFFFFFFF).value):
        raise OSError("PostMessage failed")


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
        guard("focus (Alt tap)")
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


PRINTWINDOW = {"on": False}


def shot(hwnd, path):
    if PRINTWINDOW["on"]:
        import win32ui
        from PIL import Image
        l, t, r, b = win32gui.GetClientRect(hwnd)
        w, h = r - l, b - t
        hdc = win32gui.GetWindowDC(hwnd)
        mfc = win32ui.CreateDCFromHandle(hdc)
        mem = mfc.CreateCompatibleDC()
        bmp = win32ui.CreateBitmap()
        bmp.CreateCompatibleBitmap(mfc, w, h)
        mem.SelectObject(bmp)
        ok = user32.PrintWindow(hwnd, mem.GetSafeHdc(), 3)  # PW_CLIENTONLY | PW_RENDERFULLCONTENT
        info = bmp.GetInfo()
        img = Image.frombuffer("RGB", (info["bmWidth"], info["bmHeight"]), bmp.GetBitmapBits(True), "raw", "BGRX", 0, 1)
        win32gui.DeleteObject(bmp.GetHandle())
        mem.DeleteDC()
        mfc.DeleteDC()
        win32gui.ReleaseDC(hwnd, hdc)
        if not ok:
            raise OSError("PrintWindow failed")
    else:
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
    if a.post_keys:
        ev("post-keys mode: no focus change; keys are posted to the game window",
           foreground=win32gui.GetWindowText(user32.GetForegroundWindow()))
    elif not focus(hwnd):
        ev("FOCUS FAILED", foreground=win32gui.GetWindowText(user32.GetForegroundWindow()))
        raise SystemExit(2)
    else:
        ev("focused")
    time.sleep(1.0)
    ev("screenshot", file=shot(hwnd, out / f"{a.prefix}1-idle.png"))

    guard("Home down")
    t_down = time.time()
    if a.post_keys:
        post_key(hwnd, VK_HOME, SC_HOME, False, True)
    else:
        key(VK_HOME, SC_HOME, False, True)
    ev("HOME down (" + ("PostMessage" if a.post_keys else "SendInput") + ")")
    t_l, m = w.wait_for(lambda m: m.get("state") == "listening", t_down, 5)
    ev("listening received" if t_l else "NO listening state", after_s=round(t_l - t_down, 2) if t_l else None)
    time.sleep(max(0.0, a.hold - 1.0 - (time.time() - t_down)))
    ev("screenshot", file=shot(hwnd, out / f"{a.prefix}2-listening.png"))
    time.sleep(max(0.0, a.hold - (time.time() - t_down)))
    if a.post_keys:  # always let go (no guard: never leave the key held)
        post_key(hwnd, VK_HOME, SC_HOME, True, True)
    else:
        key(VK_HOME, SC_HOME, True, True)
    t_up = time.time()
    ev("HOME up (" + ("PostMessage" if a.post_keys else "SendInput") + ")", held_s=round(t_up - t_down, 2))

    t_th, m = w.wait_for(lambda m: m.get("state") == "thinking", t_up, 20)
    if t_th:
        time.sleep(0.25)  # a frame or two for the HUD
        ev("thinking received", after_up_s=round(t_th - t_up, 2), q=m.get("q"))
        ev("screenshot", file=shot(hwnd, out / f"{a.prefix}3-thinking.png"))
    # the final question text arrives as a second "thinking" once whisper's full pass is done
    t_q, mq = w.wait_for(lambda m: m.get("state") == "thinking" and m.get("q") not in ("", "..."), t_up, 60)
    if t_q:
        ev("transcript (thinking q)", after_up_s=round(t_q - t_up, 2), q=mq.get("q"))
        time.sleep(0.25)
        ev("screenshot", file=shot(hwnd, out / f"{a.prefix}3b-thinking-question.png"))

    t_a, m = w.wait_for(lambda m: m.get("state") == "answer", t_up, a.answer_timeout)
    if not t_a:
        ev("NO answer within timeout")
    else:
        ev("first answer text", after_up_s=round(t_a - t_up, 2))
        while not w.quiet_since(4):  # streamed: wait until it stops growing
            time.sleep(0.25)
        t_last, last = [x for x in w.msgs if x[1].get("type") == "assist" and x[1].get("state") == "answer"][-1]
        ev("final answer", after_up_s=round(t_last - t_up, 2), q=last.get("q"), a=last.get("a"))
        ev("screenshot", file=shot(hwnd, out / f"{a.prefix}4-answer.png"))
        wait = t_last + a.hide_wait - time.time()
        ev(f"waiting {wait:.0f}s for the box to hide by itself")
        time.sleep(max(0.0, wait))
        ev("screenshot", file=shot(hwnd, out / f"{a.prefix}5-after-hide.png"))
    log["messages"] = [{"t": round(t, 3), **m} for t, m in w.msgs]
    log["t_down"], log["t_up"] = t_down, t_up
    (out / f"{a.prefix}e2e-events.json").write_text(json.dumps(log, indent=2), encoding="utf-8")
    w.ws.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="test-output")
    ap.add_argument("--url", default="ws://127.0.0.1:8771")
    ap.add_argument("--hold", type=float, default=3.8, help="seconds to hold Home")
    ap.add_argument("--answer-timeout", type=float, default=150)
    ap.add_argument("--prefix", default="", help="file name prefix for this run's screenshots and events")
    ap.add_argument("--idle-guard", type=float, default=0,
                    help="seconds the owner must have been idle; checked before every injected key (0 = off)")
    ap.add_argument("--post-keys", action="store_true", help="post key messages to the window (no focus needed)")
    ap.add_argument("--printwindow", action="store_true", help="screenshot with PrintWindow (window may be behind)")
    ap.add_argument("--own-input-at", type=float, default=0,
                    help="epoch of this test's own last injected input (from an earlier run), for the idle guard")
    ap.add_argument("--size", default="", help="resize the game's client area first, e.g. 1280x720")
    ap.add_argument("--hide-wait", type=float, default=32, help="seconds after the last answer update")
    args = ap.parse_args()
    if args.idle_guard:
        GUARD.update(on=True, min_idle=args.idle_guard)
    if args.own_input_at:
        _injected["last"] = args.own_input_at
    PRINTWINDOW["on"] = args.printwindow
    try:
        main(args)
    except OwnerActive as e:
        print(f"{time.strftime('%H:%M:%S')} ABORTED: the owner is using the PC (before {e}); no more input sent",
              flush=True)
        sys.exit(3)
