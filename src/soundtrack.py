"""Original background music and sound effects, synthesized from scratch (100% free, no Content ID claims).

Top editors (CapCut, InVideo, Submagic) lay a mood track under the voice and mark every scene change with a
whoosh. Stock music libraries either cost money or trigger copyright claims on re-used tracks, so Wild Pact
composes its own: each video gets a new key, tempo, chord order and melody from its own seed.

  music_track(mood, seconds, out, seed)   -> full-length WAV, faded in/out, ready to duck under the voice
  sfx_track(seconds, out, whooshes, hit)  -> full-length WAV with whooshes at scene changes + a hit on the hook

Moods: emotional (true stories), playful (funny Shorts), tense (predator vs prey), epic (big journeys).
"""
from __future__ import annotations

import random
import re
import wave
from pathlib import Path

import numpy as np

SR = 48000
MOODS = ("emotional", "playful", "tense", "epic")

# chords as semitones above the key's root
MINOR = {"i": [0, 3, 7], "iv": [5, 8, 12], "v": [7, 10, 14], "VI": [8, 12, 15], "III": [3, 7, 10],
         "VII": [10, 14, 17]}
MAJOR = {"I": [0, 4, 7], "IV": [5, 9, 12], "V": [7, 11, 14], "vi": [9, 12, 16], "ii": [2, 5, 9],
         "iii": [4, 7, 11]}
PROGRESSIONS = {
    "emotional": [(MAJOR, ["vi", "IV", "I", "V"]), (MAJOR, ["I", "V", "vi", "IV"]),
                  (MINOR, ["i", "VI", "III", "VII"]), (MAJOR, ["IV", "I", "V", "vi"])],
    "playful": [(MAJOR, ["I", "vi", "IV", "V"]), (MAJOR, ["I", "IV", "V", "IV"]), (MAJOR, ["I", "ii", "V", "I"])],
    "tense": [(MINOR, ["i", "i", "VI", "VII"]), (MINOR, ["i", "VI", "i", "v"]), (MINOR, ["i", "iv", "i", "VII"])],
    "epic": [(MINOR, ["i", "VI", "III", "VII"]), (MINOR, ["i", "VII", "VI", "VII"]), (MAJOR, ["vi", "IV", "I", "V"])],
}
TEMPO = {"emotional": (66, 78), "playful": (108, 120), "tense": (88, 100), "epic": (72, 84)}

TENSE_WORDS = re.compile(r"\b(hunt\w*|predator\w*|prey|chase\w*|ambush\w*|attack\w*|strike\w*|venom\w*|"
                         r"survive\w*|escape\w*|danger\w*|deadl\w*|vs|versus)\b", re.I)
EPIC_WORDS = re.compile(r"\b(migrat\w*|journey|thousand\w*|miles|ocean\w*|across|epic|giant\w*|storm\w*)\b", re.I)


def mood_for(script: dict) -> str:
    """Funny -> playful; a hunt -> tense; a long journey -> epic; any other story -> emotional."""
    if script.get("mood") in MOODS:
        return script["mood"]
    if script.get("kind") == "funny" or str(script.get("format", "")).startswith("funny"):
        return "playful"
    text = " ".join([str(script.get("title", "")), str(script.get("topic", ""))]
                    + [str(x.get("text", "")) for x in script.get("lines", [])])
    tense, epic = len(TENSE_WORDS.findall(text)), len(EPIC_WORDS.findall(text))
    if tense >= 2 and tense >= epic:
        return "tense"
    if epic >= 2:
        return "epic"
    return "emotional"


# ---------------------------------------------------------------- instruments
def _hz(midi: float) -> float:
    return 440.0 * 2 ** ((midi - 69) / 12)


def _env(n: int, attack: float, release: float) -> np.ndarray:
    e = np.ones(n, dtype=np.float32)
    a, r = min(n, int(attack * SR)), min(n, int(release * SR))
    if a:
        e[:a] = np.linspace(0, 1, a, dtype=np.float32)
    if r:
        e[n - r:] *= np.linspace(1, 0, r, dtype=np.float32)
    return e


