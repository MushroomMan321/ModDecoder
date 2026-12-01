"""Speaks a test question into a WAV with Edge TTS (the voice library the app already uses), for assist.py --wav-in.

  python tools/make_wav.py "How do I do bee fishing?" question.wav [--voice en-US-GuyNeural] [--rate +0%]
"""

import argparse
import asyncio
import io

import edge_tts
import numpy as np
import soundfile as sf


async def synth(text, voice, rate):
    buf = io.BytesIO()
    async for chunk in edge_tts.Communicate(text, voice, rate=rate).stream():
        if chunk["type"] == "audio":
            buf.write(chunk["data"])
    return buf.getvalue()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("text")
    ap.add_argument("out")
    ap.add_argument("--voice", default="en-US-GuyNeural")
    ap.add_argument("--rate", default="+0%", help="speaking speed, e.g. +0%% (normal), -10%%")
    ap.add_argument("--pad", type=float, default=0.3, help="seconds of silence before and after")
    a = ap.parse_args()
    data, sr = sf.read(io.BytesIO(asyncio.run(synth(a.text, a.voice, a.rate))), dtype="float32")
    if data.ndim > 1:
        data = data.mean(axis=1)
    pad = np.zeros(int(sr * a.pad), dtype="float32")
    data = np.concatenate([pad, data, pad])
    sf.write(a.out, data, sr)
    print(f"{a.out}: {len(data) / sr:.2f}s at {sr} Hz")
