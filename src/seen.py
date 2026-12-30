"""Story Shorts written from the clips (since 25 Dec 2026, Asad's choice).

Before, a famous story was written first and clips were searched for it afterwards: the voice told of a monkey in a hot
spring while the picture showed one in a tree. Here the order is turned around:
  1. pick an animal from content/animals.json (animals that free clips show well, with facts read at a named source);
  2. watch its clips and list what the animal really does in each (match.library);
  3. our own story about the animal (its `script`), written about things clips show, gets a real clip for every line;
     lines without one are left out. If too little is left, or the animal comes back later, the free writer makes a new
     story in which every line names its clip, using only those facts and what the clips show;
  4. a second look at the chosen clips, a check of every line against its picture, and the strict editor for the facts.
The famous stories wait in studio/waiting/ until their moments can be shown.
"""
from __future__ import annotations

import copy
import random
import re
import time
from datetime import datetime, timezone

from src import demand, match, scenes
from src.common import ROOT, load_json, slugify
from src.llm import LLMError, generate_json
from src.script import USED, insights_brief, pick_voice, text_problems
from src.story import ANGLES, STORY_SYSTEM, critique, number_problems, pick_angle

ANIMALS = ROOT / "content" / "animals.json"
WORDS = (75, 100)                  # ~30-38 s: our 32 s Shorts were watched most
MIN_WORDS, MAX_WORDS = 68, 108
KEEP_WORDS, KEEP_LINES = 55, 5     # after cutting lines: still a story?
SEARCH_SECONDS = 900               # looking for an animal we can show, before the plain way is used
READY_CLIPS = 8                    # watched clips that make an animal ready to be told
REST = 14                          # an animal comes back after this many other stories at the earliest
ROUNDS = 3
DRAWN_SECONDS = 6.0                # a scene of our own can stay this long
GOOD = 6                           # editor's score for hook and arc: a duller story is only used when no animal gives a better one


def animals() -> list[dict]:
    return load_json(ANIMALS, {}).get("animals", [])


def _told() -> list[dict]:
    return [u for u in load_json(USED, []) if u.get("type") == "short"]


def pick_animal(animal_id: str | None = None, skip: set[str] = frozenset()) -> dict | None:
    """One that rested, and is not the animal of the last few Shorts (the funny ones included)."""
    pool = [a for a in animals() if a["id"] not in skip]
    if animal_id:
        return next((a for a in pool if a["id"] == animal_id), None)
    if not pool:
        return None
    told = _told()
    resting = {u.get("topic") for u in [u for u in told if u.get("kind") == "seen"][-REST:]}
    lately = " ".join(f"{u.get('topic', '')} {u.get('title', '')}" for u in told[-3:]).lower()
    fresh = [a for a in pool if a["id"] not in resting]
    topics = {u.get("topic") for u in told}
    fresh = [a for a in fresh if a.get("script") and a["id"] not in topics] or fresh       # our own untold stories first:
    # the free writer's second story about an animal is weaker (giraffe, 26 Dec 2026)
    other = [a for a in fresh if a["footage"][0].split()[-1] not in lately]
    ready = [a for a in other if _watched(a) >= READY_CLIPS]        # costs nothing of the free looks of today
    return demand.choose(ready or other or fresh or pool)


def _watched(animal: dict) -> int:
    """Clips of this animal that were watched on an earlier day (data/clip_actions.json) and are not in a video yet."""
    from src.footage import _seen
    shown = _seen()
    noun = re.compile(rf"\b{re.escape(animal['footage'][0].split()[-1])}", re.I)
    return sum(any(noun.search(m["action"]) and fits({"not": animal.get("not")}, m["action"]) for m in c.get("moments", []))
               for cid, c in load_json(match.SEEN_ACTIONS, {}).items() if cid not in shown)


def fits(animal: dict, text: str) -> bool:
    """The clip's tags name the right species, not one that is only similar."""
    text = text.lower().replace("-", " ")
    return not (animal.get("not") and re.search(rf"\b(?:{animal['not']})s?\b", text)) and \
        (not animal.get("must") or bool(re.search(rf"\b(?:{animal['must']})s?\b", text)))


