"""What do the top animal channels do that we do not? Part of every nightly review, without Claude.

1. The newest 50 uploads of ~30 animal channels with many millions of views (config "topChannels", plus the channels behind
   the public hits in data/viral_hits.json) are read through the API: ~70 of the 10,000 free units.
2. A video counts as BIG when it got twice what its own channel usually gets, so a huge channel's fame does not count,
   only what this one video did differently. Big and usual videos of the same channel are compared trait by trait
   (length, wording of the title, who is in it, what the thumbnail shows); only clear differences are kept.
3. The same traits are counted in our own videos. Where the big videos do something and we do not (or the other way round),
   that is a weakness.
   What was read is remembered, so the comparison rests on more videos every night. No clear difference = nothing is claimed.
4. One free LLM request turns the measured differences into instructions for the next scripts. It is not asked when nothing
   was measured: on 30 Dec 2026 it then made up weaknesses and told us to open with "You won't believe".
   -> data/rivals.json: every script and title prompt reads it (brief), and the choice of the animal leans to it (favour).

The spoken words of other channels cannot be read through the API, so nothing here claims to know their openings. Their
titles, scripts and clips are never copied.
"""
from __future__ import annotations

import math
import re
import statistics
import subprocess
import tempfile
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.common import CONFIG, DATA, ffmpeg, load_json, save_json

STUDY = DATA / "rivals.json"
BIG, USUAL = 2.0, 1.0                 # times the channel's own median
RIPE, OLD = timedelta(days=4), timedelta(days=540)
SHORT = 180                           # seconds
MIN_CHANNEL, MIN_VIDEOS = 8, 25       # ripe videos per channel; big videos before a trait is judged
CLEAR, DIFFERENT, BEHIND = 2.4, 8, 12 # z value; points between big and usual; points we may be off
MIN_VIEWS = 20_000_000                # a "top channel"
POOL = 45
PICTURES, KEEP_PICTURES = 12, 900     # thumbnails looked at per night (one free request), and remembered
OURS = 15                             # our newest videos: a corrected weakness must be able to disappear
PEOPLE = r"\b(man|woman|men|women|boy|girl|guy|people|human|humans|family|owner|kid|child|baby girl|farmer|ranger|diver|fisherman)\b"

