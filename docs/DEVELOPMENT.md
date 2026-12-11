# ModDecoder: development notes

These notes cover building, testing and how the mod and the app talk to each other. To install and use
ModDecoder, see the [README](../README.md).

## Building the mod

- Minecraft 26.1.2, NeoForge 26.1.2.126 or newer, **Java 25** (set `JAVA_HOME` to a JDK 25 before building).
  Built from the NeoForge MDK (ModDevGradle).
- `cd mod` then `gradlew build`. The jar is written to `mod/build/libs/moddecoder-<version>.jar`.
- Recipe sources: `jei` (JEI's plugin, loaded only by JEI), `rei` and `rrv` (created by `RecipeService` only when
  `ModList` has `roughlyenoughitems` or `rrv`), and `VanillaRecipes` (the RecipeManager; no viewer). Keep viewer
  classes inside their package. All of them build the same JSON through `RecipeJson`. Order: JEI, REI, RRV, then
  the integrated server (single player) or a server with ModDecoder (`moddecoder:recipes_req`/`recipes`).
- Curios: `CuriosCompat` (always loaded) calls the `curios` package only when `ModList` has `curios`. `-Pcurios`
  adds Curios 15 to dev runs. The headset's slot is the item tag `data/curios/tags/item/head.json`. Curios 15 assigns slots to players only through
  `data/<ns>/curios/entities/*.json` (or `"entities"` in a slot file): none ship with Curios, so
  `data/moddecoder/curios/entities/decoder_headset.json` gives players the `head` slot. `/curios replace` says
  "Replaced slot ..." even when the player has no such slot, so don't trust its message.
- Dev runs load one viewer: `-Pviewer=jei` (default), `rei`, `rrv` or `none` (also `-Prei`, `-Prrv`, `-PnoJei`).
  `-PquickPlayWorld=<save>` opens a single-player world from `run/client/saves`.
- Dev worlds: `gradlew runServer` uses `mod/run/server`, and `gradlew runClient -PquickPlay=127.0.0.1:25565` uses
  `mod/run/client` and joins that server directly. Both folders are gitignored.
- Compatibility runs without the mod: `gradlew runServerPlain` (`mod/run/server-plain`) and `gradlew
  runClientPlain` (`mod/run/client-plain`) start the same game with ModDecoder not loaded (`loadedMods = []`;
  JEI still is).