def piano(midi: float, dur: float, vel: float = 0.6) -> np.ndarray:
    """Soft felt-piano: harmonics that die faster the higher they are, slight inharmonicity."""
    n = int((dur + 1.2) * SR)
    t = np.arange(n, dtype=np.float32) / SR
    f = _hz(midi)
    out = np.zeros(n, dtype=np.float32)
    for k in range(1, 7):
        fk = f * k * (1 + 0.0004 * k * k)
        if fk > 12000:
            break
        out += np.sin(2 * np.pi * fk * t) * np.exp(-t * (1.2 + 0.9 * k)) / k ** 1.6
    return out * _env(n, 0.004, 0.25) * vel


def pluck(midi: float, dur: float, vel: float = 0.6) -> np.ndarray:
    """Pizzicato / marimba-ish pluck for comedy: bright and very short."""
    n = int((min(dur, 0.6) + 0.15) * SR)
    t = np.arange(n, dtype=np.float32) / SR
    f = _hz(midi)
    out = (np.sin(2 * np.pi * f * t) + 0.35 * np.sin(2 * np.pi * 2 * f * t) * np.exp(-t * 18)
           + 0.15 * np.sin(2 * np.pi * 4.01 * f * t) * np.exp(-t * 30))
    return (out * np.exp(-t * 9) * _env(n, 0.002, 0.05) * vel).astype(np.float32)


def bell(midi: float, dur: float, vel: float = 0.6) -> np.ndarray:
    """Music box / glockenspiel: a clear tone with two high partials that ring out at once."""
    n = int((min(dur, 1.6) + 0.9) * SR)
    t = np.arange(n, dtype=np.float32) / SR
    f = _hz(midi)
    out = (np.sin(2 * np.pi * f * t) * np.exp(-t * 3.2) + 0.32 * np.sin(2 * np.pi * 2.76 * f * t) * np.exp(-t * 9)
           + 0.12 * np.sin(2 * np.pi * 5.4 * f * t) * np.exp(-t * 20))
    return (out * _env(n, 0.003, 0.2) * vel * 0.8).astype(np.float32)


def bowed(midi: float, dur: float, vel: float = 0.6) -> np.ndarray:
    """One soft string note that swells and lets go."""
    return pad([midi], max(0.25, dur), vel * 1.5)


LEADS = {"bells": bell, "pluck": pluck, "strings": bowed}      # "house" = the mood's own instrument


def pad(notes: list[float], dur: float, vel: float = 0.25) -> np.ndarray:
    """Warm string pad: detuned soft saws (few harmonics), slow swell, gentle vibrato."""
    n = int((dur + 0.8) * SR)
    t = np.arange(n, dtype=np.float32) / SR
    out = np.zeros(n, dtype=np.float32)
    vib = 1 + 0.0025 * np.sin(2 * np.pi * 5.2 * t)
    for m in notes:
        for det in (-0.06, 0.0, 0.07):
            f = _hz(m + det)
            ph = 2 * np.pi * f * np.cumsum(vib) / SR
            for k in range(1, 5):
                out += np.sin(k * ph) / (k * k)
    return out * _env(n, min(0.9, dur * 0.4), 0.9) * vel / (3 * len(notes))


def kick(vel: float = 0.8) -> np.ndarray:
    n = int(0.45 * SR)
    t = np.arange(n, dtype=np.float32) / SR
    f = 45 + 90 * np.exp(-t * 28)
    return (np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 7) * vel).astype(np.float32)


def tom(midi: float, vel: float = 0.7) -> np.ndarray:
    n = int(0.9 * SR)
    t = np.arange(n, dtype=np.float32) / SR
    f = _hz(midi) * (1 + 0.6 * np.exp(-t * 20))
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 4.5)
    return (body * vel).astype(np.float32)


