"""Long-video planner (runs on GitHub, where the free API keys live).

The owner's PC has no API keys, so the work is split in two:
  GitHub (long_plan.yml)  writes the script chapter by chapter, picks and checks every clip, does the SEO, and
                          saves it all as data/long_plans/<time>_<slug>.json. A plan holds no keys, only the script
                          and public clip links.
  PC (src/long_job.py)    takes the oldest plan, voices, renders, uploads and cleans up. No keys needed.

Scripts by hand: put a Studio script (see src/studio.py) in studio/queue_long/ (.txt, or .json in the
pipeline's own format) and it is planned first.

  python -m src.longform              # top up to PLANS_READY plans
  python -m src.longform --count 1    # make sure at least 1 is ready
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from src.common import CONFIG, DATA, ROOT, load_json, save_json, slugify
from src import match
from src.llm import LLMError, generate_json
from src.script import USED, insights_brief, pick_voice, text_problems

PLANS = DATA / "long_plans"
QUEUE = ROOT / "studio" / "queue_long"
DONE = ROOT / "studio" / "done"
PLANS_READY = 2                    # the PC publishes 2 a week, so there is always one in hand
CHAPTERS = 7
MAX_MISSES = 4                     # stories that could not be told properly before the run gives up
CHAPTER_WORDS = (150, 230)
MIN_CLIPS = 6                      # a chapter with fewer real clips than this would look repetitive
POOL = 14
POOL_SECONDS = 240                 # stop looking for more clips of one chapter after this, once it has enough
MIN_ACCURACY = 9
DRAFTS = 2                         # a third draft was never better (26 Dec 2026) and costs the shared free requests
CHAPTERS_KEPT = DATA / "long_chapters.json"      # finished chapters of a plan that was not completed: never written twice
LLM_PAUSE = 25                     # seconds between calls: the free tier counts tokens per minute


def plans() -> list[Path]:
    return sorted(PLANS.glob("*.json")) if PLANS.exists() else []


def _lines(script: dict) -> list[dict]:
    return [x for c in script["chapters"] for x in c["lines"]]


# ---------------------------------------------------------------- script, one chapter at a time
PURPLE = re.compile(r"\b(whisper\w*|testament|echo\w*|ballet|etched|tapestry|living legend|reminds? us|symphony|"
                    r"silent (?:promise|guardian|roar)|quiet (?:roar|legacy)|steady drum)\b", re.I)


class QuotaUsed(RuntimeError):
    pass


def _chapter_problems(d: dict, story: dict) -> list[str]:
    from src.story import footage_problems, number_problems, on_story_problems
    lines = [x for x in d.get("lines") or [] if isinstance(x, dict)]
    words = sum(len(str(x.get("text", "")).split()) for x in lines)
    p = []
    if not 9 <= len(lines) <= 17:
        p.append(f"use 10 to 15 lines, you gave {len(lines)}")
    if not CHAPTER_WORDS[0] <= words <= CHAPTER_WORDS[1]:
        p.append(f"narration is {words} words, it must be 165-215")
    if any(not str(x.get("text", "")).strip() or not str(x.get("footage", "")).strip() for x in lines):
        p.append("every line needs text and a footage phrase")
    if any(len(str(x.get("text", "")).split()) > 32 for x in lines):
        p.append("no line may be longer than 30 words")
    if not 2 <= len(str(d.get("heading", "")).split()) <= 7:
        p.append("heading must be 3-6 words")
    p += footage_problems({"lines": lines}, story["footage"]) + on_story_problems(d, story)
    p += number_problems({"title": d.get("heading", ""), "lines": lines}, story)
    blob = " ".join([str(d.get("heading", ""))] + [str(x.get("text", "")) for x in lines])
    purple = sorted({m.group(0).lower() for m in PURPLE.finditer(blob)})
    if purple:
        p.append(f"plain words only, remove: {', '.join(purple)}")
    return p + text_problems(blob)


def write_chapter(story: dict) -> dict | None:
    """One story as a chapter, checked by the story editor. None if it cannot be told without inventing things."""
    from src.story import STORY_SYSTEM, critique
    true = story["kind"] != "journey"               # true, trained and pet stories: only the given facts
    notes = ""
    for draft in range(DRAFTS):
        user = f"""Write ONE chapter of a long YouTube video: one animal story, 165-215 words, 10-15 lines.
