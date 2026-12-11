"""In-game check of the recipe sources: for each scenario, starts its own dev client (one recipe viewer, or none),
a dev server when the scenario needs one, and a minimal app (assist.py --ws-test on spare ports), then asks the app's
recipe endpoint for a crafting item and a machine item and saves the answers. No key or mouse input is sent, but
game windows open, so it only runs when nobody has used the PC for 10 minutes (tools/idle.py), checked before each
scenario; it stops as soon as someone is back. Only processes it started are stopped.

  python tools/e2e_viewers.py --out ../test-output/viewers [--scenarios rei,rrv,none-sp,none-server,none-plain]

Scenarios:
  rei          client with REI only, single-player world
  rrv          client with RRV only, single-player world
  jei          client with JEI only, single-player world
  none-sp      no viewer, single-player world (the integrated server's recipes)
  none-server  no viewer, on the dev server with ModDecoder (the server answers over moddecoder:recipes_req)
  none-plain   no viewer, on a dev server without ModDecoder (expected: no recipes)
"""

import argparse
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = HERE.parent
MOD = APP.parent / "mod"
JAVA_HOME = r"C:\Program Files\Java\jdk-25.0.2"
APP_WS, APP_TOOLS = 18971, 18972
SERVER, SERVER_PLAIN = 25621, 25622
ITEMS = ["minecraft:piston", "minecraft:iron_ingot", "moddecoder:decoder_headset"]

sys.path.insert(0, str(HERE))
from idle import idle_seconds  # noqa: E402


class OwnerActive(Exception):
    pass


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


OWN = {"last": None}  # when we woke the display (our own input, which resets the idle timer)


def wake_display():
    """A zero-distance mouse move: wakes a display that slept while the PC was idle (screenshots come out white)."""
    import e2e_drive
    e2e_drive.wake_display()
    OWN["last"] = time.time()


def guard(what, min_idle):
    s = idle_seconds()
    ours = OWN["last"] is not None and time.time() - s <= OWN["last"] + 1.0  # no input since our wake-up
    log(f"idle guard before {what}: idle {s:.0f}s{' (since our display wake-up)' if ours else ''}")
    if s < min_idle and not ours:
        raise OwnerActive(what)


def game_pids(run_name):
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          "Get-CimInstance Win32_Process -Filter \"Name='java.exe'\" | "
                          "ForEach-Object { \"$($_.ProcessId)`t$($_.CommandLine)\" }"],
                         capture_output=True, text=True).stdout
    return [int(line.split("\t")[0]) for line in out.splitlines()
            if "ModDecoder-viewers" in line and f"{run_name}RunVmArgs" in line]


class Proc:
    def __init__(self, name, args, cwd, logf, env=None, run_name=None):
        self.name, self.logf, self.run_name = name, Path(logf), run_name
        self.p = subprocess.Popen(args, cwd=cwd, stdout=open(self.logf, "w", encoding="utf-8", errors="replace"),
                                  stderr=subprocess.STDOUT, env=env)
        log(f"started {name} (pid {self.p.pid})")

    def text(self):
        try:
            return self.logf.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    def wait_for(self, pattern, timeout):
        end = time.time() + timeout
        while time.time() < end:
            m = re.search(pattern, self.text())
            if m:
                return m
            if self.p.poll() is not None:
                return re.search(pattern, self.text())
            time.sleep(1)
        return None

    def stop(self):
        if self.p.poll() is None:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.p.pid)], capture_output=True)
        if self.run_name:
            for pid in game_pids(self.run_name):
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True)
        log(f"stopped {self.name}")


def gradle(name, task, out, *extra, run_name=None):
    env = {**os.environ, "JAVA_HOME": JAVA_HOME}
    return Proc(name, ["cmd", "/c", str(MOD / "gradlew.bat"), task, "--console=plain", *extra], MOD, out / f"{name}.log", env,
                run_name)