def shaker(rng: np.random.Generator, vel: float = 0.12) -> np.ndarray:
    n = int(0.07 * SR)
    t = np.arange(n, dtype=np.float32) / SR
    noise = rng.standard_normal(n).astype(np.float32)
    noise = np.diff(noise, prepend=0)                    # crude high-pass: only the 'tss'
    return noise * np.exp(-t * 60) * vel


def _add(buf: np.ndarray, sound: np.ndarray, at: float, pan: float = 0.0) -> None:
    i = int(at * SR)
    if i >= buf.shape[1]:
        return
    s = sound[: buf.shape[1] - i]
    buf[0, i:i + len(s)] += s * (1 - max(0.0, pan))
    buf[1, i:i + len(s)] += s * (1 + min(0.0, pan))


def _reverb(buf: np.ndarray, rng: np.random.Generator, secs: float = 1.8, wet: float = 0.28) -> np.ndarray:
    """Convolution with decaying noise (a different tail per ear = stereo width)."""
    n = buf.shape[1]
    m = int(secs * SR)
    t = np.arange(m, dtype=np.float32) / SR
    out = np.empty_like(buf)
    size = 1 << int(np.ceil(np.log2(n + m)))
    for ch in range(2):
        ir = rng.standard_normal(m).astype(np.float32) * np.exp(-t * 3.2 / secs * 2)
        ir[0] = 0
        ir /= np.sqrt(np.sum(ir ** 2)) + 1e-9
        tail = np.fft.irfft(np.fft.rfft(buf[ch], size) * np.fft.rfft(ir, size), size)[:n]
        out[ch] = buf[ch] + wet * tail.astype(np.float32)
    return out