# trait: (kinds of video, test, what it is, instruction to do it, instruction to do less of it)
TRAITS = {
    "under_20s": ("short", lambda v: v["seconds"] <= 20, "last 20 seconds or less", "tell it as short as the story allows", "take more than 20 seconds"),
    "20_to_40s": ("short", lambda v: 20 < v["seconds"] <= 40, "last 21 to 40 seconds", "stay between 21 and 40 seconds", "do not settle on 21 to 40 seconds"),
    "over_40s": ("short", lambda v: v["seconds"] > 40, "last more than 40 seconds", "use the full length for a complete story", "stay under 40 seconds"),
    "over_10min": ("long", lambda v: v["seconds"] >= 600, "last 10 minutes or more", "make the long video longer than 10 minutes", "keep the long video under 10 minutes"),
    "short_title": ("both", lambda v: len(v["title"]) <= 40, "have a title of 40 characters or less", "keep the title under 40 characters", "use a title longer than 40 characters that tells the situation"),
    "long_title": ("both", lambda v: len(v["title"]) > 65, "have a title longer than 65 characters", "tell the whole situation in the title", "keep the title under 65 characters"),
    "question": ("both", lambda v: "?" in v["title"], "ask a question in the title", "ask in the title the question the video answers", "state it in the title, do not ask"),
    "number": ("both", lambda v: bool(re.search(r"\d", v["title"])), "have a number in the title", "put a true number in the title", "leave numbers out of the title"),
    "emoji": ("both", lambda v: bool(EMOJI.search(v["title"])), "have an emoji in the title", "end the title with one fitting emoji", "leave emojis out of the title"),
    "two_steps": ("both", lambda v: bool(re.search(r"[.!?…]\s+\S+ \S+|\bthen\b|\buntil\b|\bbut\b|\.\.\.", v["title"], re.I)),
                  "tell a situation and its turn in the title", "give the title a situation and a turn (this happened, then that)", "say one plain thing in the title"),
    "this_animal": ("both", lambda v: bool(re.match(r"(this|the|a|an|these|when)\b", v["title"], re.I)),
                    "start the title with \"this\", \"when\", \"the\" or \"a\"", "start the title like a story: \"This elephant ...\", \"When a ...\"", "do not start the title with \"this\", \"when\", \"the\" or \"a\""),
    "you": ("both", lambda v: bool(re.search(r"\b(you|your|you're)\b", v["title"], re.I)), "speak to the viewer (\"you\") in the title", "speak to the viewer in the title", "leave \"you\" out of the title"),
    "people": ("both", lambda v: bool(re.search(PEOPLE, v["title"], re.I)), "have a person next to the animal in the title", "choose stories in which an animal and a person meet, and say so in the title", "keep people out of the title, the animal is the subject"),
    "baby": ("both", lambda v: bool(re.search(r"\b(bab(y|ies)|cubs?|pupp(y|ies)|kittens?|calf|calves|chicks?|newborn|mother|mom|mama)\b", v["title"], re.I)),
             "are about a baby animal or a mother", "choose stories about a baby animal or a mother", "choose fewer baby animals"),
    "friends": ("both", lambda v: bool(re.search(r"\b(friend\w*|together|love[sd]?|bond|protect\w*|sav(e[sd]?|ing)|help\w*|hero|reunit\w*|loyal\w*)\b", v["title"], re.I)),
                "are about friendship, help or loyalty", "choose stories about friendship, help or loyalty", "choose fewer friendship stories"),
    "danger": ("both", lambda v: bool(re.search(r"\b(vs\.?|attack\w*|hunt\w*|chas\w+|escap\w*|surviv\w*|danger\w*|deadl\w+|fight\w*|battle|predators?)\b", v["title"], re.I)),
               "are about danger, a chase or an escape", "choose stories with a danger the animal gets out of", "choose fewer danger and hunting stories"),
    "clever": ("both", lambda v: bool(re.search(r"\b(smart\w*|clever|genius|intelligen\w*|learn\w*|trick\w*|solv\w*|remember\w*)\b", v["title"], re.I)),
               "are about a clever animal", "choose stories about a clever animal", "choose fewer clever-animal stories"),
    "funny": ("both", lambda v: bool(re.search(r"\b(funny|hilarious|silly|laugh\w*|comedy|drama\w*)\b|😂|🤣", v["title"], re.I)),
              "are funny", "make it funny", "tell it straight, not as a joke"),
    # from the thumbnail, read by a free vision model
    "pic_face": ("both", lambda v: v["pic"]["face"], "show a big animal face in the thumbnail", "open on and use as thumbnail a big, clear animal face", "show the whole animal and what it does, not only a face"),
    "pic_person": ("both", lambda v: v["pic"]["person"], "show a person with the animal in the thumbnail", "show an animal and a person together in the first picture", "keep people out of the first picture"),
    "pic_two": ("both", lambda v: v["pic"]["two"], "show two or more animals in the thumbnail", "show two animals together in the first picture", "show one animal in the first picture"),
    "pic_text": ("both", lambda v: v["pic"]["text"], "have big words in the thumbnail", "put 2 to 4 big words on the first picture", "keep words off the first picture"),
    "pic_action": ("both", lambda v: v["pic"]["action"], "show an animal in fast action in the thumbnail", "open on the fastest, most dramatic movement", "open on a calm, clear moment"),
}
CLICKBAIT = re.compile(r"won.t believe|shock(?:ing|ed)|mind.?blow|insane|crazy|goes wrong", re.I)
EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF]")
ANIMALISH = re.compile(r"\banimals?\b|\bwildlife\b|\bpets?\b|\bspecies\b|\bcreatures?\b", re.I)


