"""Real wildlife footage from free licensed libraries.

1. Pexels videos  (PEXELS_API_KEY, Pexels License: free for commercial use, no attribution needed)
2. Pixabay videos (PIXABAY_API_KEY, Pixabay Content License: same)
0. Hand-picked cuts of public-domain films (content/free_films.json), for animals stock libraries barely have
3. Wikimedia Commons (no key; only CC0/CC-BY/CC-BY-SA clips, credited in the description)

Every clip ID is remembered in data/seen_clips.json so the same shot is not reused for 60 days.
"""
from __future__ import annotations

import json
import os
import random
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

from src.common import DATA, ROOT, WORK, load_json, save_json

FILMS = ROOT / "content" / "free_films.json"
SEEN = DATA / "seen_clips.json"
CLIPS = WORK / "clips"
CLIPS.mkdir(parents=True, exist_ok=True)
UA = {"User-Agent": "WildPactBot/1.0 (https://github.com/malikasad079/wild-pact; low-volume, 1 video/day)"}
USER_AGENT = ["-user_agent", UA["User-Agent"]]          # for ffmpeg, web addresses only
MAX_BYTES = 80 * 1024 * 1024
MAX_SECONDS = 120               # a clip that trickles in would hold up the whole video
again_for: set[str] = set()      # clips of the faulty video that this run makes again (pipeline --replace)