def unsupported(data: dict, animal: dict) -> list[tuple[int, float, str]]:
    """Every line against the facts, one by one: the editor who reads the whole script overlooks a bent fact
    ("even while resting its heart slows to eight" when that is only true in the winter den)."""
    lines = "\n".join(f"{n}. VOICE: {x['text']}\n   PICTURE: {x['moment']['action']}" for n, x in enumerate(data["lines"], 1))
    try:
        res, _ = generate_json("You are a strict fact checker for a nature channel. Reply with JSON only.", f"""FACTS
{chr(10).join('- ' + f for f in animal['facts'])}

SCRIPT
{lines}

For every line: is each claim in it either stated by the FACTS with the same meaning, the same conditions (when, where, how
long) and the same number, or visible in its PICTURE? Feelings, opinions, comparisons and rhetorical questions are fine.
A claim about what the animal did before, will do next, or usually does, that is not in the FACTS, is not fine.
JSON: {{"lines": [{{"line": 1, "ok": true or false, "wrong": "the claim that is not supported, or empty"}}]}}""", 1200,
                               validate=lambda d: [] if isinstance(d.get("lines"), list) and d["lines"] else ["include lines"])
    except LLMError as exc:
        print(f"[seen] fact checker unavailable: {str(exc)[:120]}")
        return []                                      # the editor and the number check still guard the facts
    out = []
    for r in res["lines"]:
        if isinstance(r, dict) and r.get("ok") is False and str(r.get("line")).isdigit() \
                and 1 <= int(r["line"]) <= len(data["lines"]):
            out.append((int(r["line"]), 0.0, f"not in the facts: {r.get('wrong') or 'an unsupported claim'}"))
    return out


def seen_problems(d: dict) -> list[str]:
    lines = d.get("lines") or []
    texts = [str(x.get("text", "")) for x in lines]
    words = sum(len(t.split()) for t in texts)
    p = []
    if not KEEP_LINES <= len(lines) <= 9:
        p.append(f"use {KEEP_LINES + 1} to 9 lines")
    if words > MAX_WORDS:
        p.append(f"narration is {words} words, the limit is {WORDS[1]}: cut about {words - WORDS[1] + 5} words")
    elif words < MIN_WORDS:
        p.append(f"narration is {words} words, it must be {WORDS[0]}-{WORDS[1]}: add about {WORDS[0] + 5 - words} words")
    title, hook = str(d.get("title", "")), texts[0] if texts else ""
    if not 20 <= len(title) <= 70:
        p.append("title must be 20-70 characters")
    if len(hook.split()) > 13:
        p.append("the hook line must be 12 words or fewer")
    if re.match(r"\s*(did you know|have you ever|meet |this is the story|once upon|in this video|here is|here's|today)", hook, re.I):
        p.append("the hook opens slowly: open on what the animal is doing or trying to do")
    if not 1 <= len(str(d.get("hook_text", "")).split()) <= 5:
        p.append("hook_text must be 1-5 words")
    if re.search(r"\b(subscribe|like (and|&|\+|for|if|this)|comment below|follow (for|us|me))", " ".join(texts), re.I):
        p.append("no like/subscribe/comment requests in the narration")
    if re.search(r"\b(clip|footage|video|camera|shot shows)\b", " ".join(texts), re.I):
        p.append("never talk about the clip or the camera: tell the story")
    first = [re.sub(r"\W+$", "", (t.split() or [""])[0].lower()) for t in texts]
    if any(a == b == c for a, b, c in zip(first, first[1:], first[2:])):
        p.append("three lines in a row start with the same word: vary them")
    return p + text_problems(" ".join([title, str(d.get("description", "")), *texts]))


