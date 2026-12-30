"""The real animal of a true story: free photographs of Wojtek, Simon or Reckless themselves, instead of a clip of any bear, cat or horse.

    [photo wojtek-1]    after a line of a script: exactly this photograph from content/real_photos.json

Every photograph in the list was picked by hand, and its page says that it is public domain, CC0, CC BY or CC BY-SA. It is
never coloured or changed; only a wide one loses a little at its sides. All are credited in the description. One that can't be loaded costs nothing: the
line gets a clip, as before.
"""
from __future__ import annotations

import subprocess
import time
import urllib.request
from pathlib import Path

from src.common import ROOT, WORK, ffmpeg, load_json

PHOTOS = ROOT / "content" / "real_photos.json"
FREE = ("public domain", "cc0", "cc by", "no known copyright")
ZOOM = 0.07                      # how far the camera moves in on a photograph, or back out


def photo(name: str) -> dict:
    for p in load_json(PHOTOS, {}).get("photos", []):
        if p["id"] == name:
            words = p["license"].lower().replace("-", " ")
            if not words.startswith(FREE) or " nc" in words or " nd" in words:
                raise ValueError(f"photo {name}: '{p['license']}' does not allow us to use it")
            return p
    raise ValueError(f"there is no photo '{name}' in content/real_photos.json")


def _load(p: dict, out: Path) -> bool:
    from PIL import Image, ImageOps

    from src.footage import UA
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(p["url"], headers=UA), timeout=60) as r:
                out.write_bytes(r.read(40 * 1024 * 1024))
            with Image.open(out) as im:
                img = ImageOps.exif_transpose(im).convert("RGB")
            if p.get("crop"):                             # a photograph glued on an archive card
                box = p["crop"]
                img = img.crop((round(box[0] * img.width), round(box[1] * img.height), round(box[2] * img.width), round(box[3] * img.height)))
            img.thumbnail((2400, 2400))
            img.save(out, "JPEG", quality=94)
            return True
        except Exception as exc:  # noqa: BLE001
            print(f"[real] {p['id']} (try {attempt + 1}): {str(exc)[:160]}")
            time.sleep(3 * attempt)
    out.unlink(missing_ok=True)
    return False


def fetch(script: dict) -> int:
    """Gives every line with a "photo" its picture. Returns how many lines show the real animal."""
    if not any(x.get("photo") for x in script.get("lines") or []):
        return 0
    work, got = WORK / script["slug"], {}
    for x in script["lines"]:
        name = x.get("photo")
        if not name:
            continue
        if name not in got:
            p, out = photo(name), work / f"real_{name}.jpg"
            work.mkdir(parents=True, exist_ok=True)
            got[name] = (p, out) if _load(p, out) else None
        if got[name]:
            x["picture"], x["real"], x["at"] = str(got[name][1]), True, got[name][0].get("at", 0.5)
            x["label"] = "Photo of another animal" if got[name][0].get("other_animal") else "Real photo"
            x.pop("scene", None)
    script["photos"] = [{k: p[k] for k in ("id", "shows", "credit", "license", "page", "other_animal") if k in p} for p, _ in filter(None, got.values())]
    return sum(1 for x in script["lines"] if x.get("real"))


def about(photos: list[dict]) -> str:
    """One honest sentence for the description: whom the photographs show."""
    others = sum(1 for p in photos if p.get("other_animal"))
    if others == len(photos):
        return "The photographs are real, but show other animals in the same situation."
    return "The photographs show the real animal." if not others else "Most photographs show the real animal, some show others in the same situation."


def show(img: Path, w: int, h: int, out: Path, move: int, frames: int, at: float = 0.5,
         label: str = "") -> None:
    """The photograph as wide as the screen, slowly closer (or back), in front of its own blurred, darker enlargement.
    `at`: where the animal is, 0 = left, 1 = right."""
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps

    from src.illustrate import mark
    with Image.open(img) as im:
        pic = im.convert("RGB")
    back = ImageOps.fit(pic, (w // 4, h // 4)).filter(ImageFilter.GaussianBlur(12)).resize((w, h), Image.BICUBIC)
    back = ImageEnhance.Brightness(back).enhance(0.45)
    # a wide photograph would be a thin strip on a phone: it may lose up to 38% of its width, never the animal
    iw, ih = pic.size
    if iw / ih > 1.25 * w / h:
        keep = max(0.62, 1.0 * w / h * ih / iw)
        left = min(max(0.0, at - keep / 2), 1 - keep)
        pic = pic.crop((round(iw * left), 0, round(iw * (left + keep)), ih))
    scale = min(w / pic.width, h / pic.height)
    big = pic.resize((round(pic.width * scale), round(pic.height * scale)), Image.LANCZOS)
    p = subprocess.Popen([ffmpeg(), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", "30",
                          "-i", "-", "-vf", f"setsar=1{mark(label, h)},format=yuv420p", "-c:v", "libx264", "-preset", "veryfast", "-crf", "17",
                          str(out)], stdin=subprocess.PIPE)
    x0, y0 = (w - big.width) / 2, (h - big.height) / 2
    for i in range(frames):
        t = i / max(1, frames - 1)
        z = 1 + ZOOM * (t if move % 2 == 0 else 1 - t)
        # one transform for picture and place, so the move is smooth to a fraction of a pixel
        fw, fh = big.width * z, big.height * z
        ox, oy = x0 - (fw - big.width) / 2, y0 - (fh - big.height) / 2
        frame = back.copy()
        box = (max(0, round(ox)), max(0, round(oy)), min(w, round(ox + fw)), min(h, round(oy + fh)))
        size = (box[2] - box[0], box[3] - box[1])
        frame.paste(big.transform(size, Image.AFFINE, (1 / z, 0, (box[0] - ox) / z, 0, 1 / z, (box[1] - oy) / z), Image.BILINEAR), box[:2])
        p.stdin.write(frame.tobytes())
    p.stdin.close()
    if p.wait():
        raise RuntimeError(f"photo not rendered: {img.name}")
