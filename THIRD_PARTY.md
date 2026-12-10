# Third-party services and licenses

ModDecoder's own code is MIT licensed (see [LICENSE](LICENSE)). It relies on the services, software and models
below, which have their own terms. ModDecoder doesn't bundle any of them: the app installs the Python packages
from PyPI, downloads the speech models from Hugging Face on first start, and you install NeoForge and JEI
yourself.

## Online services

| Service | What ModDecoder sends | Terms |
|---|---|---|
| **Anthropic Claude** (Claude Code sign-in or an API key) | Each question's text, a screenshot of the game window and the game data from the mod. Not used with `"backend": "local"`. | You use your own Claude account or API key, under Anthropic's terms: [Consumer Terms](https://www.anthropic.com/legal/consumer-terms) (Claude Pro and Max), [Commercial Terms](https://www.anthropic.com/legal/commercial-terms) (API keys) and the [Usage Policy](https://www.anthropic.com/legal/aup). |
| **Microsoft Edge text-to-speech**, through [edge-tts](https://github.com/rany2/edge-tts) | The text of each answer, to be spoken. | edge-tts (LGPLv3) is an unofficial client, not made by Microsoft. In its README's words it lets you use "Microsoft Edge's online text-to-speech service" from Python. Neither edge-tts nor ModDecoder is affiliated with Microsoft, and the service may change or stop working at any time. |

Speech recognition runs on your PC: your voice is not uploaded.

## Speech-recognition models

The app uses [faster-whisper](https://github.com/SYSTRAN/faster-whisper) (MIT) with the
[CTranslate2](https://github.com/OpenNMT/CTranslate2) engine (MIT). On first start it downloads OpenAI Whisper
models converted to CTranslate2 format by SYSTRAN, by default
[Systran/faster-whisper-small.en](https://huggingface.co/Systran/faster-whisper-small.en) and
[Systran/faster-whisper-base.en](https://huggingface.co/Systran/faster-whisper-base.en). Both model cards
declare the MIT license, and OpenAI's [Whisper README](https://github.com/openai/whisper) says "Whisper's code
and model weights are released under the MIT License."

## Python packages (`app/requirements.txt`)

Licenses as declared in each package's metadata (`pip show`), for the versions pip installed into a fresh
`app\.venv` on 2026-12-10 (Python 3.13). Newer versions can change license: `anthropic` 0.66 was MIT, 2.20 is
Apache-2.0.

| Package | Version | License (from metadata) | Used for |
|---|---|---|---|
| [anthropic](https://github.com/anthropics/anthropic-sdk-python) | 2.20.0 | Apache-2.0 | Claude API backend |
| [faster-whisper](https://github.com/SYSTRAN/faster-whisper) | 1.2.1 | MIT | speech to text |
| [sounddevice](https://github.com/spatialaudio/python-sounddevice) | 0.5.6 | MIT | microphone and audio output |
| [numpy](https://numpy.org) | 2.5.5 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | audio buffers |
| [soundfile](https://github.com/bastibe/python-soundfile) | 0.14.0 | BSD 3-Clause | decodes the voice audio |
| [edge-tts](https://github.com/rany2/edge-tts) | 7.4.2 | LGPL-3.0-only AND MIT | the voice |
| [pillow](https://python-pillow.github.io) | 13.0.0 | MIT-CMU | screenshots |
| [pywin32](https://github.com/mhammond/pywin32) | 312 | PSF | finds the Minecraft window |
| [websockets](https://github.com/python-websockets/websockets) | 17.4 | BSD-3-Clause | the link to the mod |

faster-whisper also installs, among others: ctranslate2 (MIT), av / PyAV (BSD-3-Clause), tokenizers (Apache
2.0), huggingface-hub (Apache 2.0) and onnxruntime (MIT).

## Minecraft mod dependencies

| Project | How the mod uses it | License |
|---|---|---|
| [NeoForge](https://github.com/neoforged/NeoForge) | Required mod loader; the mod is compiled against it. | LGPL-2.1 ([LICENSE.txt](https://github.com/neoforged/NeoForge/blob/1.21.x/LICENSE.txt); `license="LGPL v2.1"` in its mods.toml) |
| [JEI (Just Enough Items)](https://github.com/mezz/JustEnoughItems) | Optional. The mod compiles against JEI's API and uses it for recipe lookups when JEI is installed. Not bundled. | MIT (its repository and `license="The MIT License (MIT)"` in its mods.toml) |

## Minecraft

ModDecoder is an unofficial mod. It is not an official Minecraft product and is not approved by or associated
with Mojang or Microsoft. Minecraft is a trademark of Mojang. Using Minecraft is subject to the
[Minecraft EULA](https://www.minecraft.net/en-us/eula) and the
[Minecraft Usage Guidelines](https://www.minecraft.net/en-us/usage-guidelines). The mod's logo is original (drawn by
`mod/tools/make_logo.py`) and doesn't use Minecraft's textures.
