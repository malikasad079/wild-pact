"""Narration: Microsoft Edge neural voices (free) with word timings for captions.

Last resort: Kokoro (offline neural, free, only if installed) for a whole video. Each line is voiced separately so the
footage cut for that line matches its exact length.

One deep, calm, confident male narrator for every video: the first entry of "voices" in config/channel.json. The other
entries are backups that sound alike; "voicePitch" lowers each one to the same depth.
"""
from __future__ import annotations

import asyncio
import json
import random
import re
import wave
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from src.common import CONFIG, duration, ffmpeg, run

LEVEL = 0.1                  # loudness of the speech in every line (-20 dBFS), so no line jumps out or drops
KOKORO = "kokoro"            # the offline voice, used for a whole video or not at all


@dataclass
class Line:
    text: str
    audio: Path
    dur: float
    words: list[tuple[float, float, str]] = field(default_factory=list)   # (start, end, word) seconds


def _letters(text: str) -> str:
    return re.sub(r"\W+", "", text).lower()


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
    got, want = _letters("".join(w for _, _, w in words)), _letters(text)
    if words and ((len(got) < 0.9 * len(want) and got[-3:] != want[-3:]) or duration(out) < words[-1][1] - 0.1):
        raise RuntimeError("edge-tts stopped in the middle of the line")
    return words


def _edge_retry(text: str, voice: str, out: Path, rate: str, pitch: str, patient: bool = False) -> list:
    """Edge sometimes drops one request (close code 1006). Retry with back-off before giving up on the line,
    so one hiccup no longer leaves seconds of silence that the quality check rejects."""
    import time
    last: Exception | None = None
    for wait in (0, 3, 8, 20, *((40, 60) if patient else ())):     # one lost line would waste a long render
        time.sleep(wait)
        try:
            return _edge(text, voice, out, rate, pitch)
        except Exception as exc:  # noqa: BLE001
            last = exc
            print(f"[voice] edge retry after: {str(exc)[:120]}")
    raise last or RuntimeError("edge failed")


def _kokoro(text: str, out: Path) -> list:
    from kokoro import KPipeline  # optional dependency
    import soundfile as sf
    pipe = KPipeline(lang_code="a")
    audio = np.concatenate([a for _, _, a in pipe(text, voice="am_onyx", speed=1.0)])
    wav = out.with_suffix(".wav")
    sf.write(wav, audio, 24000)
    run([ffmpeg(), "-y", "-loglevel", "error", "-i", str(wav), str(out)])
    return []


def _tts_text(text: str) -> str:
    """Ellipses and dashes make Edge pause for up to a second; on Shorts that reads as dead air."""
    text = re.sub(r"\s*(\.\.\.|\u2026|\u2014|\u2013|\s-\s)\s*", ", ", text)
    return re.sub(r",\s*,", ",", text).strip(" ,")


RATE = 48000
FRAME = RATE // 100          # 10 ms


def _read(path: Path) -> np.ndarray:
    import subprocess
    r = subprocess.run([ffmpeg(), "-loglevel", "error", "-i", str(path), "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-"],
                       capture_output=True, check=True)
    return np.frombuffer(r.stdout, np.float32)


def _write(path: Path, x: np.ndarray) -> None:
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())


def _quiet(x: np.ndarray, shortest: float) -> tuple[list[tuple[int, int]], np.ndarray]:
    """Pauses of at least `shortest` seconds as (first, last+1) 10 ms frames, and the loudness of every frame in dB.
    Judged by loudness against the speech itself, and a breath or a click does not split a pause in two."""
    n = len(x) // FRAME
    db = 20 * np.log10(np.sqrt((x[:n * FRAME].reshape(n, FRAME) ** 2).mean(1)) + 1e-7)
    if not n:
        return [], db
    limit = np.percentile(db, 95) - 30
    runs: list[list[int]] = []
    for i in np.flatnonzero(db < limit):
        if runs and i - runs[-1][1] <= 5 and (db[runs[-1][1]:i] < limit + 8).all():
            runs[-1][1] = int(i) + 1
        else:
            runs.append([int(i), int(i) + 1])
    return [(a, b) for a, b in runs if (b - a) / 100 >= shortest], db


def pauses(path: Path, longer_than: float) -> list[tuple[float, float]]:
    """(start, length) in seconds of every hole in a narration, for the check before upload."""
    return [(a / 100, (b - a) / 100) for a, b in _quiet(_read(path), longer_than)[0]]


