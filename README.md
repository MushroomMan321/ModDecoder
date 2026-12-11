# ModDecoder

A voice co-pilot for modded Minecraft. Hold a key, ask a question out loud, and hear the answer in your headset.
It sees what you see: the block you're looking at, what's around it, what's in your inventory and the recipes
JEI knows. It can also keep a build checklist on screen that ticks itself off as you gather the items.

> "What do I need to make a piston?"
> *Let me check the recipes. A piston takes three planks across the top, four cobblestone, one iron ingot in the
> middle and one redstone dust under it.*

ModDecoder has two parts that run on your PC:

- **The mod** (`mod/`): a NeoForge mod. It adds the push-to-talk key, draws the answer box, notes and checklist in
  game, and reads the game state and JEI recipes. Servers don't need it, unless a modpack wants the optional
  [Decoder Headset](#for-modpacks-and-servers).
- **The app** (`app/`): a small Python program. It records your question, turns it into text on your PC, asks
  Claude (or a model running on your own PC), and reads the answer aloud. The mod talks to it over a local connection (`127.0.0.1`, nothing is opened
  to the internet or your network).

**Status:** early. Tested in NeoForge dev clients and servers (JEI, REI, RRV, no viewer), and with a real
microphone in FTB Evolution 2 (467 mods). See the [roadmap](#roadmap).

## Features

**Ask anything, hands-free**
- Hold the push-to-talk key (Home by default), ask, let go. The answer is spoken in your headset and shown in a
  box at the top of the screen.
- Claude gets a screenshot of the game plus exact game data from the mod: the looked-at block or entity (and its
  state, like a lit furnace), the blocks around it, both hands, dimension, biome, position and the open screen.
- Recipe lookups come from your recipe viewer (JEI, REI or RRV), so they match your pack, including its custom
  recipes. Without one they come from the game's own recipes. See [Recipe viewers](#recipe-viewers).
- Say "look it up" or "search the web" to have it search online.
- Pack notes: put Markdown files in `app/context/` and they are sent with every question.

**Never stuck on "Thinking"**
- The box shows what it's doing and for how long: "Checking recipes... 12 s", "Searching the web... 20 s".
- Asking a new question replaces the current one. A quick tap of the key cancels.
- After 45 s (adjustable) it says "That took too long, ask again" and resets itself.

**Close it, keep it**
- Answers fade on their own after 30 s (adjustable). Press the dismiss key, or say "got it", to close one now.
- Say "pin that" (or press the pin key) to keep an answer as a small see-through note in a corner, shortened to
  two lines. Notes are saved per world.
- A history screen lists this world's last 50 questions, with buttons to pin, copy, rate or delete each one.

**Build checklists**
- "Make a checklist for building a turbine" puts the steps on screen with counts like "Steel Ingot 87/140".
- Steps that need items tick off the moment the items reach your inventory. Tags work too (`#c:ingots/steel`
  counts steel from any mod).
- "Check off step three", "hide the checklist" and "put the turbine checklist on screen" work instantly, without
  asking Claude.
- Collapse it to one line ("Piston 4/5"). With your inventory open, click a step to see its recipe in JEI.

**Your way**
- Type a question instead: the text-box key, or `/moddecoder ask <question>`.
- Rate answers good or wrong (keys, or say "that's wrong"). Ratings are saved locally for testing later versions.
- A settings screen to move, resize, fade or hide each panel, and to choose whether a screenshot or world data is
  sent with each question.

## What you need

- **Windows 10 or 11.** The app uses Windows for the game screenshot and audio devices.
- **Minecraft 26.1.2 with NeoForge** 26.1.2.126 or newer. A recipe viewer (JEI, REI or RRV) is optional but
  recommended.
- **Python 3.11 or newer** from [python.org](https://www.python.org/downloads/) (tick "Add python.exe to PATH").
- **A microphone and headphones.**
- **A Claude account**, one of:
  - **Claude Pro or Max, signed in to Claude Code** (recommended). Questions count toward your plan's usage, with
    no extra bill. This is the only mode that can look up recipes and search the web.
  - **An Anthropic API key** from the [Claude Console](https://console.anthropic.com/), billed per question. Faster
    to answer simple questions, but it can't look up recipes or search the web yet, and the voice waits for the
    whole answer.
- **Or, instead of Claude, a local model** on your own PC with [Ollama](https://ollama.com) or
  [LM Studio](https://lmstudio.ai). Free and private, but less accurate about modded content, and you need a
  graphics card with enough memory. See [Using a local model instead of Claude](#using-a-local-model-instead-of-claude).

## Setup

### 1. Sign in to Claude

**With a Claude Pro or Max plan (recommended):**

1. Install Claude Code. In PowerShell:
   ```powershell
   irm https://claude.ai/install.ps1 | iex
   ```
   (Or, if you have Node.js: `npm install -g @anthropic-ai/claude-code`. See
   [the Claude Code docs](https://docs.claude.com/en/docs/claude-code/setup) for other options.)
2. Open a new terminal and run `claude`. It opens your browser: sign in with your Claude account and approve.
3. Type `/exit` to leave. To check it worked, run:
   ```powershell
   claude -p "say hi"
   ```
   It should print a short reply. ModDecoder starts its own `claude` sessions in the background using this
   sign-in, so you don't need to keep a terminal open.

**With an API key instead:** create a key in the [Claude Console](https://console.anthropic.com/), then either
set the `ANTHROPIC_API_KEY` environment variable, or paste the key into a file named `api_key.txt` in the
`app` folder. Never share that file. It's already in `.gitignore`.

If both are set up, the API key wins. To force one, set `"backend"` in `settings.json` to `"cli"` (Claude Code)
or `"api"`. To use a model on your own PC instead, see
[Using a local model instead of Claude](#using-a-local-model-instead-of-claude).

### 2. Set up the app (the local server)

Double-click **`Start ModDecoder.bat`** in the ModDecoder folder. The first time, it:

1. finds Python 3.11 or newer (or tells you where to get it);
2. makes a private Python environment in `app\.venv` and installs the app's packages into it (a few minutes,
   once; it re-installs only when `requirements.txt` changes);
3. creates `app\settings.json` from `settings.example.json` and asks you to set `pack` (see below);
4. checks you're signed in to Claude (step 1), and lists the options if you aren't;
5. starts the app.

After that, double-clicking it just starts the app. If the app stops with an error, the window stays open so
you can read it.

**Or manually:**

```powershell
cd ModDecoder\app
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy settings.example.json settings.json
.venv\Scripts\python assist.py
```

Open `settings.json` in a text editor. The settings most people change:

| Setting | What to put |
|---|---|
| `pack` | Your pack's name and version, e.g. `"FTB Evolution 2 1.10.1 (Minecraft 26.1.2, NeoForge)"` |
| `hotkeys` | `[]` (the default here) uses only the mod's key, which works while the game is focused. `["HOME"]` also makes Home work from any window. |
| `mic`, `speaker` | Part of your mic's or headset's name. Leave `""` for the Windows defaults. |
| `voice` | Any Edge voice name, e.g. `"en-US-JennyNeural"` (the default) or `"en-US-AriaNeural"`. Avoid the `...MultilingualNeural` voices: Edge takes about 2 s longer to start each new sentence with them. |

Then start it again with `Start ModDecoder.bat` (or `.venv\Scripts\python assist.py` in `app`).

The first start downloads the speech-recognition models (a few hundred MB, once). When it's ready it prints
`ready. hold ... and ask.` Leave that window open while you play. You can minimize it.

The app listens on `127.0.0.1:8771` for the mod and `127.0.0.1:8772` for recipe lookups. Both only accept
connections from your own PC.

### 3. Install the mod

Copy `moddecoder-<version>.jar` into your instance's `mods` folder and start the game. Only your client needs it;
a server needs it too only for the [Decoder Headset](#for-modpacks-and-servers). It doesn't
matter whether you start the game or the app first: the mod connects on its own and reconnects if the app
restarts.

Check it's connected in **Mods > ModDecoder > Config** (or `/moddecoder config`). The top line shows the
connection status. If you press push-to-talk while the app isn't running, "ModDecoder: app not connected" shows
for a few seconds.

### 4. Ask

Hold **Home**, ask "what am I looking at?", and let go.

### Using a local model instead of Claude

ModDecoder can use a model that runs on your own PC, through any server that speaks the OpenAI Chat Completions
API: Ollama, LM Studio, llama.cpp's `llama-server` or vLLM. Nothing is sent to Claude then.

Be realistic about it:
- Local models know much less about modded Minecraft than Claude. Expect more wrong or vague answers about mods.
  Recipe lookups help a lot here, because the recipes come from JEI, not from the model.
- Speed depends on your graphics card. A model that doesn't fit in its memory runs partly on the CPU and gets
  very slow.
- Web search isn't available. If you say "look it up", it answers from what it knows and tells you that web search
  needs the Claude backend.

**With Ollama:**

1. Install Ollama from [ollama.com/download](https://ollama.com/download) and start it.
2. Download a model (see the table below), for example:
   ```powershell
   ollama pull bonsai-2:9b
   ```
3. Check it works: `ollama run bonsai-2:9b "say hi"`.
4. In `app/settings.json`, set:
   ```json
   "backend": "local",
   "local_url": "http://127.0.0.1:11434/v1",
   "local_model": "bonsai-2:9b"
   ```
5. Start the app (`Start ModDecoder.bat`). It loads the model when it starts and prints `local model ... ready`.

**With LM Studio:** download a model in LM Studio, then start its local server (Developer tab, port 1234). Set
`"local_url": "http://127.0.0.1:1234/v1"` and `"local_model"` to the model's name as LM Studio shows it.

**Which model.** Pick a model with both **vision** (so it can see the screenshot) and **tools** (so it can look
up recipes). These all have both, according to their pages on ollama.com (checked December 2026):

| Graphics card memory | Model | Download | Notes |
|---|---|---|---|
| About 8 GB | `bonsai-2:9b` | 3.2 GB | Leaves room for the screenshot and notes. `nemotron-3.5-bolt:e4b` (7.2-7.9 GB) is an alternative. |
| 12-16 GB | `bonsai-2:27b` | 8.3 GB | A bigger model, still with room to spare. |
| 24 GB or more | `qwen3.8:27b` or `muse-glimmer:30b` | 18 GB | Its page says muse-glimmer has "reliable tool use". |

The download size is a rough guide: the model also needs memory for the question, the screenshot and the notes.
Models with "thinking" take a little longer before the first word.

Ollama sets the model's context length itself. Its OpenAI API can't change it (see
[Ollama's docs](https://docs.ollama.com/openai)). If answers seem to ignore the game data or your notes, raise
`num_ctx` for the model as Ollama's docs describe.

**AMD graphics cards (for example the RX 9070 XT).** What the docs say, as of December 2026:
- **Ollama:** Ollama's [GPU page](https://docs.ollama.com/gpu) lists Radeon RX 7000 cards for its ROCm support on
  Windows, but not the RX 9000 series. The RX 9070 XT is only listed for Linux. The same page says Ollama also
  runs on other GPUs through Vulkan, which is on by default on Windows. So a 9070 XT should work with Ollama on
  Windows through Vulkan, but that isn't tested here.
- **AMD:** AMD's [HIP SDK for Windows](https://rocm.docs.amd.com/projects/install-on-windows/en/latest/reference/system-requirements.html)
  (7.2) does list the RX 9070 XT (gfx1201) as supported.
- **LM Studio:** LM Studio's docs say it runs models with llama.cpp, but don't say which AMD cards it supports.
  Check the GPU runtime it offers in its settings.

With 16 GB, an RX 9070 XT fits the 12-16 GB row above.

**A model on another computer.** The model doesn't have to run on the gaming PC. Any machine on your network
that serves an OpenAI-compatible API works, for example a home server or a DGX Spark running vLLM or llama.cpp.
Point `local_url` at it and set `local_api_key` if the server asks for one:

```json
"backend": "local",
"local_url": "http://my-server:8000/v1",
"local_model": "the model name the server lists at /v1/models",
"local_api_key": "",
"local_vision": false,
"local_max_tokens": 4000
```

- Set `"local_vision": false` for text-only models. The game data from the mod still goes with every question.
- Models that "think" before answering (Qwen and similar) spend part of `local_max_tokens` on that. If answers
  get cut off, raise it. The app logs "hit local_max_tokens" when that happens.
- Keep the server private (your home network or a VPN like Tailscale). Don't open it to the internet.

Tested this way with a text-only Qwen model on a DGX Spark over Tailscale: recipe lookups through the tools
worked, and a recipe answer took about 15 s.

## Using it

### Keys

These are under **Controls > Key Binds > ModDecoder**. Only push-to-talk is bound by default.

| Key | What it does |
|---|---|
| Push to talk (Home) | Hold it and ask. Pressing it again stops the current question and asks the new one. A quick tap only cancels. |
| Close the answer | Hides the answer box and stops the voice. |
| Pin the answer as a note | Pins the last answer in a corner, shortened to two lines a few seconds later. |
| Open history and notes | This world's last 50 questions (Pin / Copy / Good / Wrong / Delete) and your pinned notes (Remove). |
| Type a question | Opens a text box instead of using your voice. |
| Rate the answer: good / wrong | Rates the last answer. |
| Collapse / expand the checklist | Switches between the full checklist and one line ("Piston 4/5"). |

### Commands

- `/moddecoder ask <question>`
- `/moddecoder history`
- `/moddecoder notes`
- `/moddecoder config`

### Things you can say that never need Claude

- "got it", "close that", "thanks": hide the answer.
- "pin that": pin the last answer as a note.
- "that's wrong": rate the last answer down.
- "check off the casings", "tick off step three", "hide the checklist", "show the checklist",
  "put the turbine checklist on screen" (saved checklists live in `app/checklists/`).

### On screen

- **Answer box:** top centre.
- **Checklist:** top left. Top right works too, but vanilla's "New Recipe Unlocked" pop-ups cover it there.
- **Pinned notes:** bottom right, small and see-through.
- Panels that share a corner stack, and all of them stay clear of the answer box, hotbar and effect icons.

### Settings

**In game** (Mods > ModDecoder > Config, or `/moddecoder config`):
- App address and how often to retry the connection.
- Answer box: on/off, position, width, opacity, and how long an answer stays up.
- Notes and checklist: on/off, corner, opacity, collapsed or expanded.
- What the app may use: a screenshot with each question, and world state (looked-at block, nearby blocks,
  inventory).

**In the app** (`app/settings.json`):

| Setting | What it controls |
|---|---|
| `backend`, `model`, `effort` | Which Claude mode and model answer (`"auto"` = API key if set, else Claude Code; `"local"` = a model on your PC) |
| `local_url`, `local_model` | For `"local"`: the server's address (Ollama `http://127.0.0.1:11434/v1`, LM Studio `http://127.0.0.1:1234/v1`) and the model's name |
| `local_vision` | Send the screenshot to the local model: `true`, `false`, or `"auto"` (try it, and stop if the model refuses images) |
| `local_tools` | Let the local model look up recipes (needs a model with tool support; turned off by itself if the server refuses) |
| `local_api_key`, `local_max_tokens`, `local_timeout` | Only if your server needs a key; the longest answer; seconds the server may go quiet |
| `voice`, `speaker`, `mic` | The voice, and which output and input devices to use |
| `whisper_model`, `live_transcript`, `live_whisper_model` | Speech recognition, and showing your words while you talk |
| `hotkeys` | Push-to-talk keys that work from any window (`[]` = only the mod's key) |
| `time_limit` | Seconds before a question is abandoned (default 45) |
| `tap_seconds` | How short a press must be to only cancel |
| `history_keep` | Questions kept per world |
| `context_files` | Extra notes sent with every question (default `context/*.md`) |
| `checklist_speak` | Say "Checked off ..." when a step ticks itself |

Advanced settings for server-side world data (`world_ssh`, `world_rcon`, `player`, `ae2_*`) and the KubeJS script
in `app/kubejs/` are only needed for AE2 network details on a server you run yourself. See
[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).

## For modpacks and servers

ModDecoder adds one optional item, the **Decoder Headset**, so a modpack can make the co-pilot something you craft
or earn. By default nothing changes: everyone can ask, headset or not.

**The headset.** `moddecoder:decoder_headset`, in the Tools & Utilities creative tab. You can wear it on your head
like a helmet (it gives no armor). The recipe, a shaped crafting-table recipe, unlocks in the recipe book when you
pick up a note block:

```
 I        I = any iron ingot (#c:ingots/iron)
INI       N = note block
ICI       C = comparator
```

To change it, override `data/moddecoder/recipe/decoder_headset.json` in a datapack or with KubeJS / CraftTweaker,
like any recipe. The unlock is the advancement `data/moddecoder/advancement/recipes/tools/decoder_headset.json`.

**Requiring it.** In the server config, `config/moddecoder-server.toml`:

| Key | Default | What it does |
|---|---|---|
| `requireHeadset` | `false` | `true`: players need a Decoder Headset to ask. Without one, push-to-talk, typed questions and `/moddecoder ask` show "You need a Decoder Headset" and nothing is sent to the app. The answer box, checklist and notes keep working. |
| `headsetSlot` | `"any"` | `"any"`: anywhere in the inventory, worn included. `"head"`: it must be worn. |

**Curios.** With [Curios](https://www.curseforge.com/minecraft/mc-mods/curios) installed (15.0.0 for 26.1.2), the
headset also fits a Curios **head** slot, and a headset in any Curios slot counts as worn, for `"any"` and for
`"head"`. Items in Curios slots also count for checklists and are listed for the co-pilot. Without Curios nothing
changes.
- Curios 15 gives players no slots by itself: a slot exists only when some mod or datapack assigns it. So
  ModDecoder assigns Curios' `head` slot to players (`data/moddecoder/curios/entities/decoder_headset.json`). If
  your pack already has a head slot this adds nothing; to remove it, override that file in a datapack.
- The headset goes in the slot through the item tag `data/curios/tags/item/head.json`. To use another slot, add
  `moddecoder:decoder_headset` to that slot's tag (`curios:necklace`, `curios:charm`...) in a datapack or with
  KubeJS, and make sure players have that slot.

- **Per world:** a copy of the file in a world's `serverconfig/` folder (`saves/<world>/serverconfig/` in single
  player, `world/serverconfig/` on a server) overrides it for that world. A modpack can simply ship
  `config/moddecoder-server.toml` with its other configs.
- Changes apply while the server runs: saving the file sends the new rules to everyone online.
- The mod must be on the server for this. A server without ModDecoder never requires a headset.

**FTB Quests.** Use the headset as a normal quest item: an item task for `moddecoder:decoder_headset`, or a reward
that gives it. With `requireHeadset = true`, a quest that hands it out (or teaches the recipe) is how players
unlock the co-pilot.

**Compatibility.** Checked in NeoForge 26.1.2 dev clients and dev servers on 2026-12-11 (`app/tools/e2e_headset.py`).

| Client | Server | Expected | Checked |
|---|---|---|---|
| ModDecoder | without ModDecoder | Joins, and asking works with no headset. | In game: joins; a typed question and push-to-talk both reach the app. |
| ModDecoder | ModDecoder, `requireHeadset = false` | Asking works with no headset. | In game: typed question and push-to-talk work with an empty inventory. |
| ModDecoder | ModDecoder, `requireHeadset = true` | "You need a Decoder Headset" until you have one; with `headsetSlot = "head"`, only a worn one counts. | In game: without one, nothing reaches the app and the box says "You need a Decoder Headset"; carried works; with `"head"`, carried shows "You need to wear a Decoder Headset" and worn works. Editing the config on a running server reaches the player at once, and a world's `serverconfig/` copy overrides it. |
| ModDecoder | ModDecoder | The recipe shows in JEI, REI and RRV. | In game: JEI's recipe screen shows it, and the co-pilot's recipe lookup finds it with JEI, REI, RRV and no viewer. Not crafted by hand in a crafting table. |
| without ModDecoder | ModDecoder | Refused: the server has an item the client doesn't. | In game: refused with "The server sent registries with unknown keys: ResourceKey[minecraft:item / moddecoder:decoder_headset]". |
| ModDecoder + Curios | ModDecoder + Curios, `requireHeadset = true` | The headset in a Curios slot counts as worn; without it, refused. | In game (2026-12-11, Curios 15.0.0): no headset, refused; headset in the Curios head slot, a typed question reaches the app with `"any"` and with `"head"`; slot emptied again, refused. The app's `/state` lists it: `"curios": {"head": {"moddecoder:decoder_headset": 1}}`. |

## Recipe viewers

The mod reads recipes from the first of these it finds, and the app's window says which (`mod link: hello ...
(recipes: REI)`), as does the game log (`ModDecoder: recipe source REI`):

1. **JEI** (Just Enough Items)
2. **REI** (Roughly Enough Items)
3. **RRV** (Reliable Recipe Viewer)
4. **None:** the game's own recipes. In single player, from the world you're in. On a server, only if the server
   has ModDecoder too; it answers from its recipes.

With a viewer you get what its recipe screen shows: every mod's machines and recipe types, with ingredient counts.
Without one, crafting, smelting, blasting, smoking, campfire, stonecutting and smithing recipes come out exactly
(tags included). Other mods' recipe types are found only if they describe their result to the game, and their
inputs are then marked "partial". Operators can see what the fallback gives with `/moddecoder_recipes <item>`.

| Recipe viewer | Recipe lookups | Checked |
|---|---|---|
| JEI 29.53 | Yes, every category, tags as JEI shows them | In game (0.1.0, step 2) |
| REI 26.1.819 | Yes, every category. REI doesn't keep a slot's tag, so a slot is shown as a tag only when its items are exactly that tag's (in practice its slots come out as items: "4 minecraft:cobblestone", not the tag). On 26.1 REI makes NeoForge show an "@OnlyIn" warning screen at start; press "Proceed to main menu". | In game: piston, iron ingot (crafting, smelting), the Decoder Headset. |
| RRV 9.0.3 | Yes, through RRV's client recipe cache (it has no public lookup API, so this may break with RRV updates). Slots show their tag when RRV knows it. | In game: piston, iron ingot (crafting, smelting), the Decoder Headset, with tags. |
| EMI | No: EMI has no release for 26.1 yet. | |
| None, single player | The world's own recipes | In game: piston, iron ingot (crafting, blasting, smelting), the Decoder Headset. |
| None, server with ModDecoder | The server's recipes, over the mod's optional network messages | Server side checked on a dedicated dev server with `/moddecoder_recipes`: piston, iron ingot (crafting, smelting, blasting), stone bricks (crafting, stonecutting), netherite sword (smithing), the Decoder Headset. In game: the same three items through a client. |
| None, server without ModDecoder | None ("no recipe viewer"), as before | In game: answers "no recipe viewer (JEI, REI or RRV), and the server doesn't have ModDecoder". |

## Privacy

- Your voice is turned into text **on your PC** (faster-whisper). Audio is never uploaded.
- Each question sends the text, a screenshot of the game window and the game data listed above to Anthropic
  (Claude). You can turn the screenshot and the world data off in the settings.
- The spoken answer is made by Microsoft's Edge voice service, which receives the answer text.
- With a local model (`"backend": "local"`), the question, screenshot and game data stay on your PC. Only the
  answer text goes online, to the Edge voice service.
- History, notes and ratings stay on your PC (`app/work/`, `config/moddecoder/`).

## Troubleshooting

| Problem | Fix |
|---|---|
| `Start ModDecoder.bat` says Python wasn't found | Install Python 3.11 or newer from [python.org](https://www.python.org/downloads/) with "Add python.exe to PATH" ticked, then run it again. |
| Package install fails or the app won't start after a Python update | Delete the `app\.venv` folder and run `Start ModDecoder.bat` again. |
| "ModDecoder: app not connected" | Start the app (`Start ModDecoder.bat`) and wait for `ready.` Check `appUrl` in the mod config is `ws://127.0.0.1:8771`. |
| Nothing happens when I hold Home | Push-to-talk only works with no screen or chat open. Check the key in Controls > ModDecoder. |
| "Claude didn't answer" | Run `claude -p "say hi"` in a terminal. If that fails, run `claude` and sign in again. |
| It mishears mod names | Add the names to a file in `app/context/`, or switch `whisper_model` to a larger model (slower). |
| Recipes say "no recipe viewer" | Install JEI, REI or RRV, or put ModDecoder on the server too. API-key mode can't look up recipes yet; use Claude Code. |
| The voice starts late | The voice comes from Microsoft's online service, which is sometimes slow. The text in the box is always first. |
| "local model not reachable" | Start Ollama or LM Studio (and LM Studio's local server). Check `local_url`, and that `local_model` is downloaded: `ollama list`. |
| Local model is very slow | The model doesn't fit in your graphics card's memory. Pick a smaller one from the table above. |
| "local model rejected tools" or "rejected the screenshot" in the app window | The model can't do that. It still answers, without recipe lookups or without the screenshot. Pick a model with tools and vision for both. |
| The first local answer says "That took too long" | The model was still loading. Ask again, or raise `time_limit`. |

## Roadmap

**Done**
- [x] Step 1: the mod and app connected, push-to-talk key, answer box in game.
- [x] Step 2: reads the game itself: looked-at block, nearby blocks, inventory, JEI recipes. Works on any server
      and in single player with no server setup.
- [x] Step 3: cancel and time limit, progress in the box, pinned notes, history, checklist panel, settings
      screen, typed questions, ratings.
- [x] Local models (Ollama, LM Studio, llama.cpp, vLLM): streamed answers, screenshot, recipe lookups through
      JEI. Tested with a real text-only model (Qwen on a DGX Spark); screenshots with a vision model not yet.
- [x] 0.2.0, for modpacks: the optional Decoder Headset, its recipe and the server's `requireHeadset` rule.
      Tested on a dedicated dev server; the in-game checks are still to do (see the compatibility table).

**Next**
- [ ] Run the headset's in-game checks (`tools/e2e_headset.py`) and update the compatibility table.
- [ ] Test with a real microphone in a full modpack (FTB Evolution 2), and fix what it finds.
- [ ] Measure and cut the time from letting go to the first spoken word.
- [ ] Start the app from the game (a button in the settings screen), so you don't need a terminal.
- [ ] A first-run setup check: Claude sign-in, mic level and voice test.
- [ ] Try local models for real (an RX 9070 XT with Ollama), and tune the prompt for them.

**Planned**
- [ ] World memory: remember your bases, where machines are and what feeds what, so you can ask "where's my ME
      controller?" or "what powers the turbine?".
- [ ] Search your pack's quest book (FTB Quests), guide books and your own notes.
- [ ] Gather the likely info before asking Claude, so recipe questions answer in one pass instead of 10-30 s.
- [ ] Recipe lookup and web search in API-key mode, and streaming answers there.
- [ ] Better hearing of mod and item names, using the names of the mods you have installed.
- [ ] An installer for the app, so you don't need Python.
- [ ] Optional server add-on for details only the server knows (AE2 channels, power, offline devices).
- [ ] More Minecraft versions and loaders.

**Release**
- [x] GitHub repository (public) with tagged releases.
- [ ] CurseForge and Modrinth.

## Third-party services and licenses

- **Claude:** you use your own Claude account or API key, under Anthropic's
  [terms](https://www.anthropic.com/legal/consumer-terms) and [Usage Policy](https://www.anthropic.com/legal/aup).
- **The voice** comes from Microsoft Edge's online text-to-speech service, through
  [edge-tts](https://github.com/rany2/edge-tts), an unofficial client. The answer text is sent to Microsoft.
- **Speech recognition** uses [faster-whisper](https://github.com/SYSTRAN/faster-whisper) and OpenAI Whisper
  models converted by SYSTRAN, all MIT licensed. It runs on your PC.
- **The mod** needs [NeoForge](https://github.com/neoforged/NeoForge) (LGPL-2.1) and optionally uses
  [JEI](https://github.com/mezz/JustEnoughItems) (MIT). Neither is bundled.
- **Not affiliated:** ModDecoder is an unofficial mod. It is not an official Minecraft product and is not approved
  by or associated with Mojang or Microsoft.

Every Python package's license, with sources, is in [THIRD_PARTY.md](THIRD_PARTY.md).

## For developers

Building, the test tools and the mod-to-app protocol are in [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).

## License

MIT, see [LICENSE](LICENSE). Author: MushroomMan321.
