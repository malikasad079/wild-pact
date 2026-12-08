"""Narration: Microsoft Edge neural voices (free) with word timings for captions.

Fallback: Kokoro (offline neural, free) when Edge refuses a cloud IP. Each line is voiced separately so the
footage cut for that line matches its exact length. Rate/pitch vary a little per video so no two sound identical.
"""
from __future__ import annotations

import asyncio
import random
from dataclasses import dataclass, field
from pathlib import Path

from src.common import duration, ffmpeg, run


@dataclass
class Line:
    text: str
    audio: Path
    dur: float
    words: list[tuple[float, float, str]] = field(default_factory=list)   # (start, end, word) seconds


def _edge(text: str, voice: str, out: Path, rate: str, pitch: str) -> list[tuple[float, float, str]]:
    import edge_tts

    async def go():
        words = []
        comm = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch, boundary="WordBoundary")
        with open(out, "wb") as f:
            async for chunk in comm.stream():
                if chunk["type"] == "audio":
                    f.write(chunk["data"])
                elif chunk["type"] == "WordBoundary":
                    s = chunk["offset"] / 1e7
                    words.append((s, s + chunk["duration"] / 1e7, chunk["text"]))
        return words

    words = asyncio.run(go())
    if out.stat().st_size < 2000:
        raise RuntimeError("edge-tts returned no audio")
    return words


def _kokoro(text: str, out: Path) -> list:
    from kokoro import KPipeline  # optional dependency
    import numpy as np
    import soundfile as sf
    pipe = KPipeline(lang_code="a")
    audio = np.concatenate([a for _, _, a in pipe(text, voice=random.choice(["am_michael", "am_adam"]), speed=1.0)])
    wav = out.with_suffix(".wav")
    sf.write(wav, audio, 24000)
    run([ffmpeg(), "-y", "-loglevel", "error", "-i", str(wav), str(out)])
    return []


def _even_words(text: str, dur: float) -> list[tuple[float, float, str]]:
    words = text.split()
    step = dur / max(1, len(words))
    return [(i * step, (i + 1) * step, w) for i, w in enumerate(words)]


def narrate(lines: list[str], voice: str, workdir: Path) -> list[Line]:
    workdir.mkdir(parents=True, exist_ok=True)
    rate = random.choice(["+4%", "+6%", "+8%", "+10%"])       # Shorts pacing: a touch faster than default
    pitch = random.choice(["-2Hz", "-1Hz", "+0Hz"])
    result: list[Line] = []
    for i, text in enumerate(lines):
        out = workdir / f"line{i:02d}.mp3"
        words: list = []
        try:
            words = _edge(text, voice, out, rate, pitch)
        except Exception as exc:  # noqa: BLE001
            print(f"[voice] edge failed ({exc}); trying kokoro")
            try:
                words = _kokoro(text, out)
            except Exception as exc2:  # noqa: BLE001
                print(f"[voice] kokoro failed ({exc2}); silent placeholder (dry run only)")
                secs = max(1.5, len(text.split()) / 2.6)
                run([ffmpeg(), "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                     "anullsrc=r=24000:cl=mono", "-t", f"{secs:.2f}", str(out)])
        d = duration(out)
        result.append(Line(text, out, d, words or _even_words(text, d)))
    return result