# ---------------------------------------------------------------- reading YouTube
MEMORY = ("id", "channel", "title", "seconds", "type", "views", "seen")


def _seconds(iso: str) -> int:
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    d, h, mi, s = (int(x or 0) for x in m.groups()) if m else (0, 0, 0, 0)
    return d * 86400 + h * 3600 + mi * 60 + s


def clean(title: str) -> str:
    """Without hashtags and without our own " | Keyword" ending, which says nothing about the idea."""
    return re.sub(r"\s+", " ", re.sub(r"#\S+", "", title).split(" | ")[0]).strip()


def _usable(item: dict) -> bool:
    from src.studio import _animal_in
    from src.weekly import BAIT, NOT_REAL, _latin
    s = item["snippet"]
    title = clean(s["title"])
    return (len(title) >= 8 and _latin(title) and not BAIT.search(title) and not NOT_REAL.search(s["title"])
            and (s.get("categoryId") == "15" or bool(_animal_in(title) or ANIMALISH.search(title))))


def _channels(yt, known: dict) -> dict:
    """{channel id: {name, views, subs, uploads}}: ours to learn from, biggest first."""
    ids = {**load_json(DATA / "competitor_ids.json", {}), **known.get("handles", {})}
    for handle in CONFIG.get("topChannels", []):
        if handle not in ids:                                # one unit, once; a handle that is gone is not asked again
            got = yt.channels().list(part="id", forHandle=handle).execute().get("items", [])
            ids[handle] = got[0]["id"] if got else ""
    known["handles"] = {h: ids[h] for h in CONFIG.get("topChannels", [])}
    want = list(dict.fromkeys([c for c in known["handles"].values() if c] + list(known.get("channels", {}))))
    hits = [h["id"] for h in load_json(DATA / "viral_hits.json", [])][:50]
    if hits:
        want += [v["snippet"]["channelId"] for v in yt.videos().list(part="snippet", id=",".join(hits)).execute().get("items", [])]
    want = [c for c in dict.fromkeys(want) if c != CONFIG["channelId"] and c not in known.get("no_use", [])]
    out = {}
    for i in range(0, len(want), 50):
        for c in yt.channels().list(part="snippet,statistics,contentDetails", id=",".join(want[i:i + 50]), maxResults=50).execute().get("items", []):
            views = int(c["statistics"].get("viewCount", 0))
            if views >= MIN_VIEWS:
                out[c["id"]] = {"name": c["snippet"]["title"], "views": views, "subs": int(c["statistics"].get("subscriberCount", 0)),
                                "uploads": c["contentDetails"]["relatedPlaylists"]["uploads"]}
    named = set(known["handles"].values())
    return dict(sorted(out.items(), key=lambda kv: (kv[0] not in named, -kv[1]["views"]))[:POOL])


def _uploads(yt, cid: str, playlist: str, now: datetime) -> tuple[list[dict], float]:
    """(ripe animal videos, share of all uploads that is usable)."""
    ids = [i["contentDetails"]["videoId"] for i in
           yt.playlistItems().list(part="contentDetails", playlistId=playlist, maxResults=50).execute().get("items", [])]
    items = yt.videos().list(part="snippet,statistics,contentDetails", id=",".join(ids)).execute().get("items", []) if ids else []
    out, usable = [], 0
    for v in items:
        if not _usable(v):
            continue
        usable += 1
        age, secs = now - datetime.fromisoformat(v["snippet"]["publishedAt"].replace("Z", "+00:00")), _seconds(v["contentDetails"].get("duration", ""))
        if RIPE <= age <= OLD and secs and "viewCount" in v["statistics"]:
            out.append({"id": v["id"], "channel": cid, "title": clean(v["snippet"]["title"]), "seconds": secs,
                        "type": "short" if secs <= SHORT else "long", "views": int(v["statistics"]["viewCount"])})
    return out, usable / len(items) if items else 0.0