def _smooth(path: Path, words: list, keep: float = 0.24, lead: float = 0.06, tail: float = 0.12) -> tuple[Path, list]:
    """One clean take per line: silence before and after the words trimmed, long pauses shortened to `keep` s with a
    soft join (no click), every line at the same loudness, faded edges. Word timings are shifted to match."""
    x = _read(path)
    quiet, db = _quiet(x, 0.02)
    n = len(db)
    speech = np.ones(n, bool)
    for a, b in quiet:
        speech[a:b] = False
    if speech.sum() < 5:
        raise RuntimeError("the voice returned silence")
    first, last = int(np.flatnonzero(speech)[0]), int(np.flatnonzero(speech)[-1]) + 1
    start, end = max(0, first - round(lead * 100)), min(n, last + round(tail * 100))
    half = round(keep * 50)
    cuts = [(a + half, b - half) for a, b in quiet if a > first and b < last and b - a > 2 * half + 5]
    fade = round(0.008 * RATE)
    ramp = np.linspace(0, 1, fade, dtype=np.float32)
    out, t = None, start
    for a, b in [*cuts, (end, end)]:
        piece = x[t * FRAME:a * FRAME].copy()
        if out is None:
            out = piece
        else:
            out[-fade:] = out[-fade:] * (1 - ramp) + piece[:fade] * ramp
            out = np.concatenate([out, piece[fade:]])
        t = b
    level = np.sqrt(np.mean(10 ** (db[speech] / 10)))
    out = out * min(LEVEL / level, 0.97 / max(1e-6, float(np.abs(out).max())))
    out[:fade] *= ramp
    out[-fade:] *= ramp[::-1]
    clean = path.with_name(path.stem + "_s.wav")
    _write(clean, out)
    gone = [(0.0, start / 100), *((a / 100, b / 100 + 0.008) for a, b in cuts)]

    def shift(v: float) -> float:
        return v - sum(min(max(v - a, 0.0), b - a) for a, b in gone)
    return clean, [(shift(a), shift(b), w) for a, b, w in words]


def _even_words(text: str, dur: float) -> list[tuple[float, float, str]]:
    words = text.split()
    step = dur / max(1, len(words))
    return [(i * step, (i + 1) * step, w) for i, w in enumerate(words)]


TAKE = "smooth-1"        # change it when the sound of a line changes, so half-recorded long videos start again
LONG_PACE = -5          # percent: long videos are told calmly


def pitch_for(voice: str) -> str:
    """How far this voice is lowered (Hz), so the narrator and the backups are equally deep."""
    return f"{int(CONFIG.get('voicePitch', {}).get(voice, 0)):+d}Hz"


def narrate(lines: list[str], voice: str, workdir: Path, max_total: float | None = None,
            patient: bool = False) -> list[Line]:
    """Voice every line (raises when a line gets no voice). If max_total is given and the read runs long, re-voice a
    little faster (max +22%)."""
    rate_pct = LONG_PACE if patient else random.choice([2, 4, 6])     # Shorts: calm and sure, but no dead air
    while True:
        out = _narrate(lines, voice, workdir, f"{rate_pct:+d}%", patient)
        total = sum(x.dur for x in out) + 0.1 * len(out)
        if not max_total or total <= max_total or rate_pct >= 22:
            return out
        rate_pct = min(22, rate_pct + max(4, int((total / max_total - 1) * 100) + 2))
        print(f"[voice] {total:.1f}s is too long, re-voicing at +{rate_pct}%")


def _narrate(lines: list[str], voice: str, workdir: Path, rate: str, patient: bool = False) -> list[Line]:
    workdir.mkdir(parents=True, exist_ok=True)
    pitch = pitch_for(voice)
    result: list[Line] = []
    for i, text in enumerate(lines):
        out = workdir / f"line{i:02d}.mp3"
        done, key = out.with_suffix(".json"), [text, voice, rate, pitch, TAKE]
        if patient and done.exists():              # long videos: lines recorded before a break are kept
            old = json.loads(done.read_text(encoding="utf-8"))
            if old["key"] == key and Path(old["audio"]).exists():
                result.append(Line(text, Path(old["audio"]), old["dur"], [tuple(w) for w in old["words"]]))
                continue
        try:
            words = _kokoro(_tts_text(text), out) if voice == KOKORO else \
                _edge_retry(_tts_text(text), voice, out, rate, pitch, patient)
            out, words = _smooth(out, words)
        except Exception as exc:  # noqa: BLE001
            # never patch one line with another voice or with silence: _one_voice() records the whole video again
            raise RuntimeError(f"no voice for line {i + 1}: {exc}") from exc
        d = duration(out)
        if words:                                  # never let captions run past the trimmed audio
            words = [(a, min(b, d), w) for a, b, w in words if a < d]
        result.append(Line(text, out, d, words or _even_words(text, d)))
        if patient:
            done.write_text(json.dumps({"key": key, "audio": str(out), "dur": d, "words": result[-1].words}),
                            encoding="utf-8")
    return result