# ---------------------------------------------------------------- composer
def compose(mood: str, seed: int | str = 0, bars: int = 16, lead: str = "house") -> np.ndarray:
    """A loopable `bars`-bar cue (stereo float32). Second half varies the first so the loop is not obvious.
    `lead`: the instrument that plays the melody (LEADS); the bass and the drums stay the mood's own."""
    rnd = random.Random(str(seed) + mood)
    rng = np.random.default_rng(rnd.randrange(1 << 30))
    keys, plucks = LEADS.get(lead, piano), piano if lead == "pluck" else LEADS.get(lead, pluck)   # playful plucks anyway
    first, then = ([0, 1, 2, 1, 2, 1, 0, 1], [0, 2, 1, 2, 0, 2, 1, 2]) if lead == "house" else \
        random.Random(f"{seed}{lead}").choice([([0, 1, 2, 1, 0, 1, 2, 1], [2, 1, 0, 1, 2, 1, 0, 1]),
                                               ([0, 2, 1, 2, 0, 2, 1, 2], [0, 1, 2, 2, 1, 0, 1, 2]),
                                               ([2, 1, 0, 0, 1, 2, 1, 0], [0, 1, 0, 2, 0, 1, 0, 2])])
    mood = mood if mood in MOODS else "emotional"
    table, prog = rnd.choice(PROGRESSIONS[mood])
    bpm = rnd.uniform(*TEMPO[mood])
    beat = 60.0 / bpm
    bar = 4 * beat
    root = rnd.choice([57, 58, 60, 62, 63, 64, 65]) - 12          # key: A3..F4, one octave down for the bass
    total = bars * bar
    buf = np.zeros((2, int((total + 2.0) * SR)), dtype=np.float32)
    scale = [0, 2, 4, 7, 9] if table is MAJOR else [0, 3, 5, 7, 10]  # pentatonic: every note fits every chord
    for b in range(bars):
        t0 = b * bar
        chord = [root + 12 + x for x in table[prog[b % len(prog)]]]
        second = b >= bars // 2
        if mood == "emotional":
            _add(buf, pad([c + 12 for c in chord], bar, 0.22), t0)
            _add(buf, piano(chord[0] - 12, bar, 0.30), t0)
            pattern = then if second else first
            for i, p in enumerate(pattern):
                _add(buf, keys(chord[p] + 12 + (12 if second and i == 0 else 0), beat, 0.30), t0 + i * beat / 2,
                     pan=0.25 if i % 2 else -0.25)
        elif mood == "playful":
            _add(buf, pluck(chord[0] - 12, beat, 0.75), t0)
            _add(buf, pluck(chord[0] - 5, beat, 0.6), t0 + 2 * beat)
            for off in (1.5, 3.5):
                for c in chord:
                    _add(buf, plucks(c + 12, beat / 2, 0.22), t0 + off * beat, pan=0.2)
            for i in range(8):
                _add(buf, shaker(rng, 0.10 if i % 2 else 0.06), t0 + i * beat / 2, pan=-0.3)
            if second or b % 2:                                  # little melody, rests make it bouncy
                for i in range(8):
                    if rnd.random() < 0.55:
                        _add(buf, plucks(root + 24 + rnd.choice(scale) + 12 * rnd.choice([0, 0, 1]), beat / 2,
                                        0.30), t0 + i * beat / 2, pan=0.35)
        elif mood == "tense":
            if b % 2 == 0:
                _add(buf, pad([root, root + 7], 2 * bar, 0.30), t0)
            for i in range(8):
                _add(buf, pluck(chord[0] - 12 + (12 if i % 4 == 3 else 0), beat / 2, 0.45), t0 + i * beat / 2)
            _add(buf, kick(0.55), t0)
            _add(buf, kick(0.40), t0 + 2.5 * beat)
            if b % 2 == 1 or second:
                _add(buf, keys(chord[2] + 24, beat, 0.22), t0 + 3 * beat, pan=0.4)
        else:  # epic
            _add(buf, pad([c + 12 for c in chord] + [chord[0]], bar, 0.30), t0)
            _add(buf, piano(chord[0] - 12, bar, 0.35), t0)
            _add(buf, kick(0.7), t0)
            for off, m in ((1.0, root - 2), (2.5, root - 5), (3.0, root - 2), (3.5, root)) if second else \
                    ((2.0, root - 2), (3.5, root - 5)):
                _add(buf, tom(m, 0.45), t0 + off * beat, pan=-0.2)
            _add(buf, keys(chord[rnd.randrange(3)] + 24, 2 * beat, 0.28), t0, pan=0.2)
            _add(buf, keys(chord[rnd.randrange(3)] + 24, 2 * beat, 0.24), t0 + 2 * beat, pan=-0.2)
    buf = _reverb(buf, rng, 2.4 if mood in ("emotional", "epic") else 1.2,
                  0.35 if mood in ("emotional", "epic") else 0.18)
    n = int(total * SR)
    loop = buf[:, :n].copy()
    tail = buf[:, n:]                                            # fold the reverb tail into the loop start
    loop[:, :tail.shape[1]] += tail[:, : min(tail.shape[1], n)]
    peak = float(np.max(np.abs(loop))) or 1.0
    return loop * (0.89 / peak)


def _write(path: Path, chunks) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        for c in chunks:
            w.writeframes((np.clip(c, -1, 1).T * 32767).astype("<i2").tobytes())


def music_track(mood: str, seconds: float, out: Path, seed: int | str = 0, lead: str = "house") -> Path:
    """Loop the composed cue to the video's length, 0.4 s fade-in, 2.5 s fade-out (written in chunks)."""
    loop = compose(mood, seed, lead=lead)
    n_total = int(seconds * SR)
    fade_in, fade_out = int(0.4 * SR), min(n_total, int(2.5 * SR))

    def chunks():
        pos = 0
        while pos < n_total:
            c = loop[:, : min(loop.shape[1], n_total - pos)].copy()
            idx = np.arange(pos, pos + c.shape[1])
            g = np.ones(c.shape[1], dtype=np.float32)
            g = np.minimum(g, idx / max(1, fade_in))
            g = np.minimum(g, (n_total - idx) / max(1, fade_out))
            yield c * np.clip(g, 0, 1)
            pos += c.shape[1]
    _write(out, chunks())
    return out


