"""Narration: Microsoft Edge neural voices (free) with word timings for captions.

Fallback: Kokoro (offline neural, free) when Edge refuses a cloud IP. Each line is voiced separately so the
footage cut for that line matches its exact length.

One deep, calm, confident male narrator for every video: the first entry of "voices" in config/channel.json. The other
entries are backups that sound alike; "voicePitch" lowers each one to the same depth.
"""
from __future__ import annotations

import asyncio
import json
import random
import re
from dataclasses import dataclass, field
from pathlib import Path

from src.common import CONFIG, duration, ffmpeg, run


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
    import numpy as np
    import soundfile as sf
    pipe = KPipeline(lang_code="a")
    audio = np.concatenate([a for _, _, a in pipe(text, voice="am_onyx", speed=1.0)])
    wav = out.with_suffix(".wav")
    sf.write(wav, audio, 24000)
    run([ffmpeg(), "-y", "-loglevel", "error", "-i", str(wav), str(out)])
    return []


def _trim_tail(path: Path) -> Path:
    """Edge/Kokoro add ~0.5-0.9 s of silence after every line; stacked between lines it sounds like the
    video went mute. Cut trailing silence (keep 0.12 s of natural decay) and leading silence > 0.15 s."""
    out = path.with_name(path.stem + "_t.wav")
    af = ("silenceremove=start_periods=1:start_threshold=-48dB:start_silence=0.08,"
          "areverse,silenceremove=start_periods=1:start_threshold=-48dB:start_silence=0.12,areverse")
    try:
        run([ffmpeg(), "-y", "-loglevel", "error", "-i", str(path), "-af", af, "-ar", "48000", str(out)])
        if duration(out) > 0.3:
            return out
    except RuntimeError:
        pass
    return path


def _tts_text(text: str) -> str:
    """Ellipses and dashes make Edge pause for up to a second; on Shorts that reads as dead air."""
    text = re.sub(r"\s*(\.\.\.|\u2026|\u2014|\u2013|\s-\s)\s*", ", ", text)
    return re.sub(r",\s*,", ",", text).strip(" ,")


def _tighten(path: Path, words: list, keep: float = 0.22) -> tuple[Path, list]:
    """Shrink every pause inside a line longer than `keep` s to `keep` s, and shift the word timings to match."""
    import subprocess
    r = subprocess.run([ffmpeg(), "-i", str(path), "-af", "silencedetect=noise=-42dB:d=0.35", "-f", "null", "-"],
                       capture_output=True, text=True, errors="replace")
    starts = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", r.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    gaps = [(a + keep / 2, b - keep / 2) for a, b in zip(starts, ends) if b - a > keep + 0.05 and a > 0.05]
    if not gaps:
        return path, words
    keep_parts, t = [], 0.0
    for a, b in gaps:
        keep_parts.append((t, a))
        t = b
    keep_parts.append((t, None))
    sel = "+".join(f"between(t,{a:.3f},{b:.3f})" if b is not None else f"gte(t,{a:.3f})" for a, b in keep_parts)
    out = path.with_name(path.stem + "_k.wav")
    try:
        run([ffmpeg(), "-y", "-loglevel", "error", "-i", str(path), "-af",
             f"aselect='{sel}',asetpts=N/SR/TB", "-ar", "48000", str(out)])
    except RuntimeError:
        return path, words

    def shift(x: float) -> float:
        return x - sum(min(max(x - a, 0.0), b - a) for a, b in gaps)
    return out, [(shift(a), shift(b), w) for a, b, w in words]


def _even_words(text: str, dur: float) -> list[tuple[float, float, str]]:
    words = text.split()
    step = dur / max(1, len(words))
    return [(i * step, (i + 1) * step, w) for i, w in enumerate(words)]


LONG_PACE = -5          # percent: long videos are told calmly


def pitch_for(voice: str) -> str:
    """How far this voice is lowered (Hz), so the narrator and the backups are equally deep."""
    return f"{int(CONFIG.get('voicePitch', {}).get(voice, 0)):+d}Hz"


def narrate(lines: list[str], voice: str, workdir: Path, max_total: float | None = None,
            patient: bool = False, strict: bool = False) -> list[Line]:
    """Voice every line (strict: raise when a line gets no voice, no silent placeholder); if max_total is given and the read runs long, re-voice a little faster (max +22%)."""
    rate_pct = LONG_PACE if patient else random.choice([2, 4, 6])     # Shorts: calm and sure, but no dead air
    while True:
        out = _narrate(lines, voice, workdir, f"{rate_pct:+d}%", patient, strict)
        total = sum(x.dur for x in out) + 0.1 * len(out)
        if not max_total or total <= max_total or rate_pct >= 22:
            return out
        rate_pct = min(22, rate_pct + max(4, int((total / max_total - 1) * 100) + 2))
        print(f"[voice] {total:.1f}s is too long, re-voicing at +{rate_pct}%")


def _narrate(lines: list[str], voice: str, workdir: Path, rate: str, patient: bool = False,
             strict: bool = False) -> list[Line]:
    workdir.mkdir(parents=True, exist_ok=True)
    pitch = pitch_for(voice)
    result: list[Line] = []
    for i, text in enumerate(lines):
        out = workdir / f"line{i:02d}.mp3"
        done, key = out.with_suffix(".json"), [text, voice, rate, pitch]
        if patient and done.exists():              # long videos: lines recorded before a break are kept
            old = json.loads(done.read_text(encoding="utf-8"))
            if old["key"] == key and Path(old["audio"]).exists():
                result.append(Line(text, Path(old["audio"]), old["dur"], [tuple(w) for w in old["words"]]))
                continue
        words: list = []
        try:
            words = _edge_retry(_tts_text(text), voice, out, rate, pitch, patient)
        except Exception as exc:  # noqa: BLE001
            print(f"[voice] edge failed ({exc}); trying kokoro")
            words = []
            try:
                words = _kokoro(_tts_text(text), out)
            except Exception as exc2:  # noqa: BLE001
                if patient or strict:              # stop now, not after an hour of rendering a silent line
                    raise RuntimeError(f"no voice for line {i + 1}: {exc}") from exc2
                print(f"[voice] kokoro failed ({exc2}); silent placeholder (dry run only)")
                secs = max(1.5, len(text.split()) / 2.6)
                run([ffmpeg(), "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                     "anullsrc=r=24000:cl=mono", "-t", f"{secs:.2f}", str(out)])
        out = _trim_tail(out)
        out, words = _tighten(out, words)
        d = duration(out)
        if words:                                  # never let captions run past the trimmed audio
            words = [(a, min(b, d), w) for a, b, w in words if a < d]
        result.append(Line(text, out, d, words or _even_words(text, d)))
        if patient:
            done.write_text(json.dumps({"key": key, "audio": str(out), "dur": d, "words": result[-1].words}),
                            encoding="utf-8")
    return result