def rcon(port, props, *cmds):
    return subprocess.run([sys.executable, str(HERE / "rcon.py"), "--port", str(port), "--password-file",
                           str(props), *cmds], capture_output=True, text=True, timeout=30).stdout


def get(path):
    try:
        return json.loads(urllib.request.urlopen(f"http://127.0.0.1:{APP_TOOLS}{path}", timeout=20).read())
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)}


def summary(reply):
    if reply.get("error"):
        return f"error: {reply['error']}"
    lines = [f"source {reply.get('source')}, {len(reply.get('recipes') or [])} recipes"]
    for r in (reply.get("recipes") or [])[:4]:
        ins = ", ".join(f"{i['count']} {i['ref']}" for i in r.get("inputs") or [])
        lines.append(f"  {r.get('type')} | {r.get('category')} | machines {r.get('machines')} | makes "
                     f"{r.get('makes')} | {ins}{' | partial' if r.get('partial') else ''}")
    return "\n".join(lines)


def shot(out, name, run_name):
    """PrintWindow capture of our client's window only."""
    try:
        import win32gui
        import win32process
        import e2e_drive as d
        pids = game_pids(run_name)
        found = []

        def cb(h, _):
            if win32gui.IsWindowVisible(h) and win32gui.GetClassName(h).startswith("GLFW"):
                if win32process.GetWindowThreadProcessId(h)[1] in pids:
                    found.append(h)
        win32gui.EnumWindows(cb, None)
        if found:
            d.PRINTWINDOW["on"] = True
            d.shot(found[0], out / f"{name}.png")
    except Exception as e:  # noqa: BLE001
        log("screenshot failed:", e)


def client_hwnd(run_name):
    import win32gui
    import win32process
    pids = game_pids(run_name)
    found = []

    def cb(h, _):
        if win32gui.IsWindowVisible(h) and win32gui.GetClassName(h).startswith("GLFW"):
            if win32process.GetWindowThreadProcessId(h)[1] in pids:
                found.append(h)
    win32gui.EnumWindows(cb, None)
    return found[0] if found else None


def click(hwnd, fx, fy):
    """A left click posted to the window at (fx, fy) of its client area (no focus needed, not real input)."""
    import win32gui
    _, _, w, h = win32gui.GetClientRect(hwnd)
    x, y = int(w * fx), int(h * fy)
    lp = (y << 16) | (x & 0xFFFF)
    user = ctypes.windll.user32
    user.PostMessageW(hwnd, 0x0200, 0, lp)  # WM_MOUSEMOVE
    time.sleep(0.2)
    user.PostMessageW(hwnd, 0x0201, 1, lp)  # WM_LBUTTONDOWN
    time.sleep(0.1)
    user.PostMessageW(hwnd, 0x0202, 0, lp)  # WM_LBUTTONUP


def proceed_past_load_warnings(client, run_name):
    """REI on 26.1 triggers NeoForge's "@OnlyIn" load warning screen, which stops quick play until someone presses
    "Proceed to main menu" (bottom left button). Real players see it too."""
    if not client.wait_for(r"OnlyInWarningsHandler", 120):
        return
    for _ in range(60):
        h = client_hwnd(run_name)
        if h:
            break
        time.sleep(1)
    time.sleep(20)  # the screen shows after loading finishes
    if h:
        log("load warning screen: pressing Proceed to main menu")
        click(h, 0.30, 0.94)