# ---------------------------------------------------------------- sound effects
def whoosh(rng: np.random.Generator, dur: float = 0.42) -> np.ndarray:
    """Air whoosh: noise through a band-pass that sweeps up then down, swelling into the cut."""
    n = int(dur * SR)
    noise = rng.standard_normal(n).astype(np.float32)
    spec = np.fft.rfft(noise)
    freqs = np.fft.rfftfreq(n, 1 / SR)
    out = np.zeros(n, dtype=np.float32)
    seg = n // 8                                                  # 8 slices, each with its own centre freq
    for i in range(8):
        centre = 500 + 2600 * np.sin(np.pi * (i + 0.5) / 8)
        band = np.exp(-((np.log(freqs + 1) - np.log(centre)) ** 2) / 0.5)
        part = np.fft.irfft(spec * band, n).astype(np.float32)
        win = np.zeros(n, dtype=np.float32)
        a, b = max(0, i * seg - seg // 2), min(n, (i + 1) * seg + seg // 2)
        win[a:b] = np.hanning(b - a)
        out += part * win
    t = np.linspace(0, 1, n, dtype=np.float32)
    env = np.where(t < 0.7, (t / 0.7) ** 2, ((1 - t) / 0.3) ** 1.5)
    out *= env
    return out / (np.max(np.abs(out)) + 1e-9)


def hit(rng: np.random.Generator) -> np.ndarray:
    """Cinematic low boom + soft click for the first frame (the hook)."""
    n = int(1.4 * SR)
    t = np.arange(n, dtype=np.float32) / SR
    f = 38 + 70 * np.exp(-t * 14)
    boom = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 2.6)
    click = rng.standard_normal(n).astype(np.float32) * np.exp(-t * 90) * 0.3
    out = boom + click
    return out / (np.max(np.abs(out)) + 1e-9)


def tick(rng: np.random.Generator) -> np.ndarray:
    """Soft wooden tick, like a slide being changed."""
    n = int(0.09 * SR)
    t = np.arange(n, dtype=np.float32) / SR
    out = np.sin(2 * np.pi * rng.uniform(880, 1100) * t) * np.exp(-t * 70) + 0.3 * rng.standard_normal(n) * np.exp(-t * 220)
    return (out / (np.max(np.abs(out)) + 1e-9)).astype(np.float32)


def drop(rng: np.random.Generator) -> np.ndarray:
    """Short deep thump that falls in pitch."""
    n = int(0.5 * SR)
    t = np.arange(n, dtype=np.float32) / SR
    f = 46 + rng.uniform(70, 95) * np.exp(-t * 16)
    return (np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 8) * _env(n, 0.004, 0.08)).astype(np.float32)


# sound at a scene change: (maker, loudness, where its loudest point lies)
CHANGES = {"whoosh": (lambda rng: whoosh(rng, rng.uniform(0.32, 0.48)), 1.0, 0.75),
           "swish": (lambda rng: whoosh(rng, rng.uniform(0.16, 0.22)), 0.7, 0.75),
           "tick": (tick, 0.6, 0.0), "drop": (drop, 0.9, 0.0)}


def sfx_track(seconds: float, out: Path, whooshes: list[float], with_hit: bool, seed: int | str = 0,
              level: float = 0.35, style: str = "whoosh") -> Path:
    """One sound per scene change, on the cut (a whoosh leads into it). style: a key of CHANGES, or "quiet" = none."""
    rng = np.random.default_rng(abs(hash(str(seed))) % (1 << 30))
    buf = np.zeros((2, int(seconds * SR) + SR), dtype=np.float32)
    if with_hit:
        _add(buf, hit(rng) * level * 1.4, 0.0)
    for k, t in enumerate(whooshes if style in CHANGES else []):
        make, loud, peak = CHANGES[style]
        w = make(rng)
        start = max(0.0, t - len(w) / SR * peak)                 # loudest point lands on the cut
        _add(buf, w * level * loud, start, pan=0.35 if k % 2 else -0.35)
    _write(out, [buf[:, : int(seconds * SR)]])
    return out
