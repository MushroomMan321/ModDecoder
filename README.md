# ModDecoder

A voice co-pilot for modded Minecraft. Hold a key, ask a question out loud, and hear the answer in your headset.
The answer also shows up in a box on your screen.

It has two parts:

- **`app/`**: the co-pilot itself, in Python. It records your question, turns it into text on your PC
  (faster-whisper), asks Claude with a screenshot of the game, and reads the answer aloud (Edge TTS). It can also
  keep a build checklist and look up the pack's recipes.
- **`mod/`**: a client-only NeoForge mod, which is the in-game half. It connects to the app, adds a push-to-talk
  key to Minecraft's Controls menu and draws the answer box on the HUD.

Status: step 1. Tested end to end in a NeoForge dev client (26.1.2) on a local dedicated server: a real Home key press, a recorded question, whisper, Claude and the answer box on the HUD. Not yet tested inside a full modpack.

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
  - `answerSeconds`: how long an answer stays up after its last update (default 30, the same as the old overlay;
    0 = until the app hides it)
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
| `python assist.py --settings <file> --wav-in <file.wav> --tts-out <file.wav>` | The full app, but the push-to-talk key "hears" the WAV (fed in at real time) instead of the mic, and the spoken answer is written to a file instead of played. `--settings` reads a separate settings file and never writes it. |
| `python tools/make_wav.py "How do I ...?" q.wav` | Speaks a test question into a WAV with Edge TTS. |
| `python tools/e2e_drive.py --out ../test-output --size 1280x720` | Against a running dev client and app: focuses the game, holds the real Home key (SendInput), and screenshots the window at idle, Listening, Thinking, answer and after the box hides. Timings go to `e2e-events.json`. |
| `python tools/test_step3.py` | Offline checks for cancelling, progress, the time limit (a slow fake backend), pin and dismiss, history, ratings and typed questions. It runs the real `assist.py` with WAV input and a fake mod. |
| `python tools/test_step2.py` | Runs the offline checks of the mod link (state, inventory pushes, tag counts, recipes through `recipes.py`, fallbacks) against a fake mod on spare ports. |
| `python tools/rcon.py --password-file <server.properties> "give Dev minecraft:cobblestone 3"` | Sends server commands to a dev server that has RCON on 127.0.0.1, for setting up test worlds. The password is read from the file, never passed on the command line. |
| `python tools/idle.py --min 600` | Checks that nobody has used the PC for 10 minutes. `e2e_drive.py --idle-guard 600` checks this before every key it sends, and `--post-keys --printwindow` drive a game window that can't be brought to the front. |
| `python assist.py --ws-test` | Starts only the app's real WebSocket server, with no mic, Claude or overlay POST. A push-to-talk press from the mod (or `fake_mod.py`) shows listening, thinking and a canned answer. |

Dev worlds: `gradlew runServer` uses `mod/run/server`, and `gradlew runClient -PquickPlay=127.0.0.1:25565` uses
`mod/run/client` and joins that server directly. Both folders are gitignored.

## In game

**Keys.** These are under Controls > Key Binds > ModDecoder. Only push-to-talk is bound by default.

