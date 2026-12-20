"""Shot check: does this clip actually show an animal? (free, Cloudflare Workers AI ResNet-50)

Stock search tags are loose: a "collie" search returned a harbour, an empty forest and beach toys. Professional
channels never cut away to random scenery, so every downloaded clip gets two frames classified; a clip whose
frames show no animal at all (ImageNet classes 0-397) is dropped before it reaches the edit.

Fails open: no keys, a network error or the daily budget used up -> the clip is kept, like before.
"""
from __future__ import annotations

import json
import os
import subprocess
import urllib.request
from pathlib import Path

from src.common import ROOT, duration, ffmpeg

_LIST = json.loads((ROOT / "content" / "imagenet_animals.json").read_text(encoding="utf-8"))["animals"]
ANIMALS = set(_LIST)
# when the search names one of these, the frame must show that family, not just "an animal"
GROUPS = [
    (r"dog|pupp|collie|akita|husky|terrier|shepherd|retriever|labrador|yorkie|hound|poodle|corgi", set(_LIST[151:269])),
    (r"\bcats?\b|kitten|kitty", set(_LIST[281:286])),
    (r"\bgoats?\b|\bsheep\b|\blamb", set(_LIST[345:354])),
]
MAX_CALLS = int(os.getenv("MAX_VISION_CALLS", "240"))     # 3 frames per clip; ResNet is a tiny slice of the free tier
MIN_SCORE = 0.08
_state = {"calls": 0, "off": False}
_cache: dict[str, bool] = {}


def _labels(jpg: bytes) -> list[tuple[str, float]] | None:
    acc, tok = os.getenv("CF_ACCOUNT_ID"), os.getenv("CF_API_TOKEN")
    if not (acc and tok) or _state["off"] or _state["calls"] >= MAX_CALLS:
        return None
    _state["calls"] += 1
    url = f"https://api.cloudflare.com/client/v4/accounts/{acc.strip()}/ai/run/@cf/microsoft/resnet-50"
    try:
        req = urllib.request.Request(url, data=jpg, method="POST", headers={
            "Authorization": f"Bearer {tok.strip()}", "Content-Type": "application/octet-stream"})
        with urllib.request.urlopen(req, timeout=40) as r:
            res = json.loads(r.read().decode())
        return [(str(x.get("label", "")).lower().replace("_", " "), float(x.get("score", 0)))
                for x in res.get("result") or []]
    except Exception as exc:  # noqa: BLE001
        print(f"[vision] off for this run: {str(exc)[:140]}")
        _state["off"] = True                                # one failure: stop asking, keep every clip
        return None


def is_animal(label: str) -> bool:
    label = label.lower().strip()
    return label in ANIMALS or any(part.strip() in ANIMALS for part in label.split(","))


def _wanted(query: str) -> set[str] | None:
    import re
    for pat, labels in GROUPS:
        if re.search(pat, query.lower()):
            return labels
    return None


def shows_animal(clip: Path, query: str = "") -> bool:
    """True if at least 2 of 3 frames across the clip show an animal of the searched family (or the check is off).
    Shots start at a random point, so one good frame is not enough: harbours and empty roads slipped through."""
    key = f"{clip}|{query}"
    if key in _cache:
        return _cache[key]
    wanted = _wanted(query)
    d = duration(clip) or 4.0
    verdicts = []
    for at in (0.15, 0.5, 0.85):
        r = subprocess.run([ffmpeg(), "-loglevel", "error", "-ss", f"{d * at:.2f}", "-i", str(clip), "-frames:v", "1",
                            "-vf", "scale=384:-2", "-f", "image2pipe", "-c:v", "mjpeg", "-q:v", "4", "-"],
                           capture_output=True)
        if r.returncode or not r.stdout:
            continue
        labels = _labels(r.stdout)
        if labels is None:
            _cache[key] = True
            return True
        hit = [(lab, s) for lab, s in labels[:5] if s >= MIN_SCORE and is_animal(lab)
               and (wanted is None or lab in wanted or any(p.strip() in wanted for p in lab.split(",")))]
        verdicts.append(bool(hit))
        if sum(verdicts) >= 2 or verdicts.count(False) >= 2:
            break
    ok = sum(verdicts) >= 2 or not verdicts or (len(verdicts) == 1 and verdicts[0])
    if not ok:
        print(f"[vision] dropped {clip.name} for '{query}': {'no ' + query if wanted else 'no animal'} in frame")
    _cache[key] = ok
    return ok