def scenario(name, out, props, props_plain, min_idle, results):
    viewer = {"rei": "rei", "rrv": "rrv", "jei": "jei"}.get(name, "none")
    guard(name, min_idle)
    procs = []
    try:
        server = None
        quick = ["-PquickPlayWorld=viewers"]
        if name == "none-server":
            server = gradle("server", "runServer", out, run_name="server")
            procs.append(server)
            if not server.wait_for(r"Done \(", 300):
                raise RuntimeError("server didn't start")
            quick = [f"-PquickPlay=127.0.0.1:{SERVER}"]
        elif name == "none-plain":
            server = gradle("serverPlain", "runServerPlain", out, run_name="serverPlain")
            procs.append(server)
            if not server.wait_for(r"Done \(", 300):
                raise RuntimeError("plain server didn't start")
            quick = [f"-PquickPlay=127.0.0.1:{SERVER_PLAIN}"]
        guard(f"{name}: client launch", min_idle)
        client = gradle(f"client-{name}", "runClient", out, f"-Pviewer={viewer}", *quick, run_name="client")
        procs.append(client)
        if viewer == "rei":
            proceed_past_load_warnings(client, "client")
        if server is None and not client.wait_for(r"joined the game", 420):
            log(f"{name}: the single-player world never loaded")
        # on a server without ModDecoder and no viewer the source stays "none": don't wait the full 7 minutes for it
        src = client.wait_for(r"ModDecoder: recipe source (?!none)[^\r\n]*", 90 if name == "none-plain" else 420)
        time.sleep(15)  # the viewer's index, and the app link
        r = {"scenario": name, "viewer": viewer, "source_log": src.group(0) if src else None,
             "status": get("/status")}
        for item in ITEMS:
            r[item] = get(f"/recipes?item={item}")
            log(f"{name} {item}:\n{summary(r[item])}")
        r["log_lines"] = [ln for ln in client.text().splitlines() if "ModDecoder: recipe source" in ln
                          or "can't use" in ln][:6]
        shot(out, f"{name}-client", "client")
        results.append(r)
        (out / f"{name}.json").write_text(json.dumps(r, indent=1), encoding="utf-8")
    finally:
        for p in reversed(procs):
            if p.name.startswith("server") or p.name == "serverPlain":
                rcon(SERVER + 10 if p.name == "server" else SERVER_PLAIN + 10,
                     props if p.name == "server" else props_plain, "stop")
                p.wait_for("BUILD", 60)
            p.stop()
        time.sleep(3)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--scenarios", default="rei,rrv,none-sp,none-server,none-plain")
    ap.add_argument("--min-idle", type=float, default=600)
    a = ap.parse_args()
    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x2)  # keep the display on (not input)
    guard("start", a.min_idle)
    wake_display()
    time.sleep(3)
    props = MOD / "run" / "server" / "server.properties"
    props_plain = MOD / "run" / "server-plain" / "server.properties"
    # the client's single-player world: a copy of the dev server's world (made by a server run beforehand)
    saves = MOD / "run" / "client" / "saves" / "viewers"
    if not saves.exists() and (MOD / "run" / "server" / "world").exists():
        shutil.copytree(MOD / "run" / "server" / "world", saves,
                        ignore=shutil.ignore_patterns("session.lock", "serverconfig"))
    cfg = MOD / "run" / "client" / "config" / "moddecoder-client.toml"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text(f'appUrl = "ws://127.0.0.1:{APP_WS}"\n', encoding="utf-8")
    tmp = Path(tempfile.mkdtemp(prefix="moddecoder-viewers-"))
    (tmp / "settings.json").write_text(json.dumps({"hotkeys": [], "overlay": "", "world_ssh": "",
                                                   "mod_ws": f"127.0.0.1:{APP_WS}", "tools_port": APP_TOOLS}),
                                       encoding="utf-8")
    results = []
    app = Proc("app", [sys.executable, "-u", "assist.py", "--ws-test", "--settings", str(tmp / "settings.json"),
                       "--work", str(tmp / "work")], APP, out / "app.log")
    try:
        time.sleep(3)
        for name in a.scenarios.split(","):
            try:
                scenario(name, out, props, props_plain, a.min_idle, results)
            except OwnerActive as e:
                log("STOPPED: someone is using the PC, before", e)
                results.append({"aborted_before": str(e)})
                break
            except Exception as e:  # noqa: BLE001
                log(f"{name} failed:", e)
                results.append({"scenario": name, "failed": str(e)})
    finally:
        app.stop()
        (out / "results.json").write_text(json.dumps(results, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