| Key | What it does |
|---|---|
| Push to talk (Home) | Hold it and ask. Pressing it again stops the current question (its voice, and its answer if it's still coming) and asks the new one. A quick tap only cancels. |
| Close the answer | Hides the answer box and stops the voice. |
| Pin the answer as a note | Pins the last answer in a corner. The app swaps in Claude's two-line version a few seconds later. |
| Open history and notes | Opens this world's last ~50 questions (Pin / Copy / Good / Wrong / Delete) and the pinned notes (Remove). |
| Type a question | Opens a text box instead of using your voice. |
| Rate the answer: good / wrong | Rates the last answer (saved in `work/feedback.jsonl`). |
| Collapse / expand the checklist | Switches between the full checklist and one line ("Piston 4/5"). |

**Commands.**
- `/moddecoder ask <question>`
- `/moddecoder history`
- `/moddecoder notes`
- `/moddecoder config`

**Spoken commands that never call Claude.**
- "got it", "close that", "thanks": hide the answer.
- "pin that": pin the last answer as a note.
- "that's wrong": rate the last answer down.

**While Claude works,** the box shows what it's doing ("Checking recipes... 12 s", "Searching the web... 20 s"). After `"time_limit"` seconds (45 by default), it says "That took too long, ask again" and restarts the Claude session.

**On screen.**
- **Answer box:** top centre by default.
- **Checklist panel:** top left by default. It shows ticks and counts ("0/4", "Steel Ingot 87/140"). Set to top right, it shares space with vanilla's toasts, which cover it. With an inventory or other container screen open, clicking its title collapses it. Clicking a step opens JEI's recipes for that item (only when JEI is installed).
- **Pinned notes:** bottom right by default. They are small and see-through, and saved per world in `config/moddecoder/notes/`.
- **Spacing:** panels that share a corner stack. All of them keep clear of the answer box, the hotbar row and the status effect icons.

**Settings.** These are under Mods > ModDecoder > Config, or `/moddecoder config`. The screen also shows whether the app is connected.
- App address, and how often to retry the connection.
- Answer box: on/off, position, width and opacity, and how long an answer stays up.
- Notes: on/off, corner and opacity.
- Checklist: on/off, corner, and collapsed or expanded.
- What the app may use: a screenshot with each question, and world state (looked-at block, nearby blocks, inventory).

**App settings** (`app/settings.json`; see `settings.example.json`):

| Setting | What it controls |
|---|---|
| `backend`, `model`, `effort` | Which Claude backend and model answer |
| `voice`, `speaker`, `mic` | The voice, and which output and input devices to use |
| `whisper_model`, `live_transcript`, `live_whisper_model` | Speech recognition |
| `hotkeys` | Global push-to-talk keys (`[]` = only the mod's key) |
| `time_limit` | Seconds before an answer is abandoned |
| `tap_seconds` | How short a press must be to only cancel |
| `history_keep` | Questions kept per world |
| `note_summary_timeout` | How long to wait for a pinned note's two-line summary |
| `overlay` | External answer box (`""` = off) |
| `mod_ws`, `tools_port` | The mod's WebSocket address and the recipes endpoint port |
| `world_ssh`, `world_rcon`, `player` | Optional server-side world data |
| `checklist_*`, `ae2_*` | Checklist polling and announcements, AE2 drive counting |
| `fake_delay`, `fake_tool` | Only for `backend: "fake"` (tests) |

**Files.** `work/history.jsonl` keeps the last 50 questions per world (keyed by the server address or world name the mod sends). `work/feedback.jsonl` records every question with its answer, timings (whisper, first text, first audio, Claude), outcome (answered / cancelled / timeout) and ratings. That is material for a future eval set.

## What the mod reads (client side only)

- **State** (`state`): the block you're looking at (id, mod, name, block state, position, custom name, and its
  items if the server synced them to your client), or the entity (type, name, health); both hands; dimension,
  biome, position, facing; game mode; the open screen (title, class, the container's own slots, furnace progress).
  It is sent just before every push-to-talk press and on request. The app gives it to Claude in place of the
  server-side `/mdlook`.
- **Inventory** (`inv`): `{id: count}` for every slot. It is pushed 250 ms after the inventory changes and once on
  connect; there is no timer. Tag counts (`#c:ingots/steel`) are answered on request (`tag_count`). After that,
  each tag is counted in every push, so checklist steps that need a tag tick off as soon as you pick the items up.
- **Recipes** (optional, needs JEI): what JEI shows for an item. That covers every category with the item as an
  output (any mod's machines), inputs with counts (a tag when JEI knows the slot's tag, else the alternatives),
  output count and crafting stations. Find-by-name works without JEI. The JEI plugin is in its own package that
  only JEI loads, so the mod works the same without JEI.

`recipes.py` asks the game through the app's local endpoint (`http://127.0.0.1:8772`, `"tools_port"`) when a mod
with JEI is connected, so Claude's allowed command stays `python ../recipes.py ...`. Without a mod, or with
`--local`, it reads the recipe export as before. Run `python tools/test_step2.py` to test all of this offline
against a fake mod.

## Protocol (WebSocket, JSON text frames)

| Direction | Message |
|---|---|
| mod → app | `{"type":"hello","mc":"26.1.2","mods":[...],"recipes":"JEI"\|null}` on connect; `{"type":"caps","recipes":...}` when that changes |
| mod → app | `{"type":"ptt","down":true\|false}`, with a `{"type":"state","reason":"ptt",...}` sent just before each press |
| mod → app | `{"type":"inv","items":{"minecraft:cobblestone":3},"tags":{"#c:ingots/iron":1}}` on change |
| app → mod | `{"type":"assist","state":"listening"\|"thinking"\|"answer"\|"hide","q":"...","a":"..."}` |
| app → mod | `{"type":"checklist","data":{...}}` (changes only; the mod ignores this for now) |
| app → mod → app | `{"type":"state_req","id":n}` → `{"type":"state","id":n,...}` |
| app → mod → app | `{"type":"recipes_req","id":n,"item":"minecraft:piston"}` → `{"type":"recipes","id":n,"recipes":[{"type","category","machines","inputs":[{"ref","count"}],"makes","also"}]}` |
| app → mod → app | `{"type":"recipes_req","id":n,"find":"piston"}` → `{"type":"recipes","id":n,"items":[{"id","name"}]}` |
| app → mod → app | `{"type":"tag_count","id":n,"tag":"#c:ingots/iron"}` → `{"type":"tag_count","id":n,"count":k}` |

When a mod connects, the app sends it the latest `assist` state if that state is still current (not a hidden
box or an old answer), along with the latest checklist. If a mod disconnects while the key is held, the app
counts that as letting go.

## License

MIT, see [LICENSE](LICENSE). Author: MushroomMan321.