Story: {story['title_seed']}
{'TRUE STORY. The only facts you may use' if true else 'Real species behaviour. Facts to build on'}:
{chr(10).join('- ' + f for f in story['facts'])}

- Open on the most gripping moment (never "Meet", "This is the story of" or a greeting), then who and where,
  the struggle with rising stakes, the surprising turn, and an ending that lands emotionally.
- Fill the time with tension, questions, plain comparisons from everyday life and what the moment means, never with
  invented scenes, weather, quotes, numbers or feelings. If the facts do not say it happened, do not say it did.
- Talk like a friend telling a great true story: short plain sentences, concrete words, one thought per line.
  No poetry: never "whispers", "testament", "echoing", "ballet", "etched", "living legend", "reminds us".
- Every line is spoken narration of 8-24 words with a 1-3 word footage phrase, built ONLY from:
  {', '.join(story['footage'])} (you may add an action word such as "running").
- "heading": 3-6 words with the animal's name if it has one. No like / subscribe requests.
- Never use the words educational, study, lesson.{notes}

JSON shape: {{"heading": "...", "lines": [{{"text": "...", "footage": "..."}}]}}"""
        try:
            data, provider = generate_json(STORY_SYSTEM, user, 2500, validate=lambda d: _chapter_problems(d, story))
        except LLMError as exc:
            print(f"[plan] '{story['id']}' not written: {str(exc)[:300]}")
            if re.search(r"groq\S* HTTP 429", str(exc)):        # the main writer itself, not only its stand-in. The
                # daily Shorts share this free quota: never use up what is left
                raise QuotaUsed("the free script writer has reached its limit; the next scheduled run tries again")
            return None
        time.sleep(LLM_PAUSE)
        review = critique(story, {"title": data["heading"], "lines": data["lines"]})
        time.sleep(LLM_PAUSE)
        bad = [*(f"remove invented detail: {x}" for x in review.get("invented") or []),
               *(f"remove policy risk: {x}" for x in review.get("policy_risks") or [])]
        print(f"[plan] '{story['id']}' draft {draft + 1}: arc {review.get('arc')}, accuracy {review.get('accuracy')}, "
              f"{len(bad)} to fix")
        # facts first: the first test run (22 Dec 2026) passed chapters with made-up scenes, so the bar is explicit
        if not bad and not review.get("skipped") and review.get("accuracy", 0) < MIN_ACCURACY:
            bad = [f"accuracy was {review.get('accuracy'):g}/10: cut every scene, feeling or detail the facts do not state"]
        if not bad and not review.get("skipped"):
            # true and complete is enough. Rewriting only for a better arc cost two requests a time and helped 2 of 11
            # chapters (25-26 Dec 2026), never above 6/10
            return {"heading": str(data["heading"]).strip(), "story": story["id"], "provider": provider,
                    "seeds": story["footage"], "lines": [{"text": str(x["text"]).strip(),
                                                          "footage": str(x["footage"]).strip()} for x in data["lines"]]}
        notes = "\n\nAn editor rejected your last draft. Fix all of this: " + "; ".join(map(str, bad))
    return None


def _kept_chapter(story: dict) -> dict | None:
    """The chapter an earlier, unfinished plan already has for this story (only if its facts are still the same)."""
    kept = load_json(CHAPTERS_KEPT, {}).get(story["id"])
    return kept["chapter"] if kept and kept["facts"] == story["facts"] else None


def _keep_chapter(story: dict, chapter: dict) -> None:
    save_json(CHAPTERS_KEPT, load_json(CHAPTERS_KEPT, {}) | {story["id"]: {"facts": story["facts"], "chapter": chapter}})


def _forget_chapters(ids: list[str]) -> None:
    kept = load_json(CHAPTERS_KEPT, {})
    if kept.keys() & set(ids):
        save_json(CHAPTERS_KEPT, {k: v for k, v in kept.items() if k not in ids})


def _frame_problems(d: dict, facts: dict) -> list[str]:
    from src.story import number_problems
    p = []
    if not 20 <= len(str(d.get("title", ""))) <= 70:
        p.append("title must be 20-70 characters")
    if not 40 <= len(str(d.get("intro", "")).split()) <= 110:
        p.append("intro must be 60-90 words")
    if not 12 <= len(str(d.get("outro", "")).split()) <= 60:
        p.append("outro must be 20-45 words")
    if len(d.get("tags") or []) < 10:
        p.append("give 15-20 tags")
    if not 1 <= len(str(d.get("thumbnail_text", "")).split()) <= 4:
        p.append("thumbnail_text must be 2-4 words")
    said = {"title": d.get("title", ""), "hook_text": d.get("thumbnail_text", ""),
            "lines": [{"text": d.get("intro", "")}, {"text": d.get("outro", "")}]}
    return p + number_problems(said, facts) + text_problems(
        " ".join(str(d.get(k, "")) for k in ("title", "intro", "outro", "description")))


def told_stories() -> set[str]:
    """Every story that was in a video, Short or long, or is in a plan that waits: it is never told a second time."""
    used = load_json(USED, [])
    told = {s for u in used for s in [u.get("topic"), *(u.get("stories") or [])] if s}
    for f in plans():
        told |= set(load_json(f, {}).get("script", {}).get("stories") or [])
    return told


def new_stories() -> list[dict]:
    """Stories nobody heard from us yet, true ones first. The free writer's own ideas (data/fresh_stories.json) only count
    when they name a source: a true story must be authentic."""
    from src.story import FRESH, _bank
    told = told_stories()
    bank = _bank()["stories"] + [s for s in load_json(FRESH, []) if s.get("facts") and s.get("footage") and s.get("sources")]
    left = [s for s in bank if s["id"] not in told]
    random.shuffle(left)
    return sorted(left, key=lambda s: s["kind"] == "journey")


def write_script() -> tuple[dict, list[list[dict]]]:
    """(script, clip pool per chapter). Stories without enough real footage are skipped before writing."""
    from src.story import STORY_SYSTEM
    order = sorted(new_stories(), key=lambda s: _kept_chapter(s) is None)       # finished chapters first
    print(f"[plan] {len(order)} stories left that were never told")
    chapters, pools, told, taken, species, misses = [], [], [], set(), set(), 0
    for story in order:
        if len(chapters) >= CHAPTERS or misses >= MAX_MISSES:
            break
        animal = story["footage"][0].split()[-1].rstrip("s")
        if animal in species:                                                # two dog stories need the same clips
            continue
        pool = clip_pool(story["footage"], taken)
        if len(pool) < MIN_CLIPS:
            print(f"[plan] '{story['id']}': only {len(pool)} clips, skipped")
            continue
        chapter = _kept_chapter(story)
        if chapter:
            print(f"[plan] '{story['id']}': chapter kept from an earlier run")
        else:
            chapter = write_chapter(story)
            if not chapter:
                misses += 1
                continue
            _keep_chapter(story, chapter)                # a plan that stops half-way costs its requests only once
        chapters.append(chapter)
        pools.append(pool)
        told.append(story)
        species.add(animal)
        taken |= {c["id"] for c in pool}
    if len(chapters) < CHAPTERS - 1:
        raise LLMError(f"only {len(chapters)} usable chapters from {len(order)} untold stories: a story is told once, so "
                       "content/stories.json needs new ones")
    facts = {"kind": "true", "facts": [f for s in told for f in s["facts"]] + [f"{n} stories" for n in
                                                                              (len(told), CHAPTERS)]}
    user = f"""These {len(chapters)} true animal stories are the chapters of one long YouTube video, in this order:
{chr(10).join(f"{i}. {c['heading']}: {c['lines'][0]['text']} ... {c['lines'][-1]['text']}" for i, c in enumerate(chapters, 1))}

