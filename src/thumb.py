"""Thumbnails for every video: one huge real animal, cut out of its own picture, in front of a glowing background, with
two or three big words. Free, runs on the CPU.

  make(clips, text, out, ...)     the best frame of the clips that are IN the video -> finished thumbnail

Honest on purpose, because YouTube limits channels whose thumbnails promise what the video does not show: only real
pictures of the animal the video is about, no gore, no invented scenes, no arrows at things that are not there.

Shorts are 1080x1920, long videos 1920x1080. YouTube cuts Shorts thumbnails down to their middle in some places, so
words and face stay there. The animal is cut out with IS-Net (Apache-2.0, 170 MB, downloaded once into .cache/models).
Fails open: without the model the plain frame gets the same words, and any error only means YouTube's own thumbnail.
"""
from __future__ import annotations

import hashlib
import subprocess
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps, ImageStat

from src import framing
from src.common import CACHE, ROOT, ffmpeg

MODEL_URL = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/isnet-general-use.onnx"
MODEL_SHA = "60920e99c45464f2ba57bee2ad08c919a52bbf852739e96947fbb4358c0d964a"
FONTS = ROOT / "assets" / "fonts"
LONG, SHORT = (1920, 1080), (1080, 1920)
# glow behind the animal, dark edge, colour of the loud line
SCHEMES = [
    ("#FF7A00", "#2A0800", "#FFE100"), ("#00B7FF", "#02122E", "#FFE100"), ("#FF1F4B", "#22000E", "#FFE100"),
    ("#19D36B", "#00210F", "#FFE100"), ("#9B4DFF", "#13002B", "#FFD400"), ("#FFB000", "#3A1200", "#7CFF4F"),
    ("#00E0C6", "#00201F", "#FFE100"),
]
CUT_FRAMES = 10                 # so many of the best frames are cut out and compared
SHOWN = 12                      # so many frames are shown to the free AI viewer, in one request
VIEWER = """These are {n} numbered frames from one wildlife video. Choose the best ones for a YouTube thumbnail.
Good: the face of the animal can be seen, turned to the camera or to the side, sharp, whole head in the picture, large.
Never choose: only a back, a rump or legs, head down or cut off, blurred, a halter, a cage, a fence or people.
Answer only with JSON, up to three numbers, best first: {{"best": [<number>, <number>, <number>]}}. If no frame shows a face: {{"best": []}}"""
_state: dict = {"session": None, "tried": False}


def _session():
    if _state["tried"]:
        return _state["session"]
    _state["tried"] = True
    try:
        import onnxruntime as ort
        path = CACHE / "models" / "isnet.onnx"
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            with urllib.request.urlopen(MODEL_URL, timeout=180) as r:
                blob = r.read()
            if hashlib.sha256(blob).hexdigest() != MODEL_SHA:
                raise RuntimeError("model checksum mismatch")
            tmp = path.with_suffix(".part")
            tmp.write_bytes(blob)
            tmp.replace(path)
        _state["session"] = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
    except Exception as exc:  # noqa: BLE001
        print(f"[thumb] no cut-outs, plain frames instead: {str(exc)[:140]}")
    return _state["session"]


def cutout(img: Image.Image) -> Image.Image | None:
    """The animal's outline as a soft mask (L), or None when nothing stands out clearly."""
    ses = _session()
    if ses is None:
        return None
    x = np.asarray(img.convert("RGB").resize((1024, 1024), Image.BILINEAR), np.float32) / 255 - 0.5
    y = ses.run(None, {ses.get_inputs()[0].name: x.transpose(2, 0, 1)[None]})[0][0, 0]
    y = (y - y.min()) / max(1e-6, float(y.max() - y.min()))
    unsure = float(((y > 0.2) & (y < 0.8)).mean()) / max(1e-6, float((y > 0.5).mean()))
    if not 0.05 <= float((y > 0.5).mean()) <= 0.85 or unsure > 0.5:
        return None
    y = np.clip((y - 0.25) / 0.6, 0, 1)                      # a thin haze around the fur would show the old background
    return Image.fromarray((y * 255).astype(np.uint8)).resize(img.size, Image.LANCZOS)


def _box(mask: Image.Image) -> tuple[int, int, int, int]:
    return mask.point(lambda v: 255 if v > 110 else 0).getbbox() or (0, 0, *mask.size)


