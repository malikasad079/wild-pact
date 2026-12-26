"""Auto-framing: find the animal in every clip and keep it in the picture (free, runs on the CPU, no key).

Stock clips are mostly 16:9. The old renderer cut a narrow 9:16 window out of them at a random place, so Shorts
showed half a head, a pair of legs, or only grass. Now every clip is scanned with YOLOX-s (Apache-2.0, 36 MB,
downloaded once into .cache/models):
  * the shot starts at a moment where the animal is really there, and the crop follows it;
  * an animal far too wide for the 9:16 window gets a wider view on a blurred background, not half a body;
  * a clip of an animal the detector knows (dog, cat, horse, goat, bird, elephant...) with nobody in it is dropped.
Animals the detector does not know (dolphin, crab, bee...) are framed on the sharpest part of the picture, which is
where a camera operator focuses.

Fails open: without onnxruntime or the model, the sharpness method is used and no clip is dropped.
"""
from __future__ import annotations

import hashlib
import re
import subprocess
import urllib.request
from pathlib import Path

import numpy as np

from src.common import CACHE, duration, ffmpeg
from src.footage import HABITAT
from src.smooth import clean, clean_starts

MODEL_URL = "https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_s.onnx"
MODEL_SHA = "c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063"
SIZE = 640
BIRD, CAT, DOG, HORSE, SHEEP, COW, ELEPHANT, BEAR, ZEBRA, GIRAFFE = range(14, 24)      # COCO class numbers
ANIMAL_CLASSES = tuple(range(14, 24))
# which detector classes really are the animal we searched for: a butterfly is seen as a "bird", so it can never
# stand in for a goat (the detector has no goat: it calls them sheep, cow, horse or dog)
FAMILIES = [
    (r"cats?|kittens?", (CAT,)),
    (r"goats?|sheep|lambs?", (SHEEP, COW, HORSE, DOG)),
    (r"horses?|foals?", (HORSE,)),
    (r"elephants?", (ELEPHANT,)), (r"zebras?", (ZEBRA,)), (r"giraffes?", (GIRAFFE,)), (r"bears?", (BEAR,)),
    (r"dogs?|pupp(?:y|ies)|collies?|akitas?|husk(?:y|ies)|terriers?|shepherds?|retrievers?|labradors?|poodles?|"
     r"corgis?|wol(?:f|ves)|fox(?:es)?", (DOG,)),
    (r"birds?|parrots?|pigeons?|ducks?|ducklings?|geese|goose|penguins?|owls?|eagles?|albatross|crows?|chickens?|"
     r"swans?|flamingos?", (BIRD,)),
    (r"cows?|cal(?:f|ves)|bulls?", (COW,)),            # last: an "elephant calf" is an elephant
]
MIN_CONF = 0.30
MAX_SAMPLES = 24
MARINE = re.compile(r"\b(whales?|orcas?|dolphins?|seals?|sea lions?|sharks?|underwater)\b", re.I)
Box = tuple[float, float, float, float]    # x0, y0, x1, y1 as fractions of the frame

_state: dict = {"session": None, "tried": False}
_tracks: dict[str, dict] = {}


def _session():
    if _state["tried"]:
        return _state["session"]
    _state["tried"] = True
    try:
        import onnxruntime as ort
        path = CACHE / "models" / "yolox_s.onnx"
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            with urllib.request.urlopen(MODEL_URL, timeout=120) as r:
                blob = r.read()
            if hashlib.sha256(blob).hexdigest() != MODEL_SHA:
                raise RuntimeError("model checksum mismatch")
            tmp = path.with_suffix(".part")
            tmp.write_bytes(blob)
            tmp.replace(path)
        _state["session"] = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
    except Exception as exc:  # noqa: BLE001  (framing must never stop a video)
        print(f"[framing] detector off, using the sharpest area instead: {str(exc)[:140]}")
    return _state["session"]


def expects_animal(query: str) -> bool:
    """The search names an animal the detector knows, so a clip without one is a bad clip."""
    return classes_for(query) != ANIMAL_CLASSES


def classes_for(query: str) -> tuple[int, ...]:
    """Detector classes that count as the searched animal (baby elephant -> elephant); any animal if unknown."""
    if not MARINE.search(query):
        for pat, classes in FAMILIES:
            if re.search(rf"\b(?:{pat})\b", query, re.I):
                return classes
    return ANIMAL_CLASSES