# What a clip's description must say before it counts as showing the action. The free writer once took "walks slowly through
# tall grass and bushes" for "eats leaves" (giraffe Short, 25 Dec 2026), so this is checked by plain code as well.
DOES = {r"eats?|feeds?|chews?": r"\b(eat|ate\b|feed(?!er)|graz|brows|chew|nibbl|munch|pluck|gnaw|forag|peck|dip(s|ping)\b|bit(e|es|ing)\b)",
        r"drinks?": r"\b(drink|sip|lap(s|ping)\b)",
        r"tongue": r"\b(tongue|lick|eat|chew)",
        r"reach(es)?": r"\b(reach|stretch|extend|grab|grasp)",
        r"holds?|carr(y|ies)": r"\b(hold|held|carr|grip|grasp|clutch|clasp|cling|grab|manipulat|in (its|their) (mouth|beak|paws|hands))",
        r"climbs?": r"\b(climb|clamber|scal(e|es|ing)\b)",
        r"swims?|floats?|dives?": r"\b(swim|swam|float|paddl|glid|div(e|es|ing)\b|drift|surfac|underwater)",
        r"digs?": r"\b(dig|burrow|scrap)",
        r"licks?|grooms?|rubs?|scratch(es)?": r"\b(lick|groom|rub|scratch|preen)",
        r"jumps?|hops?": r"\b(jump|hop(s|ping)?\b|leap|bound|spring)",
        r"flies|flaps?": r"\b(fly|flies|flight|flap|soar|hover)",
        r"sniffs?": r"\b(sniff|smell|nose|snout|forag|head (is )?(low|down)|lower(s|ing) (its|their) heads?)",
        r"shakes?": r"\b(shak|shook)"}


def _really(show: str, action: str) -> bool:
    """Does the description of the shot name the action the picture needs? A picture that also allows a view or a calm animal
    ("eats, or a close view of the head") needs no action."""
    ways = [w for w in re.split(r",\s*(?:or\s+)?|\s+or\s+", show.lower()) if w.strip()]
    needs = [[said for verb, said in DOES.items() if re.search(rf"\b({verb})\b", w)] for w in ways]
    return not all(needs) or any(re.search(said, action.lower()) for way in needs for said in way)


def _fitting(noun: str, shows: list[str], shots: list[dict]) -> list[list[str]] | None:
    """For every line of our own story: the shots that show the picture it needs ("*": any clear shot of the animal)."""
    asked = {n: s for n, s in enumerate(shows, 1) if s != "*"}
    wanted = "\n".join(f"{n}. {s}" for n, s in asked.items())
    try:
        data, _ = generate_json("You are a careful video editor. Reply with JSON only.", f"""SHOTS WE HAVE of a {noun}
{match.listing(shots)}

PICTURES WE NEED
{wanted}

For every picture list ALL shots whose description fits it, the best first. "or" means one of them is enough. Be literal about
actions: a resting animal does not climb. An empty list when no shot fits.
JSON: {{"pictures": [{{"picture": 1, "shots": ["S1", "S4"]}}]}}  (all {len(asked)} pictures)""", 1500,
                                validate=lambda d: [] if isinstance(d.get("pictures"), list) and len(d["pictures"]) >= len(asked)
                                else [f"give all {len(asked)} pictures, with an empty list where nothing fits"])
    except LLMError as exc:
        print(f"[seen] no pictures could be chosen: {str(exc)[:160]}")
        return None
    says = {s["id"]: s["action"] for s in shots}
    clear = [s for s in says if says[s] != match.UNCLEAR]
    out = [clear if s == "*" else [] for s in shows]
    for r in data["pictures"]:
        if isinstance(r, dict) and str(r.get("picture")).isdigit() and int(r["picture"]) in asked:
            n = int(r["picture"])
            out[n - 1] = [s for s in map(str, r.get("shots") or []) if s in clear and _really(asked[n], says[s])]
    return out


def _lay_out(texts: list[str], fitting: list[list[str]], by_id: dict[str, dict], tries: int = 400) -> dict[int, str]:
    """{line: shot} with as many lines shown as possible: every shot once, a clip at most twice and never twice in a row,
    long enough for its line. The first line counts most: without its picture the story cannot open."""
    dice, best, most = random.Random(7), {}, -1.0

    def room(i: int, s: str) -> bool:
        return len(texts[i].split()) <= max(12, round((by_id[s]["end"] - by_id[s]["start"]) * match.WORDS_PER_SECOND) + 6)
    options = [[s for s in row if s in by_id and room(i, s)] for i, row in enumerate(fitting)]
    clip = {s: by_id[s]["clip"]["id"] for s in by_id}
    for _ in range(tries):
        got: dict[int, str] = {}
        for i in sorted(range(len(texts)), key=lambda i: (i > 0, len(options[i]) + dice.random() * 4)):
            free = [s for s in options[i] if s not in got.values() and [clip[x] for x in got.values()].count(clip[s]) < 2
                    and all(clip[got[k]] != clip[s] for k in (i - 1, i + 1) if k in got)]
            if free:
                got[i] = free[min(int(dice.random() ** 2 * len(free)), len(free) - 1)]          # the best fit first, mostly
        score = 100 * (0 in got) + 10 * len(got) + len({clip[s] for s in got.values()}) \
            - sum(options[i].index(s) for i, s in got.items()) / 20
        if score > most:
            best, most = got, score
    return best