def measure(videos: list[dict]) -> list[dict]:
    """Adds "times": views against the usual video of the same channel and type. Too small groups are left out."""
    groups = defaultdict(list)
    for v in videos:
        groups[v["channel"], v["type"]].append(v)
    out = []
    for group in groups.values():
        usual = statistics.median(v["views"] for v in group)
        if len(group) >= MIN_CHANNEL and usual >= 1000:
            out += [{**v, "times": round(v["views"] / usual, 2)} for v in group]
    return out


# ---------------------------------------------------------------- pictures
def _look(videos: list[dict]) -> dict[str, dict]:
    """What the thumbnails show, for one sheet of videos. {} when nobody could look."""
    from src import match
    from src.llm import extract_json
    with tempfile.TemporaryDirectory() as tmp:
        got = []
        for v in videos[:PICTURES]:
            path = Path(tmp) / f"{len(got)}.jpg"
            try:
                with urllib.request.urlopen(f"https://i.ytimg.com/vi/{v['id']}/hqdefault.jpg", timeout=20) as r:
                    path.write_bytes(r.read())
                got.append((v["id"], path))
            except Exception as exc:  # noqa: BLE001
                print(f"[rivals] no thumbnail of {v['id']}: {str(exc)[:80]}")
        if len(got) < 2:
            return {}
        cells = ";".join(f"[{i}:v]scale=320:240,drawtext=text='{i + 1}':x=8:y=6:fontsize=40:fontcolor=yellow:borderw=4"
                         f":bordercolor=black:font='DejaVu Sans'[c{i}]" for i in range(len(got)))
        grid = "|".join(f"{(i % 4) * 320}_{(i // 4) * 240}" for i in range(len(got)))
        r = subprocess.run([ffmpeg(), "-loglevel", "error", *[a for _, p in got for a in ("-i", str(p))], "-filter_complex",
                            f"{cells};{''.join(f'[c{i}]' for i in range(len(got)))}xstack=inputs={len(got)}:layout={grid}:fill=black",
                            "-frames:v", "1", "-f", "image2pipe", "-c:v", "mjpeg", "-q:v", "4", "-"], capture_output=True)
        if r.returncode or not r.stdout:
            print(f"[rivals] no sheet of thumbnails: {r.stderr[-160:]!r}")
            return {}
        sheet = r.stdout
    question = f"""These are {len(got)} numbered YouTube thumbnails. For every number say only what is really visible.
"face": an animal's face fills a big part of the picture. "person": a human or a human hand is visible. "two": two or more
animals. "text": big words were put on the picture. "action": an animal runs, jumps, fights or moves fast.
Reply with JSON only: {{"pictures": [{{"n": 1, "face": true, "person": false, "two": false, "text": false, "action": false}}]}}"""
    keys = ("face", "person", "two", "text", "action")

    def ask(model, url, key):
        pics = {int(p["n"]): p for p in extract_json(match._chat(url, key, model, question, sheet)).get("pictures") or []}
        out = {vid: {k: pics[n][k] is True for k in keys} for n, (vid, _) in enumerate(got, 1) if n in pics and all(k in pics[n] for k in keys)}
        if len(out) < 0.7 * len(got):
            raise ValueError("not every picture was described")
        return out
    return match._ask(ask, "the thumbnails") or {}