Write what goes around them:
- "title": 40-70 characters, honest emotional curiosity, e.g. "{len(chapters)} Animals Who Refused to Give Up (True Stories)".
- "intro": 60-90 words. Open on the most emotional moment of the strongest story without giving away its ending,
  then tease two others. No "welcome back", no greeting.
- "outro": 20-45 words: one question for the comments and one sentence on why to subscribe.
- "description": 3-4 search-rich sentences naming the animals, no timestamps. "tags": 15-20.
- "thumbnail_text": 2-4 words. "question": the comment question.
Only use facts and numbers from the chapters. Never use the words educational, study, lesson.
{insights_brief("long")}

JSON shape: {{"title": "...", "intro": "...", "outro": "...", "description": "...", "tags": ["..."],
 "thumbnail_text": "...", "question": "..."}}"""
    data, provider = generate_json(STORY_SYSTEM, user, 2000, validate=lambda d: _frame_problems(d, facts))
    script = {k: data.get(k) for k in ("title", "intro", "outro", "description", "tags", "thumbnail_text", "question")}
    script.update({"type": "long", "format": "story_long", "illustrative": True, "provider": provider,
                   "theme": data["title"], "stories": [s["id"] for s in told], "chapters": chapters,
                   "intro_footage": chapters[0]["lines"][0]["footage"], "voice": pick_voice(),
                   "footage_seed": told[0]["footage"], "slug": slugify(data["title"]),
                   "created": datetime.now(timezone.utc).isoformat()})
    return script, pools


# ---------------------------------------------------------------- clips
# The library's tags are loose: "black white cat" returned tigers and a puma, "giant tortoise" a giant panda.
LOOKALIKES = {
    "cat": r"tigers?|lions?|lioness|pumas?|cougars?|leopards?|jaguars?|servals?|lynx|cheetahs?|panthers?|wild ?cats?|big cats?|predators?",
    "dog": r"wolf|wolves|fox(?:es)?|seals?|prairie", "horse": r"zebras?|seahorses?|donkeys?", "tortoise": r"sea turtles?|pandas?",
    "whale": r"div(?:er|ers|ing)|scuba", "dolphin": r"div(?:er|ers|ing)|scuba|shows?|dolphinarium|circus",
    "bear": r"pandas?|teddy", "elephant": r"seals?",
    "rat": r"snakes?|ratsnakes?|moles?|kangaroo|muskrats?|squirrels?|birds?", "gorilla": r"chimpanzees?|chimps?|orangutans?|bonobos?",
}


# footage that names the right animal but must never be shown
UNWANTED = re.compile(r"\b(?:statues?|sculptures?|monuments?|figurines?|toys?|mating|copulat\w+|halloween|christmas|"
                      r"pumpkins?|orcas?|killer whales?|dead|carcass\w*|roadkill|taxidermy|skeletons?|dissect\w+|"
                      r"laborator\w+|experiments?|optogenetic\w*|electrodes?|implant\w*)\b")


def _noun(query: str) -> str | None:
    """The animal a search is about: "black white cat" -> cat, "hippo water" -> hippo. None if it names none."""
    from src.studio import _animal_in
    found = _animal_in(query)
    return found.split()[-1] if found else None


def unfit(clip: dict, query: str) -> bool:
    """The clip's own words say it is something we never show, or an animal that is only similar (a rat snake)."""
    noun, text = _noun(query), re.sub(r"[-_.]", " ", str(clip.get("text", "")).lower())
    if UNWANTED.search(text) and not UNWANTED.search(query.lower()):
        return True
    return noun in LOOKALIKES and bool(re.search(rf"\b(?:{LOOKALIKES[noun]})\b", text))