- Two entry points: `ModDecoder` (common: the headset item, the server config, the `moddecoder:rules` payload)
  and `ModDecoderClient` (`dist = CLIENT`: keys, HUD, screens, the app link, the payload's client handler). Keep
  client classes out of the common ones; `javap -v` on the common classes should show no `net/minecraft/client`.
- The headset textures are drawn by `mod/tools/make_headset_textures.py` and the logo by `mod/tools/make_logo.py`.

## Testing without the game or a mic

| Command | What it does |
|---|---|
| `python tools/fake_app.py` | Serves `ws://127.0.0.1:8771` and cycles the box through listening, thinking, answer and hide. Use it to test the mod in a dev client. |
| `python tools/fake_mod.py` | Connects the way the mod does, sends hello and a push-to-talk press, and prints what it receives. |
| `python assist.py --settings <file> --wav-in <file.wav> --tts-out <file.wav>` | The full app, but the push-to-talk key "hears" the WAV (fed in at real time) instead of the mic, and the spoken answer is written to a file instead of played. `--settings` reads a separate settings file and never writes it. `--shot-in <image>` uses a fixed picture as the game screenshot, so tests never capture the screen. |
| `python tools/make_wav.py "How do I ...?" q.wav` | Speaks a test question into a WAV with Edge TTS. |
| `python tools/e2e_drive.py --out ../test-output --size 1280x720` | Against a running dev client and app: focuses the game, holds the real Home key (SendInput), and screenshots the window at idle, Listening, Thinking, answer and after the box hides. Timings go to `e2e-events.json`. |
| `python tools/fake_openai.py [--reject-images] [--reject-tools]` | A stand-in OpenAI-compatible server for `"backend": "local"`. It streams answers, makes a scripted recipe tool call for "piston", writes a checklist the way weak models do, and can refuse images or tools. `GET /requests` shows what it received. |
| `python tools/test_local.py` | Offline checks for the local backend against `fake_openai.py` and a fake mod: streaming into the box, the screenshot on and off, the recipe tool loop through JEI data with progress, the fallbacks when images or tools are refused, cancel and the time limit closing the stream, the pinned-note summary and "look it up", and that no Claude session starts. |
| `python tools/test_step3.py` | Offline checks for cancelling, progress, the time limit (a slow fake backend), pin and dismiss, history, ratings and typed questions. It runs the real `assist.py` with WAV input and a fake mod. |
| `python tools/test_step2.py` | Runs the offline checks of the mod link (state, inventory pushes, tag counts, recipes through `recipes.py`, fallbacks) against a fake mod on spare ports. |
| `python tools/rcon.py --password-file <server.properties> "give Dev minecraft:cobblestone 3"` | Sends server commands to a dev server that has RCON on 127.0.0.1, for setting up test worlds. The password is read from the file, never passed on the command line. |
| `python tools/e2e_headset.py --out ../test-output/headset --wav <q.wav>` | The headset's in-game run: starts its own dev server, client and app (fake backend, ports 18871/18872, servers 25601/25602), then checks asking with and without the headset under each rule, the recipe in JEI, and joining with the mod on only one side. Idle-guarded like `e2e_drive.py`; it stops only the processes it started. |
| `python tools/e2e_viewers.py --out ../test-output/viewers` | The recipe sources in game: a dev client with REI, with RRV and with no viewer (single player, a dev server with ModDecoder, one without), the app in `--ws-test` mode on 18971/18972 and servers on 25621/25622, asking `/recipes` for a crafting and a machine item. Sends no input but opens windows, so it is idle-guarded too. |
| `python tools/idle.py --min 600` | Checks that nobody has used the PC for 10 minutes. `e2e_drive.py --idle-guard 600` checks this before every key it sends, and `--post-keys --printwindow` drive a game window that can't be brought to the front. |
| `python assist.py --ws-test` | Starts only the app's real WebSocket server, with no mic, Claude or overlay POST. A push-to-talk press from the mod (or `fake_mod.py`) shows listening, thinking and a canned answer. |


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
| mod → app | `{"type":"inv","items":{"minecraft:cobblestone":3},"tags":{"#c:ingots/iron":1},"curios":{"head":{"moddecoder:decoder_headset":1}}}` on change; `items` and `tags` include what's in Curios slots, `curios` (only with Curios) lists it by slot |
| mod → app | `{"type":"rules","server_has_mod":b,"required":b,"slot":"any"\|"head","has_headset":b}` when the server's headset rules or the player's headset change. The mod blocks questions itself; the app shows this in the tools endpoint's `/status` and `/state`. |
| app → mod | `{"type":"assist","state":"listening"\|"thinking"\|"answer"\|"hide","q":"...","a":"..."}` |
| app → mod | `{"type":"checklist","data":{...}}` (changes only, plus the current one on connect; drawn as the checklist panel) |
| app → mod → app | `{"type":"state_req","id":n}` → `{"type":"state","id":n,...}` |
| app → mod → app | `{"type":"recipes_req","id":n,"item":"minecraft:piston"}` → `{"type":"recipes","id":n,"recipes":[{"type","category","machines","inputs":[{"ref","count"}],"makes","also"}]}` |
| app → mod → app | `{"type":"recipes_req","id":n,"find":"piston"}` → `{"type":"recipes","id":n,"items":[{"id","name"}]}` |
| mod → app | `{"type":"caps","recipes":"JEI"\|"REI"\|"RRV"\|"vanilla"\|"vanilla (server)"\|null}` whenever the recipe source changes (a viewer loads, a world is joined or left) |
| app → mod → app | `{"type":"tag_count","id":n,"tag":"#c:ingots/iron"}` → `{"type":"tag_count","id":n,"count":k}` |

Server → client (Minecraft networking, not the app): `moddecoder:rules` (`requireHeadset`, `headsetSlot`), an
optional play payload sent on login and when `moddecoder-server.toml` reloads. Optional means either side may lack
it; a client that never gets it requires nothing.

When a mod connects, the app sends it the latest `assist` state if that state is still current (not a hidden
box or an old answer), along with the latest checklist. If a mod disconnects while the key is held, the app
counts that as letting go.

## Local models (`"backend": "local"`)

- `app/local_llm.py` talks to any OpenAI-compatible Chat Completions server over plain HTTP (no extra packages).
  It streams the answer (`stream: true`), collects tool calls, and can be aborted from another thread: cancel,
  a tap and the time limit shut the socket down. There is no session to restart.
- The local model gets a shorter, more explicit prompt (`local_system_prompt` in `assist.py`), the same game data,
  checklist and pack notes, and the screenshot as `image_url` data URLs when `local_vision` allows.
- Recipe lookups are function tools (`recipes_find`, `recipes_show`, `recipes_need`). They run `recipes.py`'s
  functions in the app, so they go through the mod's JEI data like Claude's `python ../recipes.py`. At most four
  rounds of tool calls, then a final answer.
- If the server answers a request with an error and the request had tools or images, the app retries once without
  them, logs it, and stops sending them for the rest of the run.
- Weaker models' output is cleaned before the box and the voice see it: `<think>` blocks, Markdown and code fences
  are removed. `checklist.split_answer` accepts the marker in any case, single quotes, trailing commas, a ```json
  fence, or a bare `{"set": ...}` object with no marker.
- Nothing calls Claude in local mode. The pinned-note summary uses the local model too.

