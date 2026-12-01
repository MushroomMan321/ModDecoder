# ModDecoder

A voice co-pilot for modded Minecraft. Hold a key, ask a question out loud, and hear the answer in your headset.
The answer also shows up in a box on your screen.

It has two parts:

- **`app/`**: the co-pilot itself, in Python. It records your question, turns it into text on your PC
  (faster-whisper), asks Claude with a screenshot of the game, and reads the answer aloud (Edge TTS). It can also
  keep a build checklist and look up the pack's recipes.
- **`mod/`**: a client-only NeoForge mod, which is the in-game half. It connects to the app, adds a push-to-talk
  key to Minecraft's Controls menu and draws the answer box on the HUD.

Status: step 1. The mod builds, but its HUD box and keybind haven't been tested in a running game yet.

## The mod (`mod/`)

- Minecraft 26.1.2, NeoForge 26.1.2.126 or newer, Java 25. Built from the NeoForge MDK (ModDevGradle).
- Build: `cd mod` then `gradlew build`. The jar is written to `mod/build/libs/moddecoder-<version>.jar`.
- Install it in the client's `mods` folder only. Servers don't need it. It is client-only and does nothing on a
  dedicated server.
- Push-to-talk is under **Controls > Key Binds > ModDecoder** (default **Home**). It only works while no screen
  or chat is open.
- Config file: `config/moddecoder-client.toml`. You can also change it in game under Mods > ModDecoder > Config.
  - `appUrl`: where the app listens (default `ws://127.0.0.1:8771`)
  - `reconnectSeconds`: how often it retries quietly while the app isn't running (default 3)
  - `boxWidthPercent`: the widest the answer box can get, as a percentage of the screen (default 40)
- If you press the key while the app isn't connected, "ModDecoder: app not connected" shows for a few seconds.

## The app (`app/`)

```
cd app
pip install -r requirements.txt
copy settings.example.json settings.json   (then edit it)
python assist.py
```

- Claude backend: set an API key (`ANTHROPIC_API_KEY`, or `api_key.txt` next to `assist.py`). Without a key it
  uses the `claude` CLI and your Claude Code sign-in.
- Push-to-talk works two ways, and both run the same code:
  - the global Windows hotkey (`"hotkeys"`, default `HOME`)
  - the mod's keybind, sent over the WebSocket
  
  To use only the mod's key, set `"hotkeys": []`.
- The answer box goes to every connected mod (`"mod_ws"`, default `127.0.0.1:8771`). It is also POSTed to an
  external overlay at `"overlay"` if one is running there. Set `"overlay": ""` to turn that off.
- World data is optional (`"world_ssh"`, `"world_rcon"`, `"player"`). The server-side KubeJS script
  `kubejs/md_look.js` answers `/mdlook` and `/mdinv` over RCON, which gives the co-pilot exact block, AE2 and
  inventory data.
- Pack notes go in `context/*.md`. They are sent along with every question.

### Testing without the game or a mic

| Command | What it does |
|---|---|
| `python tools/fake_app.py` | Serves `ws://127.0.0.1:8771` and cycles the box through listening, thinking, answer and hide. Use it to test the mod in a dev client. |
| `python tools/fake_mod.py` | Connects the way the mod does, sends hello and a push-to-talk press, and prints what it receives. |
| `python assist.py --ws-test` | Starts only the app's real WebSocket server, with no mic, Claude or overlay POST. A push-to-talk press from the mod (or `fake_mod.py`) shows listening, thinking and a canned answer. |

## Protocol (WebSocket, JSON text frames)

| Direction | Message |
|---|---|
| mod → app | `{"type":"hello","mc":"26.1.2","mods":["Minecraft","NeoForge",...]}` on connect |
| mod → app | `{"type":"ptt","down":true}` / `{"type":"ptt","down":false}` |
| app → mod | `{"type":"assist","state":"listening"\|"thinking"\|"answer"\|"hide","q":"...","a":"..."}` |
| app → mod | `{"type":"checklist","data":{...}}` (the mod ignores this for now) |

When a mod connects, the app sends it the latest `assist` state. If a mod disconnects while the key is held, the
app counts that as letting go.

## License

MIT, see [LICENSE](LICENSE). Author: MushroomMan321.