def right_animal(clip: dict, query: str) -> bool:
    """The clip's own tags must name this animal, and not one that is only similar."""
    noun, text = _noun(query), str(clip.get("text", "")).lower().replace("-", " ")
    if unfit(clip, query):
        return False
    if not noun:
        return True                                        # a landscape, or a bird the list does not know
    names = {"tortoise": "tortoise|turtle", "hippo": "hippo|hippopotamus"}.get(noun, noun)
    return bool(re.search(rf"\b(?:{names})(?:e?s)?\b", text))


def clear_picture(path: Path) -> bool:
    """False for footage that is nearly black or one flat grey (murky water): nothing to see on a phone."""
    import subprocess
    import numpy as np
    from src.common import duration, ffmpeg
    total = max(1.0, duration(path))
    r = subprocess.run([ffmpeg(), "-loglevel", "error", "-i", str(path), "-vf", f"fps={8 / total:.4f},scale=64:36",
                        "-frames:v", "8", "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True)
    frames = np.frombuffer(r.stdout[:len(r.stdout) // 2304 * 2304], np.uint8).reshape(-1, 2304).astype(float)
    if not len(frames):
        return True
    good = (frames.mean(1) > 45) & (frames.std(1) > 14)
    return bool(good.mean() >= 0.85)


def clip_pool(queries: list[str], taken: set[str], size: int = POOL) -> list[dict]:
    """Real clips for one chapter, each downloaded once here to prove it works and shows the animal."""
    from src.footage import HABITAT, download, find_clips
    from src.render import _good_clip
    pool: list[dict] = []
    bad: set[str] = set()
    queries = list(dict.fromkeys(queries))
    nouns = [n for n in dict.fromkeys(_noun(q) for q in queries) if n and n not in queries]
    share = max(3, -(-size // max(1, len(queries))) + 1)       # every phrase gets clips before one takes them all
    end = time.time() + POOL_SECONDS
    for final in (False, True):
        for q in queries + (nouns if final else []):         # not enough: search the plain animal name too
            if time.time() > end and len(pool) >= MIN_CLIPS:
                break
            scenery = all(w in HABITAT for w in q.lower().split())
            limit = 3 if scenery else size if final else share                # viewers came for the animal
            found = sum(c["query"] == q for c in pool)
            if len(pool) >= size or found >= limit:
                continue
            for clip in find_clips(q, False, need=60, exclude=taken | bad | {c["id"] for c in pool}):
                if not right_animal(clip, q):
                    continue
                if len(pool) >= size or found >= limit or (time.time() > end and len(pool) >= MIN_CLIPS):
                    break
                path = download(clip)
                if path and clear_picture(path) and (scenery or _good_clip(path, q)):
                    seen = match.watch(clip, path, q, allow_groq=False)     # what it does, and when (free, optional)
                    pool.append({**clip, "query": q, **({"moments": seen} if seen else {})})
                    found += 1
                else:
                    bad.add(clip["id"])
                if path:
                    path.unlink(missing_ok=True)
    print(f"[plan] {len(pool)} checked clips for {queries} in {time.time() - end + POOL_SECONDS:.0f}s", flush=True)
    return pool


def assign_clips(lines: list[dict], pool: list[dict], per_line: int = 3) -> None:
    """Give every line its own clips: the ones found for its phrase, least-used first, never the last shot again."""
    uses = {c["id"]: 0 for c in pool}
    last: set[str] = set()
    for line in lines:
        words = set(line["footage"].lower().split())
        ranked = sorted(pool, key=lambda c: (c["id"] in last, not words & set(c.get("query", "").lower().split()),
                                             uses[c["id"]], c.get("query") != line["footage"]))
        line["clips"] = ranked[:per_line]
        if ranked:
            uses[ranked[0]["id"]] += 1                                        # most lines show only the first one
        last = {c["id"] for c in ranked[:1]}


def match_actions(lines: list[dict], pool: list[dict]) -> None:
    """Put the clip whose action fits the line first, starting at that second. Keeps assign_clips() when it can't."""
    shots = match.number(pool)
    if len(shots) < MIN_CLIPS:
        return
    try:
        rows = [{"text": x["text"], "footage": x["footage"]} for x in lines]
        match.assign(rows, shots, reuse=True)
    except Exception as exc:  # noqa: BLE001
        print(f"[match] chapter keeps its clips by name: {str(exc)[:160]}")
        return
    for line, row in zip(lines, rows):
        m = row.get("moment")
        if m and m.get("score", 0) >= match.PASS_SCORE:
            first = {**m["clip"], "window": [m["start"], m["end"]], "at": m.get("at")}
            line["clips"] = [first, *(c for c in line["clips"] if c["id"] != first["id"])][:3]
    match.report(rows)


def _queued_script() -> tuple[dict, list[list[dict]], Path] | None:
    from src.studio import parse_script, problems
    for f in sorted([*QUEUE.glob("*.txt"), *QUEUE.glob("*.json")]) if QUEUE.exists() else []:
        try:
            script = parse_script(f.read_text(encoding="utf-8"), long=True)
            bad = [p for p in problems(script) if p.startswith("remove banned")]
            if bad:
                raise ValueError("; ".join(bad))
            pools, taken = [], set()
            for c in script["chapters"]:
                pool = clip_pool([x["footage"] for x in c["lines"]], taken)
                if len(pool) < 3:
                    raise ValueError(f"only {len(pool)} clips for chapter '{c.get('heading')}'")
                pools.append(pool)
                taken |= {x["id"] for x in pool}
            return script, pools, f
        except Exception as exc:  # noqa: BLE001  (one bad script must not stop the planner)
            print(f"[plan] skipping {f.name}: {exc}")
    return None


def make_plan() -> Path:
    from src import seo
    from src.footage import mark_used
    queued = _queued_script()
    script, pools = queued[:2] if queued else write_script()
    for chapter, pool in zip(script["chapters"], pools):
        assign_clips(chapter["lines"], pool)
        match_actions(chapter["lines"], pool)
        time.sleep(LLM_PAUSE if pool and pool[0].get("moments") else 0)
        for c in [*pool, *(c for x in chapter["lines"] for c in x["clips"])]:
            c.pop("moments", None)                                              # the plan file stays small
        chapter.pop("seeds", None)
    script["intro_clips"] = [p[0] for p in pools[:4]]
    script["outro_clips"] = [p[-1] for p in pools[-3:]]
    time.sleep(LLM_PAUSE)
    seo.prepare(script)                                                        # the PC has no LLM key for this
    path = PLANS / f"{datetime.now(timezone.utc):%Y%m%d-%H%M%S}_{script['slug']}.json"
    save_json(path, {"created": script["created"], "script": script})
    _forget_chapters(script.get("stories") or [])
    mark_used([c["id"] for c in [*(c for ch in script["chapters"] for x in ch["lines"] for c in x["clips"]),
                                 *script["intro_clips"], *script["outro_clips"]]])        # no other video shows these
    if queued:
        DONE.mkdir(parents=True, exist_ok=True)
        queued[2].replace(DONE / queued[2].name)
    print(f"[plan] saved {path.name}: {script['title']} ({len(script['chapters'])} chapters, "
          f"{len(_lines(script))} lines)")
    return path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Plan long videos for the PC to render")
    ap.add_argument("--count", type=int, default=PLANS_READY, help="how many plans should be ready")
    ap.add_argument("--show", action="store_true", help="print the plans that are ready")
    a = ap.parse_args(argv)
    if a.show:
        print(json.dumps([p.name for p in plans()], indent=1))
        return 0
    if len(plans()) < a.count:          # one per run: a plan takes up to half of the free writer's 100 requests a day
        make_plan()
    print(f"[plan] {len(plans())} ready")
    return 0


if __name__ == "__main__":
    sys.exit(main())
