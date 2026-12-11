"""In-game run for the Decoder Headset (0.2.0): starts its own dev server(s), dev client(s) and app (backend "fake",
spare ports), drives the client with keys posted to its window, screenshots that window only, and checks the logs.

Only for a PC nobody is using: the idle guard (tools/idle.py, 10 min) is checked before every input, and the run
stops (and cleans up) as soon as the owner is back. Only processes this script starts are stopped.

  python tools/e2e_headset.py --out ../test-output/headset --wav <question.wav> [--phases b,c,d,e,a]

Phases (see the README's compatibility table):
  b  client with the mod -> server with the mod, requireHeadset=false: asking works without a headset
  c  requireHeadset=true: refused without one; works once given; headsetSlot=head: carried isn't enough, worn is
  d  the recipe: the inventory icon and tooltip, JEI's recipe screen (R over the item), the app's recipe lookup
  e  a client WITHOUT the mod -> server with it: expected to be refused (the message is quoted from the log)
  a  client with the mod -> server WITHOUT it: connects, asking works, no headset needed
  k  Curios (adds -Pcurios to the dev runs): requireHeadset=true; no headset -> refused; the headset in the Curios
     head slot -> asking works with headsetSlot "any" and "head"; the app's /state lists it under "curios"
"""

import argparse
import ctypes
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import win32gui
import win32process

import e2e_drive as d

HERE = Path(__file__).resolve().parent
APP = HERE.parent
MOD = APP.parent / "mod"
JAVA_HOME = r"C:\Program Files\Java\jdk-25.0.2"
APP_WS, APP_TOOLS = 18871, 18872
SERVER, SERVER_PLAIN = 25601, 25602
WM_CHAR, WM_MOUSEMOVE = 0x0102, 0x0200
KEYS = {"g": (0x47, 0x22, False), "home": (0x24, 0x47, True), "esc": (0x1B, 0x01, False), "t": (0x54, 0x14, False),
        "enter": (0x0D, 0x1C, False), "e": (0x45, 0x12, False), "r": (0x52, 0x13, False),
        "f5": (0x74, 0x3F, False), "f1": (0x70, 0x3B, False)}


def log(*a, sep=" "):
    print(time.strftime("%H:%M:%S"), *a, sep=sep, flush=True)


class Proc:
    """A gradle run or the app, with its log file. stop() kills only this process tree and the game JVM it started."""

    def __init__(self, name, args, cwd, logf, env=None):
        self.name, self.logf = name, Path(logf)
        self.t0 = time.time()
        self.p = subprocess.Popen(args, cwd=cwd, stdout=open(self.logf, "w", encoding="utf-8", errors="replace"),
                                  stderr=subprocess.STDOUT, env=env,
                                  creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
        log(f"started {name} (pid {self.p.pid}), log {self.logf.name}")

    def text(self):
        try:
            return self.logf.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    def wait_for(self, pattern, timeout, fail=None):
        end = time.time() + timeout
        while time.time() < end:
            t = self.text()
            m = re.search(pattern, t)
            if m:
                return m
            if fail and re.search(fail, t):
                return None
            if self.p.poll() is not None:
                return re.search(pattern, self.text())
            time.sleep(0.5)
        return None

    def stop(self):
        if self.p.poll() is None:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.p.pid)], capture_output=True)
        for pid in game_pids(self.name):
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True)
        log(f"stopped {self.name}")


def game_pids(run_name):
    """The game JVMs started by our gradle runs (children of the gradle daemon, not of our process). ModDevGradle
    starts them with @build/moddev/<run>RunVmArgs.txt, which names the run and this worktree."""
    if not run_name.startswith(("client", "server")):
        return []
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          "Get-CimInstance Win32_Process -Filter \"Name='java.exe'\" | "
                          "ForEach-Object { \"$($_.ProcessId)`t$($_.CommandLine)\" }"],
                         capture_output=True, text=True).stdout
    pids = []
    for line in out.splitlines():
        pid, _, cmd = line.partition("\t")
        if MOD.parent.name in cmd and f"{run_name}RunVmArgs" in cmd:
            pids.append(int(pid))
    return pids


GRADLE_EXTRA = []  # e.g. -Pcurios, for every dev run