def score(img: Image.Image, mask: Image.Image | None) -> float:
    """How well this picture works as a thumbnail: big, sharp, well lit animal, not cut off on both sides."""
    if mask is None:
        return 0.0
    w, h = img.size
    x0, y0, x1, y1 = _box(mask)
    area = ImageStat.Stat(mask).mean[0] / 255
    grey = img.convert("L")
    k = 640 / max(w, h)
    small, m = grey.resize((round(w * k), round(h * k))), mask.resize((round(w * k), round(h * k)))
    solid = m.point(lambda v: 255 if v > 200 else 0)
    if not solid.getbbox():
        return 0.0
    edges = ImageStat.Stat(small.filter(ImageFilter.FIND_EDGES), solid).mean[0]
    light = ImageStat.Stat(small, solid)
    touching = (x0 < w * 0.01) + (x1 > w * 0.99) + 1.5 * (y0 < h * 0.01)
    good_light = 1 - min(1.0, abs(light.mean[0] - 125) / 125) ** 2
    return min(area, 0.45) / 0.45 * min(1.0, edges / 28) * (0.4 + 0.6 * good_light) * min(1.0, 0.4 + light.stddev[0] / 80) * 0.5 ** touching


# ---------------------------------------------------------------- the picture
def _hex(c: str) -> tuple[int, int, int]:
    return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))