def _frames(path: Path, count: int, total: float) -> np.ndarray:
    """`count` evenly spaced RGB frames, letterboxed top-left into SIZE x SIZE, plus the used width/height."""
    r = subprocess.run([ffmpeg(), "-loglevel", "error", "-i", str(path), "-vf",
                        f"fps={count / total:.5f},scale={SIZE}:{SIZE}:force_original_aspect_ratio=decrease,"
                        f"pad={SIZE}:{SIZE}:0:0:color=0x727272", "-frames:v", str(count),
                        "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True)
    n = len(r.stdout) // (SIZE * SIZE * 3)
    return np.frombuffer(r.stdout[:n * SIZE * SIZE * 3], np.uint8).reshape(n, SIZE, SIZE, 3)


def dimensions(path: Path) -> tuple[int, int]:
    r = subprocess.run([ffmpeg(), "-i", str(path), "-map", "0:v:0", "-frames:v", "1", "-f", "null", "-"],
                       capture_output=True, text=True, errors="replace")
    # the output stream line is after autorotation, so a phone clip reports its real upright size
    m = re.findall(r"Video:.*?\b(\d{2,5})x(\d{2,5})\b", r.stderr)
    return (int(m[-1][0]), int(m[-1][1])) if m else (1920, 1080)


_GRID = None


def _grid() -> tuple[np.ndarray, np.ndarray]:
    global _GRID
    if _GRID is None:
        cells, strides = [], []
        for s in (8, 16, 32):
            n = SIZE // s
            ys, xs = np.mgrid[0:n, 0:n]
            cells.append(np.stack([xs, ys], -1).reshape(-1, 2))
            strides.append(np.full((n * n, 1), s))
        _GRID = np.concatenate(cells).astype(np.float32), np.concatenate(strides).astype(np.float32)
    return _GRID


def _detect(frame: np.ndarray, uw: int, uh: int, classes: tuple[int, ...] = ANIMAL_CLASSES) -> tuple[Box, float] | None:
    """Best animal in one letterboxed frame, as fractions of the real picture."""
    ses = _session()
    if ses is None:
        return None
    x = frame[:, :, ::-1].astype(np.float32).transpose(2, 0, 1)[None]
    out = ses.run(None, {ses.get_inputs()[0].name: x})[0][0]
    score = out[:, 4] * out[:, 5:][:, list(classes)].max(1)
    hits = np.nonzero(score >= MIN_CONF)[0]
    if not len(hits):
        return None
    grid, stride = _grid()
    ctr = (out[hits, :2] + grid[hits]) * stride[hits]
    wh = np.exp(out[hits, 2:4]) * stride[hits]
    area = np.clip(wh[:, 0] * wh[:, 1] / (uw * uh), 0, 1)
    best = int(np.argmax(score[hits] * np.sqrt(area)))       # the main animal: big and certain
    (cx, cy), (bw, bh) = ctr[best], wh[best]
    box = (max(0.0, (cx - bw / 2) / uw), max(0.0, (cy - bh / 2) / uh),
           min(1.0, (cx + bw / 2) / uw), min(1.0, (cy + bh / 2) / uh))
    return tuple(float(v) for v in box), float(score[hits][best])


def _focus(frame: np.ndarray, uw: int, uh: int) -> Box:
    """The sharpest region: detail minus the blurred background (used for animals the detector doesn't know)."""
    g = frame[:uh, :uw].astype(np.float32).mean(2)
    lap = np.abs(4 * g[1:-1, 1:-1] - g[:-2, 1:-1] - g[2:, 1:-1] - g[1:-1, :-2] - g[1:-1, 2:])
    lap = np.clip(lap - np.percentile(lap, 70), 0, None)
    total = lap.sum()
    if total <= 0:
        return 0.3, 0.2, 0.7, 0.8
    cols, rows = np.cumsum(lap.sum(0)) / total, np.cumsum(lap.sum(1)) / total
    x0, x1 = np.searchsorted(cols, [0.2, 0.8]) / len(cols)
    y0, y1 = np.searchsorted(rows, [0.2, 0.8]) / len(rows)
    return float(x0), float(y0), float(x1), float(y1)


def analyse(path: Path, query: str = "") -> dict:
    """{'dur', 'w', 'h', 'points': [(t, box, confidence)]}; confidence 0 = no animal seen, box from sharpness."""
    classes = classes_for(query)
    key = f"{path}|{classes}"
    if key in _tracks:
        return _tracks[key]
    total = max(0.5, duration(path) or 4.0)
    w, h = dimensions(path)
    k = SIZE / max(w, h)
    uw, uh = min(SIZE, max(8, round(w * k))), min(SIZE, max(8, round(h * k)))
    count = int(min(MAX_SAMPLES, max(4, total * 2)))
    points = []
    for i, frame in enumerate(_frames(path, count, total)):
        hit = _detect(frame, uw, uh, classes)
        box, conf = hit if hit else (_focus(frame, uw, uh), 0.0)
        points.append(((i + 0.5) * total / count, box, conf))
    _tracks[key] = {"dur": total, "w": w, "h": h, "points": points}
    return _tracks[key]


def quality(track: dict) -> float:
    """0..1: how often the animal is visible, how sure we are, and how big it is."""
    pts = track["points"]
    if not pts:
        return 0.0
    vals = [c * min(1.0, 0.4 + (b[3] - b[1])) for _, b, c in pts if c]
    return sum(vals) / len(pts)


def detector_on() -> bool:
    return _session() is not None


def usable(track: dict, query: str) -> bool:
    """False for a clip that should show a known animal but (nearly) never does."""
    if _session() is None or not expects_animal(query) or not track["points"]:
        return True
    seen = [c for _, _, c in track["points"] if c]
    return len(seen) >= max(2, 0.25 * len(track["points"]))


def plan(track: dict, dur: float, w: int, h: int, avoid: list[float] | None = None,
         window: tuple[float, float] | None = None, at: list[float] | None = None,
         breaks: list[tuple[float, float]] | None = None, exact: bool = False) -> dict:
    """Where to start and what to cut out: {'start', 'cw', 'ch', 'path': [(x0, y0), (x1, y1)], 'fit', 'seen'}
    (source pixels; the crop moves from the first to the second position during the shot).
    `window`: the seconds in which the animal does what the voice says (src/match.py); the shot stays inside them.
    `at`: [left, right] of the animal doing it, 0..1: with two goats in view, the crop goes to the one that climbs.
    `exact`: `at` was set by hand and wins over the detector; [0, 1] shows (nearly) the whole width."""
    sw, sh, total = track["w"], track["h"], track["dur"]
    pts = track["points"] or [(total / 2, (0.3, 0.2, 0.7, 0.8), 0.0)]
    unsure = False
    if at and exact:
        pts = [(t, (at[0], 0.15, at[1], 0.85), 0.5) for t, _, _ in pts]
    elif at and window:
        inside = [p for p in pts if window[0] <= p[0] <= window[1]]
        if inside and not any(c for _, _, c in inside):         # a gorilla, say: the detector doesn't know it
            sharp = float(np.median([(b[0] + b[2]) / 2 for _, b, _ in inside]))
            if at[1] - at[0] < 0.1 or abs((at[0] + at[1]) / 2 - sharp) > 0.15:       # two different guesses
                unsure = True
                mid = (min(max(at[0], 0.0) + 0.05, sharp) + max(at[1] - 0.05, sharp)) / 2
                at = [max(0.0, mid - 0.2), min(1.0, mid + 0.2)]

        def steer(p):
            t, b, c = p
            if not window[0] <= t <= window[1] or (c and b[0] - 0.08 <= (at[0] + at[1]) / 2 <= b[2] + 0.08):
                return p                                       # another moment, or the detector has the same animal
            return t, (at[0], b[1] if c else 0.2, at[1], b[3] if c else 0.85), 0.5
        pts = [steer(p) for p in pts]
    last = max(0.0, total - dur - 0.1)
    starts = sorted({0.0, last, *(min(last, max(0.0, t - 0.2)) for t, _, _ in pts)})
    if window:
        lo = min(last, max(0.0, window[0]))
        hi = min(last, max(lo, window[1] - dur))
        starts = sorted({lo, hi, *(s for s in starts if lo <= s <= hi)})
    if breaks:                                   # never across a freeze, a black moment or a hidden cut in the clip
        lo, hi = starts[0], starts[-1]
        near = [s for s in {*starts, *clean_starts(total, dur, breaks)} if clean(s, dur, breaks)]
        starts = sorted(s for s in near if lo <= s <= hi) or sorted(near, key=lambda s: abs(s - lo))[:1] or starts
    best, best_score = (starts[0], pts), -1.0
    for s in starts:
        win = [p for p in pts if s - 0.3 <= p[0] <= s + dur + 0.3] or [min(pts, key=lambda p: abs(p[0] - s))]
        score = sum(c * min(1.0, 0.4 + b[3] - b[1]) for _, b, c in win) / len(win)
        near = min((abs(s - a) for a in avoid or []), default=99.0)
        score -= 0.25 * max(0.0, 1 - near / max(dur, 0.1))        # a clip used twice shows two different moments
        if score > best_score + 1e-6:
            best, best_score = (s, win), score
    start, win = best
    if at and window:                            # frame the animal that acts, not what walks in afterwards
        win = [p for p in win if window[0] <= p[0] <= window[1]] or win
    seen = [p for p in win if p[2]] or win
    mid = start + dur / 2
    first = [p for p in seen if p[0] <= mid] or seen
    second = [p for p in seen if p[0] > mid] or seen

    def centre(ps):
        return (float(np.mean([(p[1][0] + p[1][2]) / 2 for p in ps])) * sw,
                float(np.mean([(p[1][1] + p[1][3]) / 2 for p in ps])) * sh)
    bw = float(np.median([p[1][2] - p[1][0] for p in seen])) * sw
    bh = float(np.median([p[1][3] - p[1][1] for p in seen])) * sh
    found = any(p[2] for p in seen)
    # largest window with the output's shape, then up to 15% closer when the animal is small in it
    cw, ch = min(sw, sh * w / h), min(sh, sw * h / w)
    tight = max(bw / cw, bh / ch)
    zoom = min(1.15, max(1.0, 0.8 / tight)) if found and tight > 0 else 1.06
    cw, ch = cw / zoom, ch / zoom
    # a full-screen picture beats a strip, so a slightly wide animal may lose a tail or a flank at the edge
    fit = found and h > w and bw > cw * 1.45
    if unsure and h > w:                         # show most of the picture rather than a corner without the animal
        fit, cw, ch = True, min(sw, sh * w / h * 2.5), float(sh)
    elif exact and at[1] - at[0] > 0.9:
        fit, cw, ch = True, min(sw, sh * w / h * 2.2), float(sh)
    elif fit:                                    # far too wide for 9:16: widen the view over a blurred background
        cw, ch = min(sw, bw * 0.92, sh * w / h * 1.9), float(sh)
    # the camera follows the animal, with a small drift so a still subject never looks like a photo
    (ax, ay), (bx, by) = centre(first), centre(second)
    drift = 0.0 if fit else cw * 0.03
    if bx < ax:
        drift = -drift
    limit = cw * 0.35                            # never whip-pan: cap how far the window travels in one shot
    mx, dx = (ax + bx) / 2, max(-limit, min(limit, bx - ax)) / 2
    path = []
    for cx, cy in ((mx - dx - drift, ay), (mx + dx + drift, by)):
        path.append((min(max(0.0, cx - cw / 2), sw - cw), min(max(0.0, cy - ch / 2), sh - ch)))
    return {"start": round(start, 2), "cw": cw, "ch": ch, "path": path, "fit": fit, "seen": found}


def filters(p: dict, dur: float, w: int, h: int, grade: str) -> str:
    """The ffmpeg filter chain for a plan (ends in fps, grade, format)."""
    cw, ch = int(p["cw"]) // 2 * 2, int(p["ch"]) // 2 * 2
    (x0, y0), (x1, y1) = p["path"]
    k = f"min(t/{dur:.3f},1)"
    # The camera glides in steps smaller than one OUTPUT pixel: cut the area it travels, enlarge that, then crop the moving
    # window (cropping first moved two source pixels at a time, which showed as a jerky picture).
    def glide(tw: int, th: int) -> str:
        left, top = int(min(x0, x1)) // 2 * 2, int(min(y0, y1)) // 2 * 2
        aw = -int(-(max(x0, x1) + cw - left)) // 2 * 2 + 2
        ah = -int(-(max(y0, y1) + ch - top)) // 2 * 2 + 2
        s, t = 2 * tw / cw, th / ch                # twice as wide while it moves: half-pixel steps sideways
        return (f"crop='min({aw},iw-{left})':'min({ah},ih-{top})':{left}:{top},format=yuv444p,"
                f"scale='max({2 * tw},round(iw*{s:.6f}))':'max({th},round(ih*{t:.6f}))':flags=lanczos,"
                f"crop={2 * tw}:{th}:x='{(x0 - left) * s:.2f}+({(x1 - x0) * s:.2f})*{k}'"
                f":y='{(y0 - top) * t:.2f}+({(y1 - y0) * t:.2f})*{k}',scale={tw}:{th}:flags=area")
    # every shot carries the same colour tags: a change halfway makes ffmpeg restart its filters, and the coloured frame
    # around the picture (one still image) is lost for the rest of the Short
    end = (f"fps=30,{grade},setsar=1,scale=out_range=tv,format=yuv420p,"
           "setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709")
    if not p["fit"]:
        return f"fps=30,{glide(w, h)},{end}"
    fh = min(h, round(w * ch / cw)) // 2 * 2
    # wide blur done small, then scaled up: same look, a fraction of the work
    return (f"fps=30,split[a][b];[b]scale={w // 4}:{h // 4}:force_original_aspect_ratio=increase,crop={w // 4}:{h // 4},"
            f"boxblur=12:2,eq=brightness=-0.12,scale={w}:{h}[bg];[a]{glide(w, fh)}[fg];"
            f"[bg][fg]overlay=0:(H-h)*0.42,{end}")


OPEN_SECONDS = 2.2
OPEN_OK = 0.7            # an opening this good is used at once; below it, other clips are tried as well


def opening(shot: Path, query: str) -> float:
    """0..1: would a stranger see at once what this is? Judged on the first seconds of a finished shot.

    On our own Shorts (Dec 2026) people stayed when a bright picture showed the animal from the very first frame
    (elephants, crows: 54 %) and swiped when it was dark or the animal was missing (goat, opossum: 17-19 %)."""
    total = min(OPEN_SECONDS, duration(shot) or OPEN_SECONDS)
    w, h = dimensions(shot)
    k = SIZE / max(w, h)
    uw, uh = min(SIZE, max(8, round(w * k))), min(SIZE, max(8, round(h * k)))
    frames = _frames(shot, 5, total)
    if not len(frames):
        return 0.0
    grey = [f[:uh, :uw].mean(2) for f in frames]
    light = min(1.0, max(0.0, (min(float(np.mean(grey)), float(grey[0].mean())) - 40) / 45))   # 40 = night, 85 = day
    depth = min(1.0, float(np.mean([g.std() for g in grey])) / 45)            # flat grey pictures say nothing
    look = 0.3 * light + 0.1 * depth
    if all(word in HABITAT for word in query.lower().split()):
        return round(look, 3)                                                # a landscape: people swipe
    if _session() is None or not expects_animal(query):
        return round(0.3 + look, 3)                                          # animal unknown to the detector
    hits = [_detect(f, uw, uh, classes_for(query)) for f in frames]
    seen = sum(1 for x in hits if x) / len(hits)
    size = float(np.mean([min(1.0, (x[0][3] - x[0][1]) / 0.45) if x else 0.0 for x in hits]))
    return round(max(0.0, 0.4 * seen + 0.2 * size + look - (0.0 if hits[0] else 0.25)), 3)


def report(shots: list[Path], queries: list[str]) -> tuple[int, int]:
    """Check the finished shots: (shots with the animal visible, shots that should show one)."""
    if _session() is None:
        return 0, 0
    good = want = 0
    for shot, q in zip(shots, queries):
        if not expects_animal(q):
            continue
        want += 1
        pts = analyse(shot, q)["points"]
        good += sum(1 for _, _, c in pts if c) * 2 >= len(pts)
    if want:
        print(f"[framing] animal clearly in frame in {good} of {want} shots")
    return good, want
