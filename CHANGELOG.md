# Changelog

## 0.2.0 (unreleased)

For modpacks and servers: an optional, craftable **Decoder Headset**.

- New item `moddecoder:decoder_headset`: wearable on the head, in the Tools & Utilities creative tab. Recipe
  (iron ingots, a note block, a comparator) in `data/moddecoder/recipe/decoder_headset.json`, unlocked in the
  recipe book when you pick up a note block.
- New server config `moddecoder-server.toml`: `requireHeadset` (default `false`) and `headsetSlot` (`"any"` or
  `"head"`). With `requireHeadset = true`, push-to-talk, typed questions and `/moddecoder ask` show "You need a
  Decoder Headset" instead of asking. Checklists, inventory tracking and the answer box keep working.
- The server tells clients its rules with an optional `moddecoder:rules` payload, on login and when the config
  changes. On servers without ModDecoder nothing is required, as before.
- The mod now loads on both sides (the headset, its recipe and the config live on the server). The keys, HUD and
  app link are still client only.
- The app shows the server's headset rules in the tools endpoint's `/status` and `/state`.
- Recipe lookups work with REI and RRV as well as JEI (in that order when several are installed), and without
  any viewer: in single player from the world's own recipes, and on a server that has ModDecoder from the
  server's recipes (optional `moddecoder:recipes_req` / `moddecoder:recipes` messages). Vanilla recipe types come
  out exactly; other mods' types, when found, are marked "partial". EMI has no 26.1 release yet.
- New operator command `/moddecoder_recipes <item>`: what the no-viewer fallback gives for an item.
- Server recipe lookups are limited per player (a burst of 60, then 20 a second), so a client can't lag the server.
- Recipe lookups wait until a world is loaded (on the title screen they used to fail).
- Curios (optional): the Decoder Headset fits Curios' head slot (item tag `curios:head`, retag it for another
  slot), and a headset in any Curios slot counts as worn for `requireHeadset`. ModDecoder gives players Curios'
  `head` slot (Curios 15 assigns no slots by itself). Items in Curios slots count in the
  inventory the app sees (checklists, tag counts) and are listed by slot (`"curios"` in the inventory push, and in
  the app's `/state`).
- The inventory sent to the app is no longer cut at 27 different items.

App:
- When the mic hears nothing, the answer box says so ("Your mic is silent..." or "Didn't catch any words...")
  instead of vanishing, and the log names the mic in use and the others at start.
- "Save that as a note" in any wording pins a note (the model writes `@@CHECKLIST {"note": "..."}`).
- The voice starts about 2 s sooner: the default Edge voice is now `en-US-JennyNeural` ("Multilingual" voices take
  about 2 s longer per new sentence; the app logs a hint if you use one), and letting go of the key no longer
  waits for the live transcript.

## 0.1.0 (unreleased)

First version. Minecraft 26.1.2, NeoForge 26.1.2.126 or newer, client only. JEI optional.

**Mod**
- Push-to-talk key (Home by default) that connects to the ModDecoder app on this PC and reconnects on its own.
- Answer box on the HUD, with progress ("Checking recipes... 12 s"), auto-hide and a close key.
- Sends the app the game state: looked-at block or entity, nearby blocks, both hands, dimension, biome,
  position, open screen, game mode and inventory (with tag counts).
- JEI recipe lookups through an optional JEI plugin. Works without JEI, just without recipes.
- Pinned notes (saved per world), a build checklist panel that ticks itself off from your inventory, and a
  history screen.
- Keys to close, pin, rate, type a question and collapse the checklist. `/moddecoder ask|history|notes|config`.
- Settings screen for panel position, size, opacity, and whether a screenshot or world data is sent.

**App**
- Speech to text on your PC (faster-whisper), answers from Claude (Claude Code sign-in or an API key) or a local
  model (any OpenAI-compatible server), spoken with the Edge voice.
- A new question cancels the current one, a quick tap cancels, and a time limit (45 s) resets a stuck question.
- Things you can say without asking Claude: "got it", "pin that", "that's wrong", checklist commands.
- History and ratings saved per world.
- `Start ModDecoder.bat` sets up and starts the app on Windows.