def _get_json(url: str, headers: dict | None = None) -> dict:
    req = urllib.request.Request(url, headers={**UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _seen() -> dict:
    """Every clip that was in one of our videos, or was refused for one. Kept for good: a clip is never shown in a second
    video (Asad, 25 Dec 2026), only in the remake of a video that had a problem."""
    return {k: v for k, v in load_json(SEEN, {}).items() if k not in again_for}


def mark_used(clip_ids: list[str]) -> None:
    data = load_json(SEEN, {})
    for cid in clip_ids:
        data[cid] = time.time()
    save_json(SEEN, data)


def search_films(query: str) -> list[dict]:
    """Shots of this animal from public-domain films. The cut is part of the address (#t=start,end)."""
    words = {w.rstrip("s").replace("huskie", "husky") for w in query.lower().split()}
    out = []
    for f in load_json(FILMS, {}).get("films", []):
        if not words & set(f["asked_for"]):
            continue
        out += [{"id": f"{f['id']}-{int(a)}", "url": f"{f['url']}#t={a},{b}", "text": f"{f['animal']}: {text}", "w": f["w"], "h": f["h"],
                 "dur": round(b - a, 1), "credit": f["credit"], "page": f["page"], "license": f["license"]} for a, b, text, *_ in f["cuts"]]
    return out


def film_moment(number: int, query: str) -> dict:
    """A cut chosen by hand in a script: "[film 897]" is the cut that starts at second 897, framed as the list says."""
    for f in load_json(FILMS, {}).get("films", []):
        for a, b, text, *at in f["cuts"]:
            if int(a) == number:
                clip = next(c for c in search_films(f["asked_for"][0]) if c["id"] == f"{f['id']}-{number}")
                return {"clip": {**clip, "query": query}, "start": 0.0, "end": round(b - a, 1), "action": text,
                        **({"at": at[0], "exact": True} if at else {})}
    raise ValueError(f"there is no film cut {number} in content/free_films.json")


def _download_cut(clip: dict, dest: Path) -> Path | None:
    """Only the wanted seconds of a long film, without its sound (narration, music)."""
    import subprocess
    from src.common import ffmpeg
    url, cut = clip["url"].split("#t=")
    a, b = map(float, cut.split(","))
    try:
        subprocess.run([ffmpeg(), "-loglevel", "error", "-y", *USER_AGENT, *(["-ss", str(a)] if a else []), "-i", url,
                        "-t", f"{b - a:.2f}", "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p", str(dest)],
                       check=True, capture_output=True, timeout=MAX_SECONDS)
        return dest
    except Exception as exc:  # noqa: BLE001
        print(f"[footage] film cut failed {clip['id']}: {(getattr(exc, 'stderr', b'') or str(exc).encode())[-200:]!r}")
        dest.unlink(missing_ok=True)
        return None


def search_pexels(query: str, portrait: bool) -> list[dict]:
    key = os.getenv("PEXELS_API_KEY")
    if not key:
        return []
    q = urllib.parse.urlencode({"query": query, "per_page": 30, "size": "medium",
                                **({"orientation": "portrait"} if portrait else {"orientation": "landscape"})})
    try:
        data = _get_json(f"https://api.pexels.com/videos/search?{q}", {"Authorization": key})
    except Exception as exc:  # noqa: BLE001
        print(f"[footage] pexels '{query}': {exc}")
        return []
    out = []
    for v in data.get("videos", []):
        files = [f for f in v.get("video_files", []) if f.get("file_type") == "video/mp4" and f.get("height")]
        if not files:
            continue
        target = 1920 if portrait else 1080
        files.sort(key=lambda f: abs(max(f["height"], f["width"]) - target * (1 if portrait else 16 / 9)))
        best = files[0]
        out.append({"id": f"pexels-{v['id']}", "url": best["link"], "text": v.get("url", ""), "w": best["width"], "h": best["height"],
                    "dur": v.get("duration", 0), "credit": v.get("user", {}).get("name", "Pexels"),
                    "page": v.get("url", ""), "license": "Pexels License"})
    return out


# Pixabay key is SHARED with the owner's other channels: stay far below its free limit
# (100 requests / 60 s). Results are cached 24 h (Pixabay's own rule), at most MAX_PIXABAY_CALLS
# live searches per run, >= 2 s apart, and the first 429 switches Pixabay off for the rest of the run.
SEARCH_CACHE = DATA / "pixabay_cache.json"
MAX_PIXABAY_CALLS = int(os.getenv("MAX_PIXABAY_CALLS", "12"))
_pix = {"calls": 0, "last": 0.0, "blocked": False}


def search_pixabay(query: str, portrait: bool) -> list[dict]:
    key = os.getenv("PIXABAY_API_KEY")
    if not key:
        return []
    cache = load_json(SEARCH_CACHE, {})
    hit = cache.get(query.lower())
    if hit and time.time() - hit["t"] < 86400:
        data = hit["data"]
    else:
        if _pix["blocked"] or _pix["calls"] >= MAX_PIXABAY_CALLS:
            return []
        wait = 2.0 - (time.time() - _pix["last"])
        if wait > 0:
            time.sleep(wait)
        q = urllib.parse.urlencode({"key": key, "q": query, "per_page": 100, "safesearch": "true",
                                    "video_type": "film"})
        _pix["calls"] += 1
        _pix["last"] = time.time()
        try:
            data = _get_json(f"https://pixabay.com/api/videos/?{q}")
        except Exception as exc:  # noqa: BLE001
            if "429" in str(exc):
                _pix["blocked"] = True          # shared key is busy: back off for this run
            print(f"[footage] pixabay '{query}': {exc}")
            return []
        data = {"hits": [{**{k: h.get(k) for k in ("id", "duration", "user", "pageURL", "tags")},
                          "videos": {s: {k: v.get(k) for k in ("url", "width", "height", "size")}
                                     for s, v in (h.get("videos") or {}).items() if s in ("large", "medium", "small")}}
                         for h in data.get("hits", [])]}
        cache = {k: v for k, v in cache.items() if time.time() - v["t"] < 86400}
        cache[query.lower()] = {"t": time.time(), "data": data}
        save_json(SEARCH_CACHE, cache)
    out = []
    for h in data.get("hits", []):
        vids = h.get("videos", {})
        # 1080p first; a clip whose 1080p file is over the size limit is taken in 720p instead of being lost
        f = next((vids[s] for s in ("medium", "small", "large")
                  if vids.get(s, {}).get("url") and (vids[s].get("size") or 0) <= MAX_BYTES), None)
        if not f or not f.get("url"):
            continue
        out.append({"id": f"pixabay-{h['id']}", "url": f["url"], "w": f.get("width", 0), "h": f.get("height", 0),
                    "text": f"{h.get('tags', '')} {h.get('pageURL', '')}",
                    "dur": h.get("duration", 0), "credit": h.get("user", "Pixabay"),
                    "page": h.get("pageURL", ""), "license": "Pixabay Content License"})
    return out


def search_commons(query: str, portrait: bool) -> list[dict]:
    q = urllib.parse.urlencode({"action": "query", "format": "json", "generator": "search",
                                "gsrsearch": f"{query} filetype:video", "gsrnamespace": 6, "gsrlimit": 20,
                                "prop": "imageinfo", "iiprop": "url|size|extmetadata|mediatype",
                                "iiurlwidth": 1280})
    try:
        data = _get_json(f"https://commons.wikimedia.org/w/api.php?{q}")
    except Exception as exc:  # noqa: BLE001
        print(f"[footage] commons '{query}': {exc}")
        return []
    out = []
    for page in (data.get("query", {}).get("pages", {}) or {}).values():
        info = (page.get("imageinfo") or [{}])[0]
        lic = (info.get("extmetadata", {}).get("LicenseShortName", {}) or {}).get("value", "")
        if not any(ok in lic for ok in ("CC0", "CC BY", "Public domain", "CC-BY")) or "NC" in lic or "ND" in lic:
            continue
        if not info.get("width") or not info.get("url"):
            continue
        url = info["url"]
        if info.get("size", 0) > MAX_BYTES and "/commons/" in url:   # use Commons' own 720p transcode instead
            head, name = url.rsplit("/", 1)
            url = head.replace("/commons/", "/commons/transcoded/") + f"/{name}/{name}.720p.vp9.webm"
        artist = (info.get("extmetadata", {}).get("Artist", {}) or {}).get("value", "Wikimedia Commons")
        out.append({"id": f"commons-{page.get('pageid')}", "text": page.get("title", ""), "url": url, "w": info.get("width", 0),
                    "h": info.get("height", 0), "dur": float(info.get("duration", 0) or 0),
                    "credit": re.sub("<[^>]+>", "", artist)[:60], "page": info.get("descriptionurl", ""),
                    "license": lic})
    return out


PEOPLE = re.compile(r"\b(man|men|woman|women|person|people|girl|boy|child|children|kid|kids|family|father|mother|"
                    r"dad|mom|human|fitness|workout|gym|athlete|exercise|kettlebell|dumbbell|bodybuilder|muscular|barbell|couple|portrait|tourist|hand|hands|selfie|toy|cartoon|animation|3d|render)\b", re.I)


GENERIC = {"baby", "young", "wild", "mother", "closeup", "close", "up", "running", "walking", "flying", "swimming",
           "waiting", "jumping", "standing", "lying", "sleeping", "eating", "underwater", "slow", "motion", "macro",
           "night", "herd", "pack", "group", "two", "big", "small", "little", "old", "face", "portrait", "shot"}


HABITAT = {"river", "stream", "ocean", "sea", "beach", "waves", "water", "forest", "jungle", "rainforest", "mountain",
           "mountains", "snow", "snowstorm", "ice", "sky", "stars", "island", "tropical", "savanna", "serengeti",
           "tundra", "desert", "grass", "field", "lake", "fjord", "station", "train", "city", "countryside", "english",
           "sunset", "sunrise", "night", "fog", "hot", "spring", "flower", "reef", "coral", "deep", "arctic",
           "antarctica", "galapagos", "ship", "underwater"}
FOOD = re.compile(r"\b(food|sushi|dish|plate|meal|cooking|cooked|cook|kitchen|restaurant|fillet|grilled|fried|"
                  r"recipe|dinner|lunch|salad|menu|seafood|meat|market|steak|fork|rose|roses|flower|flowers|"
                  r"garden|petal|petals|bouquet|fishing|angler|rod|reel|bait|hook|pink|colour|color)\b", re.I)


def relevant(clip: dict, query: str) -> bool:
    """Clip must actually show the animal (its name in tags/URL) and no people, toys or CGI."""
    text = clip.get("text", "").lower().replace("-", " ")
    if not text:
        return clip["id"].startswith("commons-")
    text = re.sub(r"[_.]", " ", text)
    if re.search(r"\bgoats?\b", text):
        text = re.sub(r"\bkids?\b", "", text)               # a kid is a young goat here, not a child
    if PEOPLE.search(text):
        return False
    if FOOD.search(text):                                   # "salmon" must never find sushi
        return False
    words = [w for w in query.lower().split() if w not in GENERIC] or query.lower().split()[:1]
    if clip["id"].startswith("commons-"):                   # titles come in every language: the picture check decides
        return True
    animals = [w for w in words if w not in HABITAT]        # "salmon river" needs salmon, not just a river
    return any(w.rstrip("s") in text for w in (animals or words))   # "akita dog" accepts a clip tagged "dog"


def find_clips(query: str, portrait: bool, need: int = 1, exclude: set[str] | None = None) -> list[dict]:
    """Up to `need` unused clips for a query; falls back to broader words (animal name only)."""
    exclude = (exclude or set()) | set(_seen())
    queries = [query]
    first = query.split()[0]
    if first != query:
        queries.append(first)
    for q in queries:
        found: list[dict] = []
        for search in (lambda: search_films(q) + search_pexels(q, portrait) + search_pixabay(q, portrait), lambda: search_commons(q, portrait)):
            found = [c for c in search() if c["id"] not in exclude and 2.4 <= (c["dur"] or 5) <= 120 and relevant(c, q)]
            if found:                 # Wikimedia Commons only when the others have nothing new
                break
        random.shuffle(found)
        # prefer clips already in the right orientation and at least 720p
        # best match first ("border collie" before just "collie"), then the right orientation
        words = [w.rstrip("s") for w in q.lower().split()]
        found.sort(key=lambda c: (-sum(w in c.get("text", "").lower() for w in words),
                                  (c["h"] > c["w"]) != portrait, min(c["w"], c["h"]) < 720))
        if found:
            return found[:need]
    return []                         # callers tell about another animal


def download(clip: dict) -> Path | None:
    ext = ".mp4" if "#t=" in clip["url"] else ".webm" if ".webm" in clip["url"].lower() else ".mp4"
    dest = CLIPS / f"{clip['id']}{ext}"
    if dest.exists() and dest.stat().st_size > 10000:
        return dest
    if "#t=" in clip["url"]:
        return _download_cut(clip, dest)
    if clip["id"].startswith("commons-"):
        time.sleep(3)                     # Wikimedia asks bots to go slowly
    try:
        req = urllib.request.Request(clip["url"], headers=UA)
        with urllib.request.urlopen(req, timeout=60) as r, open(dest, "wb") as f:
            size, end = 0, time.time() + MAX_SECONDS
            while chunk := r.read(1 << 20):
                size += len(chunk)
                if size > MAX_BYTES:
                    raise IOError("clip too large")
                if time.time() > end:
                    raise IOError("download too slow")
                f.write(chunk)
        return dest
    except Exception as exc:  # noqa: BLE001
        print(f"[footage] download failed {clip['id']}: {exc}")
        dest.unlink(missing_ok=True)
        return None
