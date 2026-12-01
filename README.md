# ModDecoder

A voice co-pilot for modded Minecraft. Hold a key, ask a question out loud, and hear the answer in your headset.
It sees what you see: the block you're looking at, what's around it, what's in your inventory and the recipes
JEI knows. It can also keep a build checklist on screen that ticks itself off as you gather the items.

> "What do I need to make a piston?"
> *Let me check the recipes. A piston takes three planks across the top, four cobblestone, one iron ingot in the
> middle and one redstone dust under it.*

ModDecoder has two parts that run on your PC:

- **The mod** (`mod/`): a client-only NeoForge mod. It adds the push-to-talk key, draws the answer box, notes and
  checklist in game, and reads the game state and JEI recipes. Servers don't need it.
- **The app** (`app/`): a small Python program. It records your question, turns it into text on your PC, asks
  Claude, and reads the answer aloud. The mod talks to it over a local connection (`127.0.0.1`, nothing is opened
  to the internet or your network).

**Status:** early and private. Tested in a NeoForge dev client with JEI. Not yet tested with a real microphone
or inside a full modpack. See the [roadmap](#roadmap).

## Features

**Ask anything, hands-free**
- Hold the push-to-talk key (Home by default), ask, let go. The answer is spoken in your headset and shown in a
  box at the top of the screen.
- Claude gets a screenshot of the game plus exact game data from the mod: the looked-at block or entity (and its
  state, like a lit furnace), the blocks around it, both hands, dimension, biome, position and the open screen.
- Recipe lookups come from JEI, so they match your pack, including its custom recipes. Without JEI the mod still
  works, just without recipes.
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
- **Minecraft 26.1.2 with NeoForge** 26.1.2.126 or newer. JEI is optional but recommended.
- **Python 3.11 or newer** from [python.org](https://www.python.org/downloads/) (tick "Add python.exe to PATH").
- **A microphone and headphones.**
- **A Claude account**, one of:
  - **Claude Pro or Max, signed in to Claude Code** (recommended). Questions count toward your plan's usage, with
    no extra bill. This is the only mode that can look up recipes and search the web.
  - **An Anthropic API key** from the [Claude Console](https://console.anthropic.com/), billed per question. Faster
    to answer simple questions, but it can't look up recipes or search the web yet, and the voice waits for the
    whole answer.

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
or `"api"`.

### 2. Set up the app (the local server)

```powershell
cd ModDecoder\app
pip install -r requirements.txt
copy settings.example.json settings.json
```

Open `settings.json` in a text editor. The settings most people change:

| Setting | What to put |
|---|---|
| `pack` | Your pack's name and version, e.g. `"FTB Evolution 2 1.10.1 (Minecraft 26.1.2, NeoForge)"` |
| `hotkeys` | `[]` (the default here) uses only the mod's key, which works while the game is focused. `["HOME"]` also makes Home work from any window. |
| `mic`, `speaker` | Part of your mic's or headset's name. Leave `""` for the Windows defaults. |
| `voice` | Any Edge voice name, e.g. `"en-US-EmmaMultilingualNeural"` |

Then start it:

```powershell
python assist.py
```

The first start downloads the speech-recognition models (a few hundred MB, once). When it's ready it prints
`ready. hold ... and ask.` Leave that window open while you play. You can minimize it.

The app listens on `127.0.0.1:8771` for the mod and `127.0.0.1:8772` for recipe lookups. Both only accept
connections from your own PC.

### 3. Install the mod

Copy `moddecoder-<version>.jar` into your instance's `mods` folder (client only) and start the game. It doesn't
matter whether you start the game or the app first: the mod connects on its own and reconnects if the app
restarts.

Check it's connected in **Mods > ModDecoder > Config** (or `/moddecoder config`). The top line shows the
connection status. If you press push-to-talk while the app isn't running, "ModDecoder: app not connected" shows
for a few seconds.

### 4. Ask

Hold **Home**, ask "what am I looking at?", and let go.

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
| `backend`, `model`, `effort` | Which Claude mode and model answer (`"auto"` = API key if set, else Claude Code) |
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

## Privacy

- Your voice is turned into text **on your PC** (faster-whisper). Audio is never uploaded.
- Each question sends the text, a screenshot of the game window and the game data listed above to Anthropic
  (Claude). You can turn the screenshot and the world data off in the settings.
- The spoken answer is made by Microsoft's Edge voice service, which receives the answer text.
- History, notes and ratings stay on your PC (`app/work/`, `config/moddecoder/`).

## Troubleshooting

| Problem | Fix |
|---|---|
| "ModDecoder: app not connected" | Start `python assist.py` and wait for `ready.` Check `appUrl` in the mod config is `ws://127.0.0.1:8771`. |
| Nothing happens when I hold Home | Push-to-talk only works with no screen or chat open. Check the key in Controls > ModDecoder. |
| "Claude didn't answer" | Run `claude -p "say hi"` in a terminal. If that fails, run `claude` and sign in again. |
| It mishears mod names | Add the names to a file in `app/context/`, or switch `whisper_model` to a larger model (slower). |
| Recipes say "no recipe viewer" | Install JEI. API-key mode can't look up recipes yet; use Claude Code. |
| The voice starts late | The voice comes from Microsoft's online service, which is sometimes slow. The text in the box is always first. |

## Roadmap

**Done**
- [x] Step 1: the mod and app connected, push-to-talk key, answer box in game.
- [x] Step 2: reads the game itself: looked-at block, nearby blocks, inventory, JEI recipes. Works on any server
      and in single player with no server setup.
- [x] Step 3: cancel and time limit, progress in the box, pinned notes, history, checklist panel, settings
      screen, typed questions, ratings.

**Next**
- [ ] Test with a real microphone in a full modpack (FTB Evolution 2), and fix what it finds.
- [ ] Measure and cut the time from letting go to the first spoken word.
- [ ] Start the app from the game (a button in the settings screen), so you don't need a terminal.
- [ ] A first-run setup check: Claude sign-in, mic level and voice test.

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
- [ ] Private GitHub repository with tagged releases.
- [ ] Public GitHub page, then CurseForge and Modrinth.

## For developers

Building, the test tools and the mod-to-app protocol are in [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).

## License

MIT, see [LICENSE](LICENSE). Author: MushroomMan321.