def _cast(animal: dict, shots: list[dict]) -> dict | None:
    """The written story of this animal, with a real clip for every line. A line no clip shows is left out."""
    script = copy.deepcopy(animal["script"])
    lines = [{"text": t} for t in script["lines"]]
    fitting = _fitting(animal["footage"][0], script["shows"], shots)
    if not fitting:
        return None
    for _ in range(4):                                 # the second look may find a note wrong: another shot, then
        by_id = {s["id"]: s for s in shots}
        chosen = _lay_out(script["lines"], fitting, by_id)
        changed = match.confirm([by_id[s] for s in chosen.values()], shots)
        if not changed:
            break
        fitting = [[s for s in row if s not in changed or show == "*"] for row, show in zip(fitting, script["shows"])]
    else:
        return None
    for i, s in chosen.items():
        match.attach(lines[i], by_id[s])
    by_moment = {(s["clip"]["id"], s["start"]): s for s in shots}
    kept, last = [], None                              # last: the shot of the line just before, if that line is shown
    for i, x in enumerate(lines):
        needs_before = i in script.get("goes_on", [])
        m, goes_on = x.get("moment"), i in script.get("goes_on", [])
        shot = m and by_moment.get((m["clip"]["id"], m["start"]))
        if goes_on and not last:
            shot = None                                # "So it needs that" makes no sense without the line before it
        elif shot:
            kept.append({"shot": shot["id"], "text": x["text"], **({"goes_on": True} if needs_before else {})})
        elif goes_on and (len(kept[-1]["text"].split()) + len(x["text"].split())) / match.WORDS_PER_SECOND <= last["end"] - last["start"]:
            kept[-1]["text"] += " " + x["text"]        # same thought, same picture
            shot = last
        elif scene := _drawn(script["shows"][i], animal["footage"][0], kept, x["text"]):
            kept.append({"scene": scene, "text": x["text"], "footage": animal["footage"][0],
                         **({"goes_on": True} if needs_before else {})})
            shot = {"start": 0.0, "end": DRAWN_SECONDS}
            print(f"[seen] our own scene for: {x['text']}")
        last = shot
        if not shot:
            print(f"[seen] no clip shows: {x['text']}")
    if not kept or not kept[0]["text"].startswith(lines[0]["text"]) or not _enough([x for x in kept if x.get("shot")]):
        return None
    return _described(animal, script, kept)


def _drawn(shows: str, animal: str, kept: list[dict], text: str = "") -> str | None:
    """What our own scene maker shows for a line no clip shows (src/scenes.py). Real clips stay the rule: never the first
    line, never two in a row, at most a few in a Short."""
    if shows == "*" or not kept or kept[-1].get("scene") or sum(1 for x in kept if x.get("scene")) >= scenes.per_story():
        return None
    if len(text.split()) / match.WORDS_PER_SECOND > DRAWN_SECONDS:
        return None                                    # one still picture for too long
    first = re.split(r",\s*(?:or\b)?|\s+or\s+", shows)[0].strip()          # "climbs, or stands on something high"
    if re.search(rf"\b{re.escape(animal.split()[-1])}s?\b", first):
        return f"{first[:1].upper()}{first[1:]}, in its natural habitat"
    if re.match(r"(a|an|the|its|head|two)\b", first):                      # "a clear view of the head"
        return f"A wild {animal}, {first}, in its natural habitat"
    return f"A wild {animal} {first}, in its natural habitat"