def _rays(size: tuple[int, int], centre: tuple[float, float], n: int, turn: float) -> Image.Image:
    import math
    w, h = size
    img, far = Image.new("L", size, 0), w + h
    d = ImageDraw.Draw(img)
    for i in range(n):
        a, b = (math.tau * (i + e) / n + turn for e in (0.0, 0.46))
        d.polygon([centre, (centre[0] + far * math.cos(a), centre[1] + far * math.sin(a)),
                   (centre[0] + far * math.cos(b), centre[1] + far * math.sin(b))], fill=255)
    return img.filter(ImageFilter.GaussianBlur(max(1, w // 160)))


def _background(img: Image.Image, size: tuple[int, int], centre: tuple[float, float], glow: str, dark: str,
                rays: bool, turn: float) -> Image.Image:
    """The picture's own surroundings, out of focus, tinted, lit from behind the animal. Made at a quarter of the size."""
    w, h = size[0] // 4, size[1] // 4
    c = (centre[0] / 4, centre[1] / 4)
    bg = ImageOps.fit(img, (w, h), Image.BILINEAR).filter(ImageFilter.GaussianBlur(w / 28))
    grey = ImageOps.autocontrast(bg.convert("L"), cutoff=1)
    tinted = ImageOps.colorize(grey, dark, _mix(glow, "#FFFFFF", 0.25), mid=_mix(dark, glow, 0.75))
    bg = Image.blend(bg, tinted, 0.88)
    if rays:
        bg = Image.composite(Image.blend(bg, Image.new("RGB", (w, h), _mix(glow, "#FFFFFF", 0.35)), 0.42), bg,
                             _rays((w, h), c, 14, turn))
    yy, xx = np.mgrid[0:h, 0:w]
    r = np.hypot(xx - c[0], yy - c[1]) / (0.5 * np.hypot(w, h))
    light = Image.fromarray((np.clip(1 - r / 0.75, 0, 1) ** 1.3 * 190).astype(np.uint8))
    bg = Image.composite(Image.new("RGB", (w, h), _mix(glow, "#FFFFFF", 0.45)), bg, light)
    edge = Image.fromarray((np.clip((r - 0.55) / 0.7, 0, 1) * 235).astype(np.uint8))
    bg = Image.composite(Image.new("RGB", (w, h), dark), bg, edge)
    return bg.resize(size, Image.BICUBIC)


def _mix(a: str, b: str, k: float) -> str:
    return "#%02X%02X%02X" % tuple(round(x + (y - x) * k) for x, y in zip(_hex(a), _hex(b)))


def _pop(img: Image.Image) -> Image.Image:
    """Stronger light, colour and detail, the way a poster is graded."""
    img = Image.blend(img, ImageOps.autocontrast(img, cutoff=0.5, preserve_tone=True), 0.45)
    img = ImageEnhance.Color(img).enhance(1.3)
    img = ImageEnhance.Contrast(img).enhance(1.04)
    return img.filter(ImageFilter.UnsharpMask(radius=3, percent=60, threshold=2))


def _grow(mask: Image.Image, px: int) -> Image.Image:
    """The mask, `px` wider all around (a blur and a low threshold: round corners, and quick)."""
    return mask.filter(ImageFilter.GaussianBlur(px * 0.6)).point(lambda v: min(255, max(0, (v - 14) * 9)))


# ---------------------------------------------------------------- the words
def split(text: str) -> list[tuple[str, bool]]:
    """[(line, loud)] from "HUMANS|*GAVE UP", or from plain words: at most 3 short lines, the last one loud."""
    from src.look import plain
    if "|" in text or text.startswith("*"):
        return [(plain(x.lstrip("*")).upper().strip(), x.startswith("*")) for x in text.split("|") if x.strip("* ")]
    words = plain(text).upper().split()[:6]
    if len(words) < 2:
        return [(" ".join(words), True)] if words else []
    pauses = [i for i in range(1, len(words)) if words[i - 1][-1] in ".,!?:"]      # "4 POUNDS. | ONE MISSION."
    best = min(pauses or range(1, len(words)), key=lambda i: (max(len(" ".join(words[:i])), len(" ".join(words[i:]))), -i))
    return [(" ".join(words[:best]), False), (" ".join(words[best:]), True)]


def _words(lines: list[tuple[str, bool]], font: str, width: int, tallest: int, accent: str, tilt: float) -> Image.Image:
    """The words as one picture; every line is as wide as it may be, so short words get very big."""
    path, rows = str(FONTS / f"{font}.ttf"), []
    probe = ImageFont.truetype(path, 200)
    for text, loud in lines:
        x0, y0, x1, y1 = probe.getbbox(text)
        em = min(200 * width / (x1 - x0), 200 * tallest / (y1 - y0))
        f = ImageFont.truetype(path, int(em))
        rows.append((text, loud, f, f.getbbox(text)))
    gap, pad = tallest // 7, tallest // 3
    total = sum(b[3] - b[1] for *_, b in rows) + gap * (len(rows) - 1)
    layer = Image.new("RGBA", (width + 2 * pad, total + 2 * pad), (0, 0, 0, 0))
    y = pad
    spots = []
    for text, loud, f, b in rows:
        spots.append(((layer.width - (b[2] - b[0])) / 2 - b[0], y - b[1], text, loud, f))
        y += b[3] - b[1] + gap
    d, edge = ImageDraw.Draw(layer), max(6, tallest // 13)
    for x, ty, text, _, f in spots:                          # hard shadow and outline first, so no line covers another
        d.text((x + edge * 0.7, ty + edge * 0.9), text, font=f, fill="#000000", stroke_width=edge, stroke_fill="#000000")
        d.text((x, ty), text, font=f, fill="#000000", stroke_width=edge, stroke_fill="#000000")
    for x, ty, text, loud, f in spots:
        d.text((x, ty), text, font=f, fill=accent if loud else "#FFFFFF")
    return layer.rotate(tilt, expand=True, resample=Image.BICUBIC)


def compose(img: Image.Image, mask: Image.Image | None, text: str, size: tuple[int, int], seed: str = "",
            playful: bool = False) -> Image.Image:
    """The finished thumbnail. `seed` picks colours, font and tilt, so the channel page never looks like one template."""
    dice = hashlib.sha256(seed.encode()).digest()
    glow, dark, accent = SCHEMES[dice[0] % len(SCHEMES)]
    font = (("luckiest-guy", "bangers", "lilita-one") if playful else ("anton", "league-spartan", "archivo-black"))[dice[1] % 3]
    tilt = (-3.0, 3.0, 2.0, -2.0)[dice[2] % 4]
    w, h = size
    tall = h > w
    img = img.convert("RGB")
    lines = split(text)
    room = w * (0.91 if tall else 0.49)
    if mask is not None and not tall:                       # beside the animal, never over its face
        bx = _box(mask)
        room = min(room, w * 1.07 - min(w * 0.58, h * 0.97 * (bx[2] - bx[0]) / (bx[3] - bx[1])))
        room = max(room, w * 0.4)
    label = _words(lines, font, int(room), int(h * (0.12 if tall else 0.26)), accent, tilt) if lines else None
    if mask is None:                                        # nothing to cut out: the picture itself, darker behind the words
        out = _pop(ImageOps.fit(img, size, Image.LANCZOS))
        shade = Image.linear_gradient("L").rotate(180).resize(size).point(lambda v: v * 170 // 255)
        out.paste(dark, (0, 0), shade)
    else:
        x0, y0, x1, y1 = _box(mask)
        cut_l, cut_r = x0 < img.width * 0.015, x1 > img.width * 0.985
        cut_t, cut_b = y0 < img.height * 0.01, y1 > img.height * 0.985
        bw, bh = x1 - x0, y1 - y0
        top = (0.17 * h + label.height * 0.72) if tall and label else h * 0.05     # where the animal's head may start
        room_w, room_h = (w * 1.04, h - top) if tall else (w * 0.58, h * 0.97)
        k = min(room_w / bw, room_h / bh)
        if tall and bh * k < h * 0.42:                       # a long, low animal: bigger, as far as its face stays in
            k = min(h * 0.42 / bh, 1.06 * w / bw)
        if not tall and cut_t and cut_b:                     # cut off above and below: it has to fill the height
            k = max(k, h * 1.01 / bh)
        nw, nh = max(1, round(img.width * k)), max(1, round(img.height * k))
        sx0, sx1, sy0, sy1 = x0 * k, x1 * k, y0 * k, y1 * k
        if tall:
            px = (w - (sx0 + sx1)) / 2
            px = -sx0 if cut_l and not cut_r else w - sx1 if cut_r and not cut_l else px
            py = h - sy1 if cut_b else min(h - sy1, top + (h * 0.86 - top - (sy1 - sy0)) / 2 - sy0)
            py = max(py, top - sy0)
        else:
            left = cut_l and not cut_r                       # the animal stands on the side where its body is cut off
            px = -sx0 - w * 0.005 if left else w - sx1 + w * 0.005 if cut_r else w * 0.985 - sx1
            if label:                                        # words reach over the face: the animal moves out a little
                over = (px + sx1) - (w - label.width) if left else label.width - (px + sx0)
                push = min(max(0.0, over - w * 0.1), 0.24 * (sx1 - sx0))
                px += -push if left else push
            py = h - sy1 if cut_b else -sy0 if cut_t else (h - (sy0 + sy1)) / 2
        px, py = round(px), round(py)
        animal, m = _pop(img).resize((nw, nh), Image.LANCZOS), mask.resize((nw, nh), Image.LANCZOS)
        full = Image.new("L", size, 0)
        full.paste(m, (px, py))
        centre = ((sx0 + sx1) / 2 + px, sy0 + py + (sy1 - sy0) * 0.35)
        out = _background(img, size, centre, glow, dark, dice[3] % 3 != 0, dice[4] / 40)
        quarter = full.resize((w // 4, h // 4))
        halo = ImageChops.lighter(quarter.filter(ImageFilter.GaussianBlur(w / 90)), quarter).resize(size, Image.BICUBIC)
        out.paste(_mix(glow, "#FFFFFF", 0.6), (0, 0), halo.point(lambda v: v * 200 // 255))
        line = _grow(full, max(w, h) // 190)
        if tall and cut_t:                                  # cut off at the top: it fades in, no straight edge
            y, deep = round(sy0 + py), h // 9
            fade = Image.new("L", size, 255)
            fade.paste(0, (0, 0, w, max(0, y)))
            fade.paste(Image.linear_gradient("L").resize((w, deep)), (0, y))
            full, line = ImageChops.multiply(full, fade), ImageChops.multiply(line, fade)
        out.paste("#FFFFFF", (0, 0), line)
        placed = Image.new("RGB", size)
        placed.paste(animal, (px, py))
        out.paste(placed, (0, 0), full)
    if label:
        if tall:
            at = ((w - label.width) // 2, int(h * 0.17 - label.height * 0.12))
        else:
            right = mask is not None and left
            at = (int(w - label.width - w * 0.005) if right else int(w * 0.005), (h - label.height) // 2)
        out.paste(label, at, label)
    return out


# ---------------------------------------------------------------- choosing the frame
def frames(clip: Path, query: str = "", most: int = 2) -> list[tuple[float, Image.Image]]:
    """The clip's best moments in full size: the animal big and surely seen, not at the picture's edge."""
    track = framing.analyse(clip, query)
    sure = framing.detector_on() and framing.expects_animal(query)       # a known animal must really be seen
    ranked = sorted(((max(conf, 0.1) * min(0.5, (b[2] - b[0]) * (b[3] - b[1])) * (0.6 if b[0] < 0.01 or b[2] > 0.99 else 1), t)
                     for t, b, conf in track["points"] if conf or not sure), reverse=True)
    took: list[tuple[float, float]] = []
    for s, t in ranked:
        if all(abs(t - o) > track["dur"] / 5 for _, o in took):
            took.append((s, t))
        if len(took) == most:
            break
    out = []
    for s, t in took:
        r = subprocess.run([ffmpeg(), "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(clip), "-frames:v", "1",
                            "-f", "image2pipe", "-c:v", "png", "-"], capture_output=True)
        if r.stdout:
            import io
            # every clip's best frame comes before any clip's second one, so the viewer sees all the animals
            out.append((s - len(out), Image.open(io.BytesIO(r.stdout)).convert("RGB")))
    return out


def best(pictures: list[tuple[float, Image.Image]], query: str = "") -> tuple[Image.Image, Image.Image | None]:
    """The strongest picture and its cut-out. The free AI viewer names the best faces first; a face it liked only loses
    when the animal cannot be cut out. Without the viewer the measured score decides."""
    order = [img for _, img in sorted(pictures, key=lambda p: -p[0])]
    liked = ask_viewer(order[:SHOWN], query) if len(order) > 1 else []
    faces = [(img, mask) for i in liked if score(img := order[i], mask := cutout(img)) > 0]
    if faces:                                               # the whole head before one that is cut off at the top
        return min(faces, key=lambda p: _box(p[1])[1] < p[0].height * 0.01)
    done = [(img, cutout(img)) for img in order[:CUT_FRAMES]]
    return max(done, key=lambda p: score(*p))


def _sheet(pictures: list[Image.Image]) -> bytes:
    """The pictures side by side with big numbers, for one single question."""
    import io
    sheet = Image.new("RGB", (4 * 400, -(-len(pictures) // 4) * 400))
    d, f = ImageDraw.Draw(sheet), ImageFont.truetype(str(FONTS / "anton.ttf"), 60)
    for i, img in enumerate(pictures):
        x, y = i % 4 * 400, i // 4 * 400
        small = ImageOps.contain(img, (396, 396))
        sheet.paste(small, (x, y))
        d.text((x + 10, y), str(i + 1), font=f, fill="#FFE100", stroke_width=5, stroke_fill="#000000")
    out = io.BytesIO()
    sheet.save(out, "JPEG", quality=85)
    return out.getvalue()


def ask_viewer(pictures: list[Image.Image], query: str = "") -> list[int]:
    """The pictures with the best faces, best first. One request to the free AI viewer (src/match.py) per video;
    [] = no answer or no face."""
    try:
        from src.llm import extract_json
        from src.match import _ask, _chat
        jpg, text = _sheet(pictures), VIEWER.format(n=len(pictures))
        if query:
            text += f"\nThe video is about: {query}. Prefer that animal; another one only if its face cannot be seen in any frame."

        def question(model: str, url: str, key: str) -> list[int]:
            named = [int(x) - 1 for x in extract_json(_chat(url, key, model, text, jpg))["best"]]
            return [i for i in dict.fromkeys(named) if 0 <= i < len(pictures)][:3]
        liked = _ask(question, "the thumbnail frames") or []
        print(f"[thumb] the viewer likes {[i + 1 for i in liked]} of {len(pictures)}")
        return liked
    except Exception as exc:  # noqa: BLE001
        print(f"[thumb] no viewer: {str(exc)[:140]}")
        return []


def make(clips: list[Path], text: str, out: Path, size: tuple[int, int], query: str = "", seed: str = "",
         playful: bool = False, photos: list[Path] | None = None) -> Path | None:
    """The thumbnail of a video made of `clips` and `photos` (src/real.py); None (and YouTube's own thumbnail) when anything goes wrong."""
    try:
        pictures = [p for c in clips for p in frames(c, query)]
        for i, f in enumerate(photos or []):                # the real animal: before every clip of another one
            with Image.open(f) as im:
                pictures.append((2.0 - i / 10, im.convert("RGB")))
        if not pictures:
            return None
        compose(*best(pictures, query), text, size, seed, playful).save(out, quality=92)
        print(f"[thumb] {out.name}: '{text}' from {len(pictures)} frames")
        return out
    except Exception as exc:  # noqa: BLE001  (a thumbnail must never stop a video)
        print(f"[thumb] skipped: {str(exc)[:200]}")
        return None