def pictures(rivals: list[dict], ours: list[dict], known: dict) -> dict:
    """The memory of thumbnails grows by one sheet of theirs a night, half big and half usual videos, and one of ours when new."""
    big = sorted((v for v in rivals if v["times"] >= BIG and v["id"] not in known), key=lambda v: -v["times"])[:PICTURES // 2]
    used = {v["channel"] for v in big}                       # from the same channels, so the comparison is fair
    usual = [v for v in rivals if v["times"] <= USUAL and v["id"] not in known and v["channel"] in used][:PICTURES - len(big)]
    new = _look(big + usual) if big and usual else {}
    mine = [v for v in ours if v["id"] not in known]
    if len(mine) >= 2:
        new |= _look(mine)
    keep = {v["id"] for v in rivals + ours}
    return dict([(k, p) for k, p in known.items() if k in keep][-KEEP_PICTURES:]) | new


# ---------------------------------------------------------------- comparing
def _share(group: list[dict], test) -> float | None:
    return 100 * sum(bool(test(v)) for v in group) / len(group) if group else None


def compare(rivals: list[dict], ours: list[dict], pics: dict) -> list[dict]:
    """Traits that clearly separate big from usual videos of the same channels (Mantel-Haenszel test), and our own share."""
    out = []
    for kind in ("short", "long"):
        for name, (fits, test, what, do, dont) in TRAITS.items():
            if fits not in ("both", kind):
                continue

            def of(videos):
                same = [v for v in videos if v["type"] == kind]
                return [{**v, "pic": pics[v["id"]]} for v in same if v["id"] in pics] if name.startswith("pic_") else same
            groups = defaultdict(lambda: ([], []))
            for v in of(rivals):
                if v["times"] >= BIG or v["times"] <= USUAL:
                    groups[v["channel"]][v["times"] < BIG].append(bool(test(v)))
            seen = expected = var = total = 0.0
            for big, usual in groups.values():
                n, b, m = len(big) + len(usual), len(big), sum(big) + sum(usual)
                if not big or not usual:
                    continue
                seen, total, expected = seen + sum(big), total + b, expected + b * sum(usual) / len(usual)
                var += b * len(usual) * m * (n - m) / (n * n * (n - 1)) if n > 1 else 0
            if total < MIN_VIDEOS or not var:
                continue
            mean = sum(len(b) * (sum(b) + sum(u)) / (len(b) + len(u)) for b, u in groups.values() if b and u)
            z, high, low = (seen - mean) / math.sqrt(var), 100 * seen / total, 100 * expected / total
            if abs(z) < CLEAR or abs(high - low) < DIFFERENT:
                continue
            mine = of(ours)[:OURS]
            we = _share(mine, test) if len(mine) >= 5 else None
            more = high > low
            out.append({"trait": name, "type": kind, "what": what, "big": round(high), "usual": round(low), "ours": None if we is None else round(we),
                        "videos": int(total), "z": round(z, 1), "more": more, "do": do if more else dont,
                        "weak": we is not None and (high - we if more else we - high) >= BEHIND})
    return sorted(out, key=lambda f: (not f["weak"], -abs(f["z"])))


def animals(rivals: list[dict]) -> dict[str, dict]:
    """Which animals do better or worse than usual on at least three different channels."""
    from src.studio import _animal_in
    groups = defaultdict(list)
    for v in rivals:
        if name := _animal_in(v["title"]):
            groups[name.split()[-1]].append(v)
    return {a: {"times": round(statistics.median(v["times"] for v in g), 2), "videos": len(g)} for a, g in
            sorted(groups.items(), key=lambda kv: -statistics.median(v["times"] for v in kv[1]))
            if len(g) >= 10 and len({v["channel"] for v in g}) >= 3}


def favour(idea: dict) -> float:
    """Factor for the chance of a story: its animal pulls more or less than usual on the top channels. Never excludes one."""
    from src.studio import _animal_in
    name = _animal_in(" ".join(str(f) for f in (idea.get("footage") or [])[:2]))
    found = load_json(STUDY, {}).get("animals", {}).get(name.split()[-1]) if name else None
    return min(1.5, max(0.7, found["times"])) if found else 1.0


# ---------------------------------------------------------------- what follows from it
def _sentence(f: dict) -> str:
    ours = "" if f["ours"] is None else f", {f['ours']}% of ours"
    return f"{f['big']}% of their biggest {f['type'] if f['type'] == 'long' else 'Short'} videos {f['what']}, {f['usual']}% of their usual ones{ours}"


def advise(found: list[dict], hits: list[dict], rows: list[dict]) -> dict:
    """{"weaknesses": [...], "short": [...], "long": [...]} from one free LLM request, from the measurements alone without it."""
    from src.llm import generate_json
    from src.script import text_problems
    from src.weekly import script_tips
    plain = {"weaknesses": [_sentence(f) for f in found if f["weak"]][:5],
             **{k: [f["do"] for f in found if f["type"] == k][:5] for k in ("short", "long")}}
    if not found:
        return plain
    judged = sorted((r for r in rows if r.get("verdict")), key=lambda r: -r.get("score", 0))

    def show(rs):
        return "; ".join(f"{clean(r['title'])} ({r['stayed']:.0f}% stayed, {r['views']:,} views)" for r in rs) or "none judged yet"
    prompt = f"""You reverse engineer top animal channels for {CONFIG['name']}, a small channel with narrated true animal stories over
real stock footage. Learn how their biggest videos work. Never copy a title, a story or a scene.

Measured on their newest videos (biggest = {BIG:.0f} times what the same channel usually gets):
{chr(10).join(f"{i}. {_sentence(f)}{' <- OUR WEAKNESS' if f['weak'] else ''}" for i, f in enumerate(found, 1)) or '(no clear difference tonight)'}
Their biggest videos against their own usual one: {'; '.join(f"{h['title']} ({h['type']}, {h['times']:.0f}x)" for h in hits[:16])}
Our Shorts that people stayed for: {show(judged[:4])}
Our Shorts that people swiped away: {show(judged[-4:])}

Return JSON:
{{"short": ["3-5 instructions of at most 25 words each for the script writer of our next Shorts: idea, first line, turn, title"],
 "long": ["2-3 instructions of at most 25 words each for our next long video"]}}
Every instruction must follow from the lists above and be something a script or title can do. No publish times, tags, "subscribe" lines,
rescue or suffering bait, slang, or claims that you know how their videos open: you only see titles, length and thumbnails."""

    def check(d: dict) -> list[str]:
        ok = all(isinstance(d.get(k), list) and d[k] for k in ("short", "long"))
        return [] if ok and script_tips(d["short"]) else ["give short and long as lists of sentences that follow the rules"]
    try:
        got, _ = generate_json("You are a precise YouTube analyst. Use only the data given. Reply with JSON only.", prompt, 1500, validate=check)
    except Exception as exc:  # noqa: BLE001
        print(f"[rivals] no free LLM, using the measurements as they are: {str(exc)[:160]}")
        return plain

    def fit(texts) -> list[str]:
        return [" ".join(t.split()[:32]) for t in script_tips(texts) if not text_problems(t) and not CLICKBAIT.search(t)]
    measured = {k: [f["do"] for f in found if f["type"] == k and f["weak"]][:2] for k in ("short", "long")}
    return {"weaknesses": plain["weaknesses"],               # measured ones only, never an opinion
            **{k: list(dict.fromkeys(measured[k] + (fit(got[k]) or plain[k])))[:5] for k in ("short", "long")}}


def study(yt, rows: list[dict], now: datetime | None = None) -> dict:
    """rows: our public videos, newest first, with title, type, seconds. The last study stays when YouTube does not answer."""
    now, known = now or datetime.now(timezone.utc), load_json(STUDY, {})
    channels = _channels(yt, known)
    videos, no_use = [], list(known.get("no_use", []))
    for cid, c in channels.items():
        try:
            got, usable = _uploads(yt, cid, c["uploads"], now)
        except Exception as exc:  # noqa: BLE001
            if "quota" in str(exc).lower():
                raise
            print(f"[rivals] {c['name']}: {str(exc)[:120]}")
            continue
        if usable < 0.3 and cid not in known["handles"].values():        # not an animal channel in plain English after all
            no_use.append(cid)
            continue
        c["videos"] = len(got)
        videos += got
    now_read = {v["id"] for v in videos}
    first = now.date().isoformat()
    for v in videos:
        v["seen"] = first
    keep = (now - OLD).date().isoformat()
    videos += [dict(zip(MEMORY, row)) for row in known.get("videos", []) if row[0] not in now_read and row[6] >= keep and row[1] in channels
               and row[1] not in no_use]
    rivals = measure(videos)
    if len(rivals) < 100:
        raise RuntimeError(f"only {len(rivals)} videos of other channels could be compared")
    ours = [{"id": r["id"], "title": clean(r["title"]), "seconds": r["seconds"], "type": "long" if r["seconds"] > SHORT else "short"}
            for r in rows if r.get("seconds")]
    pics = pictures(rivals, ours[:OURS], known.get("pictures", {}))
    found = compare(rivals, ours, pics)
    best: dict[str, dict] = {}
    for v in sorted(rivals, key=lambda v: -v["times"]):       # the two biggest of every channel, so that nobody fills the list
        if v["views"] >= 1_000_000 and sum(b["channel"] == v["channel"] for b in best.values()) < 2:
            best[v["id"]] = {**v, "name": channels[v["channel"]]["name"]}
    hits = list(best.values())[:20]
    out = {"updated": now.isoformat(), "handles": known["handles"], "no_use": no_use[-200:],
           "channels": {k: c for k, c in channels.items() if k not in no_use}, "compared": len(rivals), "found": found, "animals": animals(rivals),
           "hits": hits, **advise(found, hits, rows), "pictures": pics}
    # one line per video: a readable file would be ten times as long
    save_json(STUDY, out | {"videos": [[v[k] for k in MEMORY] for v in videos[:8000]]})
    STUDY.write_text(re.sub(r"\[\s+(\"[^\n]*\",)\s+(\"[^\n]*\",)\s+(\"[^\n]*\",)\s+(\d+,)\s+(\"\w+\",)\s+(\d+,)\s+(\"[\d-]+\")\s+\]",
                            r"[\1 \2 \3 \4 \5 \6 \7]", STUDY.read_text(encoding="utf-8")), encoding="utf-8")
    return out


def brief(kind: str = "short") -> str:
    """For the writers of scripts and titles. A study older than two weeks says nothing about today."""
    data = load_json(STUDY, {})
    if not data.get(kind) or datetime.now(timezone.utc) - datetime.fromisoformat(data["updated"]) > timedelta(days=14):
        return ""
    return ("What the biggest videos of top animal channels do and ours lack (follow it wherever it fits this true story; the facts, the "
            "length and all rules above come first): " + " | ".join(data[kind]))


def report(data: dict) -> list[str]:
    """Two parts of reports/videos.md: what they do, where we are weak."""
    if not data:
        return ["## 3. What the top animal channels do", "", "- could not be read tonight", ""]
    up, down = ([a for a, x in data["animals"].items() if ok(x["times"])] for ok in (lambda t: t >= 1.15, lambda t: t <= 0.85))
    old = datetime.now(timezone.utc) - datetime.fromisoformat(data["updated"]) > timedelta(hours=12)
    md = ["## 3. What the top animal channels do", "",
          *([f"Tonight they could not be read; this is the study of {data['updated'][:10]}.", ""] if old else []),
          f"{data['compared']:,} videos of {len([c for c in data['channels'].values() if c.get('videos')])} channels compared, each with its own channel's usual video.", "",
          *([f"- {_sentence(f)}" for f in data["found"]] or ["- no clear difference between their big and usual videos tonight"]),
          *([f"- Animals that pull more than usual: {', '.join(up[:8])}"] if up else []),
          *([f"- Animals that pull less: {', '.join(down[-8:])}"] if down else []), "",
          "Their biggest videos right now, against their own usual one:", "",
          *[f"- [{h['title'].replace('[', '(').replace(']', ')')}](https://youtu.be/{h['id']}), {h['name']}: {h['views']:,} views, {h['times']:.0f} times the usual" for h in data["hits"][:10]], "",
          "## 4. Our weaknesses", "", *([f"- {w}" for w in data["weaknesses"]] or ["- compared with the top channels: none that the numbers show clearly. Our own weakest spot is under \"Where people leave\" in part 2"]), ""]
    return md