def _described(animal: dict, script: dict, lines: list[dict]) -> dict:
    noun = animal["footage"][0]
    return {**script, "lines": lines, "description": f"{animal['title_seed']}. {animal['facts'][0]}. True facts about the {noun}, "
            + ("shown with real wildlife footage." if not any(x.get("scene") for x in lines) else "shown with wildlife footage and scenes of our own."), "hashtags": ["#animals", "#wildlife", "#" + re.sub(r"\W", "", noun)],
            "tags": [noun, f"{noun} facts", *animal["footage"][1:], "animals", "wildlife", "animal facts", "nature",
                     "amazing animals", "animal behavior", "wild animals"], "thumbnail_text": script["hook_text"]}


def _enough(lines: list[dict]) -> bool:
    return len(lines) >= KEEP_LINES and sum(len(x["text"].split()) for x in lines) >= KEEP_WORDS


def _prompt(animal: dict, shots: list[dict], angle: str, before: list[str]) -> str:
    noun = animal["footage"][0]
    facts = "\n".join(f"- {f}" for f in animal["facts"])
    earlier = ("\nWe already published these about this animal, so open on something else: " + " | ".join(before)) if before else ""
    return f"""Write the voice-over of a YouTube Short (30-38 seconds read aloud) about a {noun}, for real footage that is
already filmed. Idea: {animal['title_seed']}

THE SHOTS WE HAVE (id, length, what the animal really does in it):
{match.listing(shots)}

TRUE FACTS, the only facts you may use:
{facts}

Way of telling: {ANGLES[angle]}{earlier}

Most important rule: the voice and the picture must match. For every line first choose a shot, then write what that shot
shows, or a fact that explains exactly what the viewer sees there (the fur fact while it grooms, the climbing fact while it
climbs). Never tell about an action, object, place or other animal that the shot does not show. Leave out every fact no
shot fits.

First fill in "plan": what does this animal want or need right now, what stands in its way, and which fact is the surprise
that turns it around? Pick the ONE question the whole Short answers (why does it do that? how does it manage?). Then write.

Make it ONE small story, not a list of facts:
- Hook (max 12 words) on the most surprising lively shot: what the animal is doing or trying to do right now.
- By line 2 the animal has a goal or a problem that its real life gives it, and the viewer wants to know how it goes.
- Then one step after another ("So", "But", "And that is why"), each line making the next one needed.
- The most surprising fact comes late, over the shot that shows it best. The last line answers the hook and flows
  straight back into line 1, so the Short loops.
- The shots show different animals of the same kind: write "this {noun}", "it", "they", never a name, an age, a place, a
  relationship or an event that is not in the facts. Don't claim what it did before or will do after the shot.
- 7-9 lines, {WORDS[0]}-{WORDS[1]} words in total. Short spoken sentences, warm and cinematic, plain words a 12-year-old and a
  70-year-old both enjoy. Each line fits its shot: about 2.5 words per second of the shot.
- "shot": the id of that line's shot. Every line gets a different shot; two lines in a row never use the same clip.
- "hook_text": 2-5 words shown huge on screen for 2 seconds (not the words of the hook).
- Title: 25-60 characters, a curiosity gap that the video really answers and shows. The animal early, no colon, max one emoji.
- "question": one opinion question for the comments.
- Description: 2-3 sentences rich in words people search (animal, behaviour). No hashtags in it.
- "hashtags": 3. 12-16 lowercase tags. Never use the words educational, study, lesson.
{demand.brief(animal)}
{insights_brief()}

The tone, on a DIFFERENT animal (never reuse it):
  This beaver is about to drop a whole tree. On purpose.
  No saw. No plan on paper. Just four orange teeth.
  They're orange because there is iron in them.
  And they never stop growing, so it can never stop chewing.
  Look at it go. That's not hunger. That's building material.
  Because this tree is about to become a wall.
  And behind that wall there will be a pond, with a beaver who picks the next tree.

JSON shape:
{{"plan": {{"wants": "...", "obstacle": "...", "surprise": "..."}}, "title": "...", "hook_text": "2-5 WORDS", "lines": [{{"shot": "S1", "text": "..."}}], "question": "...",
  "description": "...", "hashtags": ["#animals", "#..", "#.."], "tags": ["..."], "thumbnail_text": "2-4 WORDS"}}"""


