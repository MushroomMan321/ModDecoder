# Changelog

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