def gradle(name, task, *extra):
    env = {**os.environ, "JAVA_HOME": JAVA_HOME}
    return Proc(name, ["cmd", "/c", str(MOD / "gradlew.bat"), task, "--console=plain", *GRADLE_EXTRA, *extra], MOD,
                MOD / "run" / f"{name}-e2e.log", env)


def window_of(pids):
    found = []

    def cb(h, _):
        if win32gui.IsWindowVisible(h) and win32gui.GetClassName(h).startswith("GLFW"):
            _, pid = win32process.GetWindowThreadProcessId(h)
            if pid in pids:
                found.append(h)
    win32gui.EnumWindows(cb, None)
    return found[0] if found else None


def rcon(port, props, *cmds):
    r = subprocess.run([sys.executable, str(HERE / "rcon.py"), "--port", str(port), "--password-file", str(props),
                        *cmds], capture_output=True, text=True, timeout=30)
    log("rcon:", r.stdout.strip().replace("\n", " | "))
    return r.stdout


class Client:
    def __init__(self, run, proc, out):
        self.run, self.proc, self.out = run, proc, Path(out)
        self.hwnd = None

    def find(self, timeout=180):
        end = time.time() + timeout
        while time.time() < end:
            pids = game_pids(self.run)
            h = window_of(pids) if pids else None
            if h:
                self.hwnd = h
                return h
            time.sleep(2)
        return None

    def key(self, name, up_after=0.08):
        vk, scan, ext = KEYS[name]
        d.guard(name)
        d.post_key(self.hwnd, vk, scan, False, ext)
        time.sleep(up_after)
        d.post_key(self.hwnd, vk, scan, True, ext)

    def hold(self, seconds):
        vk, scan, ext = KEYS["home"]
        d.guard("Home down")
        d.post_key(self.hwnd, vk, scan, False, ext)
        time.sleep(seconds)
        d.post_key(self.hwnd, vk, scan, True, ext)  # always let go

    def type_chat(self, text):
        self.key("t")
        time.sleep(0.6)
        for ch in text:
            d.guard("typing")
            d.user32.PostMessageW(self.hwnd, WM_CHAR, ord(ch), 1)
            time.sleep(0.02)
        time.sleep(0.2)
        self.key("enter")

    def mouse(self, x, y):
        d.guard("mouse move")
        d.user32.PostMessageW(self.hwnd, WM_MOUSEMOVE, 0, (int(y) << 16) | (int(x) & 0xFFFF))

    def size(self):
        l, t, r, b = win32gui.GetClientRect(self.hwnd)
        return r - l, b - t

    def shot(self, name):
        time.sleep(0.3)
        f = d.shot(self.hwnd, self.out / f"{name}.png")
        log("screenshot", f)
        return f


def app_log_since(app, mark):
    return app.text()[mark:]


def write_server_config(run_dir, require, slot):
    cfg = MOD / "run" / run_dir / "config" / "moddecoder-server.toml"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text(f'requireHeadset = {"true" if require else "false"}\nheadsetSlot = "{slot}"\n', encoding="utf-8")


def ask_and_check(c, app, question, expect_answer, label, results):
    """A typed question. expect_answer: the app gets it and the box shows the fake answer; else nothing reaches it."""
    mark = len(app.text())
    c.type_chat(f"/moddecoder ask {question}")
    time.sleep(1.2)
    c.shot(f"{label}-asked")
    end = time.time() + 12
    got = False
    while time.time() < end:
        if "Q: " + question in app_log_since(app, mark):
            got = True
            break
        time.sleep(0.5)
    if expect_answer:
        time.sleep(4)  # fake_delay 1 s + streaming
        c.shot(f"{label}-answer")
    ok = got == expect_answer
    results.append({"check": label, "ok": ok, "app_got_question": got})
    log(("PASS" if ok else "FAIL"), label, "(app got the question)" if got else "(nothing reached the app)")
    return ok