def _notes(data: dict, bad: list[tuple[int, float, str]], review: dict) -> str:
    out = "\n\nYour last draft was:\n" + "\n".join(f"{n}. ({x['shot']}) {x['text']}" for n, x in enumerate(data["lines"], 1))
    if bad:
        out += "\nThese lines are wrong: " + "; ".join(
            f"line {n}: {why or 'the shot does not show it'}" for n, _, why in bad) + \
            ". Rewrite them about what their shot really shows, or choose another shot, or drop them."
    fixes = [*(f"remove, it is not in the facts: {x}" for x in review.get("invented") or []),
             *(f"remove this policy risk: {x}" for x in review.get("policy_risks") or []), *(review.get("fixes") or [])[:3],
             *([f"a stronger hook, if a shot shows it: {review['best_hook']}"] if review.get("best_hook") else [])]
    if fixes:
        out += "\nAn editor also asks: " + "; ".join(map(str, fixes)) + ". Never answer that with a fact or an action you were not given."
    return out + "\nKeep what was good."


def _checked(data: dict, animal: dict, shots: list[dict]) -> tuple[list[tuple[int, float, str]], dict] | None:
    """Second look at the pictures, every line against its picture, then the facts. None: a chosen shot had to go."""
    by_id = {s["id"]: s for s in shots}
    chosen = [by_id[str(x["shot"]).strip()] for x in data["lines"]]
    match.confirm(chosen, shots)                       # corrects wrong notes in place, removes other animals
    if any(s not in shots for s in chosen):
        return None
    for x, s in zip(data["lines"], chosen):
        match.attach(x, s)
    verdict = match.judge(data["lines"], facts=True)
    if verdict is None:
        return None
    for n, score, _ in verdict:
        if 1 <= n <= len(data["lines"]):
            data["lines"][n - 1]["moment"]["score"] = score
    unlike = {n: (n, s, why) for n, s, why in verdict if s < match.PASS_SCORE and 1 <= n <= len(data["lines"])}
    if not _enough([x for n, x in enumerate(data["lines"], 1) if n not in unlike]):
        # too few lines fit their pictures: this draft can't be used, so nobody needs to check its facts or its style
        return [unlike[n] for n in sorted(unlike)], {"hook": 0, "arc": 0}
    wrong = {r[0]: r for r in unsupported(data, animal)}
    wrong.update(unlike)
    bad = [wrong[n] for n in sorted(wrong)]
    shown = [f"The viewer sees: {x['moment']['action']}" for x in data["lines"]]
    return bad, critique({**animal, "facts": animal["facts"] + shown}, data)


def _appeal(review: dict) -> float:
    return min(review.get("hook", 7), review.get("arc", 7))


def _honest(review: dict) -> bool:
    return not review.get("invented") and not review.get("policy_risks")


def _from_clips(animal: dict, angle: str) -> dict | None:
    """None: this animal cannot be shown well today."""
    try:
        shots = [s for s in match.library(animal["footage"], fits=lambda text: fits(animal, text), remembered=True)
                 if fits({"not": animal.get("not")}, s["action"])]
    except Exception as exc:  # noqa: BLE001
        print(f"[seen] clips could not be watched: {str(exc)[:160]}")
        return None
    clips = {s["clip"]["id"] for s in shots}
    lively = {s["clip"]["id"] for s in shots if s["energy"] == "lively"}
    if len(clips) < KEEP_LINES:
        print(f"[seen] '{animal['id']}': only {len(clips)} clips")
        return None
    before = [u["title"] for u in _told() if u.get("topic") == animal["id"]][-4:]
    best, notes = None, ""
    if animal.get("script") and not before:            # our own story first; the free writer when the animal comes back
        data = _cast(animal, shots)
        if data:
            by_id = {s["id"]: s for s in shots}
            for x in data["lines"]:
                if x.get("shot"):
                    match.attach(x, by_id[x["shot"]], 10.0)
            print(f"[seen] our own story: {len(data['lines'])} pictures for {len(animal['script']['lines'])} lines")
            return _finish(data, animal, "own", "hand-written", {"hook": 8, "arc": 8})
        return None                                    # our story cannot be shown: another animal, before a weaker story
    if len(lively) < match.MIN_LIVELY:
        print(f"[seen] '{animal['id']}': only {len(lively)} clips where something happens, not enough for a new story")
        return None
    for i in range(ROUNDS):
        if i:
            time.sleep(50)                             # the free writer counts tokens per minute
        try:
            data, provider = generate_json(
                STORY_SYSTEM, _prompt(animal, shots, angle, before) + notes, 2200,
                validate=lambda d: seen_problems(d) + match.shot_problems(d.get("lines") or [], shots)
                + number_problems(d, {**animal, "facts": animal["facts"] + [s["action"] for s in shots]}))
        except LLMError as exc:
            print(f"[seen] draft {i + 1} failed: {str(exc)[:300]}")
            if best:
                break
            continue
        checked = _checked(data, animal, shots)
        if not checked:
            print(f"[seen] draft {i + 1}: a picture turned out to be something else, or could not be checked")
            continue
        bad, review = checked
        print(f"[seen] draft {i + 1}: {data['title']} | {len(data['lines']) - len(bad)} of {len(data['lines'])} lines match "
              f"| { {k: review.get(k) for k in ('hook', 'arc', 'accuracy')} } invented={review.get('invented')}")
        rank = (not _honest(review), len(bad), -_appeal(review))
        if best is None or rank < best[0]:
            best = (rank, data, provider, review, bad)
        if not bad and _honest(review) and _appeal(review) >= GOOD + 1:
            break
        notes = _notes(data, bad, review)
    if not best or not _honest(best[3]):
        return None
    _, data, provider, review, bad = best
    wrong = {n for n, _, _ in bad}
    good = [x for n, x in enumerate(data["lines"], 1) if n not in wrong]
    if wrong:                                          # a line its picture does not show is cut, never shown anyway
        print(f"[seen] cut {len(wrong)} line(s) their picture does not show")
        if 1 in wrong or not _enough(good):
            return None
        data["lines"] = good
    return _finish(data, animal, angle, provider, review)


def _finish(data: dict, animal: dict, angle: str, provider: str, review: dict) -> dict:
    for i, x in enumerate(data["lines"]):
        x["beat"] = "hook" if not i else "payoff" if i == len(data["lines"]) - 1 else "struggle"
    if any(x.get("moment") for x in data["lines"]):
        match.report(data["lines"])
    data.update({"kind": "seen", "topic": animal["id"], "angle": angle, "format": "story_seen", "voice": pick_voice(),
                 "footage_seed": animal["footage"], "provider": provider, "type": "short", "hook": data["lines"][0]["text"],
                 "illustrative": False, "review": review, "slug": slugify(data["title"]),
                 "created": datetime.now(timezone.utc).isoformat(), "shot_len": 3.4, "max_seconds": 42.0})
    return data


def own_story(animal: dict) -> dict | None:
    """Our own story with clips searched by the animal's name, for a day when no story could be matched line by line."""
    if not animal.get("script") or any(u.get("topic") == animal["id"] for u in _told()):
        return None
    script, noun = animal["script"], animal["footage"][0]
    lines = [{"text": t, "footage": noun} for t in script["lines"]]
    return _finish(_described(animal, script, lines), animal, "own", "hand-written", {})


def write_seen_short(animal_id: str | None = None) -> dict | None:
    """The day's story, or None when nothing can be watched or no animal gives a story that matches its pictures."""
    end, tried, plain = time.time() + SEARCH_SECONDS, set(), []
    for _ in range(1 if animal_id else 4):
        if time.time() > end:
            break
        animal = pick_animal(animal_id, tried)
        if not animal:
            break
        tried.add(animal["id"])
        angle = pick_angle()
        print(f"[seen] {animal['id']}, way of telling: {angle}")
        script = _from_clips(animal, angle)
        if script and _appeal(script["review"]) >= GOOD:
            return script
        print(f"[seen] '{animal['id']}' gives {'only a dull' if script else 'no matching'} story today")
        plain += [script] if script else []
    return max(plain, key=lambda s: _appeal(s["review"]), default=None)