def ptt_and_check(c, app, expect_sent, label, results):
    mark = len(app.text())
    c.hold(2.0)
    time.sleep(0.3)
    c.shot(f"{label}-ptt")
    sent = "mod link: key down" in app_log_since(app, mark)
    ok = sent == expect_sent
    results.append({"check": label, "ok": ok, "app_got_key": sent})
    log(("PASS" if ok else "FAIL"), label, "(key reached the app)" if sent else "(key not sent to the app)")
    time.sleep(6)  # let the fake answer (if any) finish before the next step
    return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--wav", required=True)
    ap.add_argument("--phases", default="b,c,d,e,a")
    ap.add_argument("--min-idle", type=float, default=600)
    a = ap.parse_args()
    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    phases = a.phases.split(",")
    if "k" in phases:
        GRADLE_EXTRA.append("-Pcurios")
    d.GUARD.update(on=True, min_idle=a.min_idle)
    d.PRINTWINDOW["on"] = True
    ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x2)  # keep the display on (not input)
    d.guard("start")
    d.wake_display()
    time.sleep(3)

    results, procs = [], []
    server = None
    tmp = Path(tempfile.mkdtemp(prefix="moddecoder-headset-"))
    (tmp / "settings.json").write_text(json.dumps({
        "hotkeys": [], "overlay": "", "world_ssh": "", "mod_ws": f"127.0.0.1:{APP_WS}", "tools_port": APP_TOOLS,
        "backend": "fake", "fake_delay": 1, "live_transcript": False, "checklist_speak": False,
        "time_limit": 30}), encoding="utf-8")
    for run_dir in ("client", "client-plain"):
        cfg = MOD / "run" / run_dir / "config" / "moddecoder-client.toml"
        cfg.parent.mkdir(parents=True, exist_ok=True)
        cfg.write_text(f'appUrl = "ws://127.0.0.1:{APP_WS}"\n', encoding="utf-8")
    world_override = MOD / "run" / "server" / "world" / "serverconfig" / "moddecoder-server.toml"
    if world_override.exists():
        world_override.unlink()
    write_server_config("server", False, "any")
    props = MOD / "run" / "server" / "server.properties"
    props_plain = MOD / "run" / "server-plain" / "server.properties"

    try:
        app = Proc("app", [sys.executable, "-u", "assist.py", "--settings", str(tmp / "settings.json"), "--work",
                           str(tmp / "work"), "--wav-in", a.wav, "--tts-out", str(tmp / "speech-{n}.wav"),
                           "--shot-in", str(HERE.parent.parent / "mod" / "src" / "main" / "resources" / "logo.png")],
                   APP, out / "app.log")
        procs.append(app)
        if not app.wait_for(r"ready\. hold", 180):
            raise SystemExit("app didn't start")

        if any(p in phases for p in ("b", "c", "d", "e", "k")):
            server = gradle("server", "runServer")
            procs.append(server)
            if not server.wait_for(r"Done \(", 300, fail=r"Exception in server tick|Crash"):
                raise SystemExit("server didn't start")

        if any(p in phases for p in ("b", "c", "d", "k")):
            client = gradle("client", "runClient", f"-PquickPlay=127.0.0.1:{SERVER}")
            procs.append(client)
            c = Client("client", client, out)
            if not c.find(300):
                raise SystemExit("no client window")
            if not server.wait_for(r"Dev joined the game", 240):
                raise SystemExit("the client didn't join: " + client.text()[-2000:])
            time.sleep(8)  # chunks, JEI
            rules = app.wait_for(r"mod link: server rules: [^\n]*", 30)
            log("app:", rules.group(0) if rules else "no rules message")
            results.append({"check": "b0 rules payload arrives on login", "ok": bool(rules and "no headset" in
                                                                                         rules.group(0)),
                            "app_log": rules.group(0) if rules else None})

            if "b" in phases:
                c.shot("b0-joined")
                ask_and_check(c, app, "what am I looking at", True, "b1-no-headset-required", results)
                ptt_and_check(c, app, True, "b2-ptt-no-headset-required", results)

            if "c" in phases:
                mark = len(server.text())
                rcon(SERVER + 10, props, "clear Dev")  # the dev world keeps the inventory from earlier runs
                time.sleep(1)
                write_server_config("server", True, "any")
                ok = server.wait_for(r"server config reloaded: requireHeadset=true", 30)
                time.sleep(2)
                r = app.wait_for(r"mod link: server rules: headset required, player has none", 15)
                results.append({"check": "c0 config reload reaches the client", "ok": bool(ok and r)})
                log("PASS" if ok and r else "FAIL", "c0 config reload reaches the client")
                ask_and_check(c, app, "what is this block", False, "c1-required-no-headset", results)
                ptt_and_check(c, app, False, "c2-ptt-required-no-headset", results)
                rcon(SERVER + 10, props, "clear Dev", "give Dev moddecoder:decoder_headset")
                time.sleep(2)
                ask_and_check(c, app, "what is this block now", True, "c3-required-carried", results)
                write_server_config("server", True, "head")
                server.wait_for(r"headsetSlot=head", 30)
                time.sleep(2)
                ask_and_check(c, app, "what about now", False, "c4-head-carried-only", results)
                rcon(SERVER + 10, props, "clear Dev moddecoder:decoder_headset",
                     "item replace entity Dev armor.head with moddecoder:decoder_headset")
                time.sleep(2)
                ask_and_check(c, app, "and when worn", True, "c5-head-worn", results)
                ptt_and_check(c, app, True, "c6-ptt-head-worn", results)
                # the worn headset, from the front (F5 twice), HUD hidden
                c.key("f5")
                time.sleep(0.4)
                c.key("f5")
                time.sleep(1.5)
                c.key("f1")
                time.sleep(0.8)
                c.shot("c7-worn-front-view")
                c.key("f1")
                c.key("f5")
                time.sleep(0.5)

            if "k" in phases:
                rcon(SERVER + 10, props, "clear Dev", "curios clear Dev",
                     "item replace entity Dev armor.head with minecraft:air")
                write_server_config("server", True, "any")
                server.wait_for(r"server config reloaded: requireHeadset=true, headsetSlot=any", 30)
                time.sleep(3)
                ask_and_check(c, app, "curios test without a headset", False, "k1-curios-no-headset", results)
                mark = len(app.text())
                out_r = rcon(SERVER + 10, props, "curios replace head 0 Dev with moddecoder:decoder_headset")
                results.append({"check": "k curios replace", "rcon": out_r.strip()})
                time.sleep(3)
                ask_and_check(c, app, "curios test in the head slot", True, "k2-curios-any", results)
                write_server_config("server", True, "head")
                server.wait_for(r"server config reloaded: requireHeadset=true, headsetSlot=head", 30)
                time.sleep(3)
                ask_and_check(c, app, "curios test worn rule", True, "k3-curios-head", results)
                rules = re.findall(r"mod link: server rules: [^\n]*", app_log_since(app, mark))
                results.append({"check": "k rules lines", "lines": rules[-3:]})
                try:
                    st = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{APP_TOOLS}/state", timeout=10).read())
                except Exception as e:  # noqa: BLE001
                    st = {"error": str(e)}
                (out / "k4-state.json").write_text(json.dumps(st, indent=1), encoding="utf-8")
                ok = (st.get("curios", {}).get("head", {}).get("moddecoder:decoder_headset") == 1
                      and st.get("inventory", {}).get("moddecoder:decoder_headset") == 1)
                results.append({"check": "k4 /state lists the Curios slot", "ok": ok, "curios": st.get("curios"),
                                "inventory_headset": st.get("inventory", {}).get("moddecoder:decoder_headset")})
                log("PASS" if ok else "FAIL", "k4 /state curios:", st.get("curios"))
                # Curios' screen: its key only works while the game window is active, so bring it to the front
                # first (an Alt tap and SetForegroundWindow, idle-guarded), then press G
                focused = d.focus(c.hwnd)
                results.append({"check": "k5 window focused for the Curios key", "ok": focused})
                c.key("g")
                time.sleep(1.5)
                c.shot("k5-curios-screen")
                c.key("esc")
                time.sleep(0.5)
                rcon(SERVER + 10, props, "curios clear Dev")
                time.sleep(2)
                ask_and_check(c, app, "curios test after removing it", False, "k6-curios-removed", results)
                write_server_config("server", False, "any")
                server.wait_for(r"requireHeadset=false, headsetSlot=any", 30)

            if "d" in phases:
                write_server_config("server", False, "any")
                server.wait_for(r"requireHeadset=false, headsetSlot=any", 30)
                rcon(SERVER + 10, props, "item replace entity Dev armor.head with minecraft:air", "clear Dev",
                     "give Dev moddecoder:decoder_headset")
                time.sleep(1.5)
                c.key("e")  # inventory: the headset in hotbar slot 1, its tooltip under the mouse
                time.sleep(1.0)
                w, h = c.size()
                scale = 2
                x = w / 2 + (-88 + 8 + 8) * scale
                y = h / 2 + (-83 + 142 + 8) * scale
                c.mouse(x, y)
                time.sleep(0.8)
                c.shot("d1-inventory-tooltip")
                c.key("r")  # JEI: show recipes for the item under the mouse
                time.sleep(1.5)
                c.shot("d2-jei-recipe")
                c.key("esc")
                time.sleep(0.5)
                c.key("esc")
                try:
                    rec = json.loads(urllib.request.urlopen(
                        f"http://127.0.0.1:{APP_TOOLS}/recipes?item=moddecoder:decoder_headset", timeout=15).read())
                except Exception as e:  # noqa: BLE001
                    rec = {"error": str(e)}
                (out / "d3-recipe-lookup.json").write_text(json.dumps(rec, indent=1), encoding="utf-8")
                ok = bool(rec.get("recipes"))
                results.append({"check": "d3 JEI recipe through the app's /recipes", "ok": ok})
                log("PASS" if ok else "FAIL", "d3 recipe lookup:", json.dumps(rec)[:400])
            client.stop()
            procs.remove(client)
            time.sleep(3)

        if "e" in phases:
            plain = gradle("clientPlain", "runClientPlain", f"-PquickPlay=127.0.0.1:{SERVER}")
            procs.append(plain)
            c = Client("clientPlain", plain, out)
            if c.find(300):
                time.sleep(25)
                c.shot("e1-client-without-mod")
            lines = [ln for ln in plain.text().splitlines() if re.search(
                r"disconnect|Disconnect|unknown|missing|refus|registr", ln)][:20]
            slines = [ln for ln in server.text().splitlines() if re.search(r"lost connection|Disconnect|kick", ln,
                                                                          re.I)][-5:]
            (out / "e-log-lines.txt").write_text("client:\n" + "\n".join(lines) + "\n\nserver:\n" + "\n".join(slines),
                                                 encoding="utf-8")
            results.append({"check": "e client without the mod -> server with it", "client_lines": lines,
                            "server_lines": slines})
            log("e client lines:", *lines[:6], sep="\n  ")
            log("e server lines:", *slines, sep="\n  ")
            plain.stop()
            procs.remove(plain)

        if server is not None and server in procs:
            rcon(SERVER + 10, props, "stop")
            server.wait_for(r"BUILD", 60)
            server.stop()
            procs.remove(server)

        if "a" in phases:
            splain = gradle("serverPlain", "runServerPlain")
            procs.append(splain)
            if not splain.wait_for(r"Done \(", 300):
                raise SystemExit("plain server didn't start")
            has_mod = "moddecoder" in splain.text().split("Done (")[0]
            client = gradle("client", "runClient", f"-PquickPlay=127.0.0.1:{SERVER_PLAIN}")
            procs.append(client)
            c = Client("client", client, out)
            if not c.find(300):
                raise SystemExit("no client window")
            joined = splain.wait_for(r"Dev joined the game", 240)
            results.append({"check": "a0 client with the mod joins a server without it", "ok": bool(joined),
                            "server_lists_moddecoder": has_mod})
            log("PASS" if joined else "FAIL", "a0 joined the plain server; moddecoder in its mod list:", has_mod)
            if joined:
                time.sleep(10)
                c.shot("a1-joined-plain-server")
                ask_and_check(c, app, "what am I holding", True, "a2-plain-server-ask", results)
                ptt_and_check(c, app, True, "a3-plain-server-ptt", results)
            dl = [ln for ln in client.text().splitlines() if re.search(r"disconnect|registr|unknown|missing", ln,
                                                                      re.I)][:10]
            results.append({"check": "a client log lines", "lines": dl})
            rcon(SERVER_PLAIN + 10, props_plain, "stop")
    except d.OwnerActive as e:
        log("ABORTED: the owner is using the PC before", e)
        results.append({"aborted": str(e)})
    finally:
        for p in reversed(procs):
            p.stop()
        (out / "results.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
        log("results:", json.dumps(results, indent=1))


if __name__ == "__main__":
    main()
