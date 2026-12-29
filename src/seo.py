"""YouTube SEO for every upload (Shorts, long videos and Studio scripts). 100% free, no extra API quota.

What it does, right before an upload:
  1. keyword research  YouTube's own search autocomplete (what people really type), seeded with the story,
                       the animal and the format ("hachiko", "hachiko true story", "funny goat"...).
                       The phrases that best match the script become the primary keyword and the tags.
  2. title             primary keyword in the first ~40 characters, hook kept, 20-70 characters. Hand-written
                       Studio titles are kept word for word; the keyword is added as " | Keyword" if missing.
  3. description       the first 150 characters (shown in search and above "...more") carry the keyword,
                       then the story, valid chapters (0:00 first, >= 3, >= 10 s each), the series playlist link,
                       a subscribe link, credits, and 3 hashtags (#shorts on Shorts) on the last line.
  4. tags              exact search phrases first, then broad ones, packed to YouTube's 500-character limit
                       (YouTube counts quotes around multi-word tags, so we do too).
  5. global reach      keywords from 5 English markets (US, UK, India, Canada, Australia; searched in many
                       = ranked higher), native titles + descriptions in the 17 biggest YouTube languages, and
                       each language's real local search phrase added as a tag. Same upload call, no extra quota.
  6. captions          an exact English caption file from the narration timings (search indexes captions).

Everything is best-effort: if the autocomplete or the free LLM is down, the original metadata is used and the
upload still happens. Settings: config/channel.json -> "seo".
"""
from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request

from src.common import CONFIG

SEO = CONFIG.get("seo", {})
STOP = set("a an the and or of to in on at for with is are was were be his her its their this that these those "
           "who what why how when you your my our it he she they them i me we us so just not no do does did "
           "from by as into out up about than then very most more one".split())
EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF]")
GENERIC = set("true story stories funny cute real video videos shorts short animal animals facts documentary "
              "wildlife nature amazing best".split())
_cache: dict[str, list[str]] = {}


def has_keyword(title: str, primary: str) -> bool:
    """The title has the keyword's distinctive word(s) as whole words ('story' inside 'History' doesn't count)."""
    key = [w for w in _words(primary) if w not in GENERIC and len(w) > 2] or _words(primary)
    t = set(re.findall(r"[a-z0-9']+", title.lower()))
    return not key or any(w in t or w.rstrip("s") in t or w + "s" in t for w in key)


# ---------------------------------------------------------------- keyword research
def suggest(query: str, hl: str = "en", gl: str = "US") -> list[str]:
    """YouTube search autocomplete for a query in one language (hl) and country (gl).
    Free, no key, no API quota. [] if unreachable."""
    q = query.strip().lower()
    if not q:
        return []
    key = f"{hl}|{gl}|{q}"
    if key in _cache:
        return _cache[key]
    url = (f"https://suggestqueries.google.com/complete/search?client=firefox&ds=yt&hl={hl}&gl={gl}&q="
           + urllib.parse.quote(q))
    out: list[str] = []
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
        out = [str(s).strip().lower() for s in data[1] if str(s).strip()][:10]
    except Exception:  # noqa: BLE001  (offline, blocked, or format changed: SEO is never worth a failed upload)
        out = []
    _cache[key] = out
    return out


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9']+", text.lower()) if w not in STOP and len(w) > 1]


def _blob(script: dict) -> str:
    lines = script.get("lines") or [x for c in script.get("chapters", []) for x in c.get("lines", [])]
    return " ".join([script.get("title", ""), script.get("description", ""), script.get("intro", ""),
                     script.get("outro", ""), " ".join(script.get("tags") or []),
                     " ".join(script.get("footage_seed") or []), str(script.get("topic") or "").replace("-", " ")]
                    + [str(x.get("text", "")) for x in lines])


def seeds(script: dict) -> list[str]:
    """Search phrases to expand: the story/subject, the animal, and the format's typical search."""
    topic = str(script.get("topic") or "").replace("-", " ").replace("_", " ").strip()
    animal = str((script.get("footage_seed") or [""])[0]).strip()
    first_tag = str((script.get("tags") or [""])[0]).strip().lstrip("#")
    kind = script.get("kind")
    out = []
    for s in (topic if len(topic.split()) <= 4 else "", first_tag, animal):
        if s:
            out.append(s)
    subject = (topic if topic and len(topic.split()) <= 3 else "") or first_tag or animal
    if subject:
        if kind == "funny":
            out += [f"funny {animal or subject}", f"{animal or subject} funny"]
        elif kind == "true":
            out += [f"{subject} true story", f"{subject} story"]
        else:
            out += [f"{subject} facts", f"{animal or subject} documentary" if script.get("type") == "long"
                    else f"{animal or subject} shorts"]
    return list(dict.fromkeys(s.lower() for s in out if s))[:6]


def research(script: dict) -> dict:
    """{'primary': str, 'keywords': [...]} ranked by how well each real search matches this video."""
    blob = set(_words(_blob(script)))
    found: dict[str, float] = {}
    sd = seeds(script)
    markets = SEO.get("markets", ["US", "GB", "IN", "CA", "AU"])
    for rank, s in enumerate(sd):
        found.setdefault(s, 2.0 - rank * 0.2)            # the seed itself is a real phrase from the script
        hits: dict[str, int] = {}                        # phrase -> best position over all English markets
        n_markets: dict[str, int] = {}
        for gl in markets:
            for pos, phrase in enumerate(suggest(s, "en", gl)):
                hits[phrase] = min(hits.get(phrase, 99), pos)
                n_markets[phrase] = n_markets.get(phrase, 0) + 1
        for phrase, pos in hits.items():
            words = _words(phrase)
            if not words or len(phrase) > 60:
                continue
            match = sum(w in blob for w in words) / len(words)
            if match < 0.5:                              # "hachiko full movie" for a Short: not our video
                continue
            score = (match * 2 + (10 - pos) / 10 - rank * 0.15 + (0.3 if 2 <= len(words) <= 4 else 0)
                     + 0.25 * (n_markets[phrase] - 1))   # searched in many countries = global keyword
            found[phrase] = max(found.get(phrase, 0), score)
    bad = re.compile(r"\b(movie|full|film|trailer|song|lyrics|game|gorilla tag|horror|scary|minecraft|roblox|cartoon|drawing|ai|"
                     r"real or fake|died|death|dead|kill|attack|blood)\b")
    ranked = [k for k, _ in sorted(found.items(), key=lambda kv: -kv[1]) if not bad.search(k)]
    primary = next((k for k in ranked if len(k.split()) >= 2 and k in found and any(
        w in k for w in _words(sd[0] if sd else ""))), ranked[0] if ranked else "")
    return {"primary": primary, "keywords": ranked[:20]}


# ---------------------------------------------------------------- LLM pass (title, opening, translations)
# The biggest YouTube audiences after English (plus Urdu and Bengali for South Asia).
LANGS = {"es": "Spanish", "pt": "Portuguese", "hi": "Hindi", "ar": "Arabic", "id": "Indonesian", "fr": "French",
         "de": "German", "ru": "Russian", "ja": "Japanese", "tr": "Turkish", "vi": "Vietnamese", "ko": "Korean",
         "it": "Italian", "th": "Thai", "ur": "Urdu", "bn": "Bengali", "fil": "Filipino"}
DEFAULT_LANGS = list(LANGS)
SUGGEST_HL = {"fil": "tl"}                     # autocomplete's code for Filipino


def _title_problems(title: str, primary: str, script: dict) -> list[str]:
    from src.script import text_problems
    p = []
    if not 20 <= len(title) <= 70:
        p.append("title must be 20-70 characters")
    if len(EMOJI.findall(title)) > (2 if script.get("kind") == "funny" else 1):
        p.append("too many emojis in the title")
    if re.match(r"^[\w' ]{2,30}:\s", title) and not title.lower().startswith("pov:"):
        p.append("no 'Animal: Subtitle' colon titles, write it as one natural line")
    if not has_keyword(title, primary):
        p.append(f"title must contain the keyword '{primary}' (or its main word)")
    return p + text_problems(title)


def _llm(script: dict, kw: dict) -> dict:
    from src.llm import generate_json
    keep_title = bool(script.get("hand_written"))
    blob = _blob(script)[:1500]
    from src.rivals import brief
    user = f"""You are a YouTube SEO expert for the animal channel "{CONFIG['name']}" ({CONFIG.get('tagline', '')}).
Video type: {'YouTube Short' if script.get('type') == 'short' else 'long video'}, kind: {script.get('kind') or 'wildlife'}.
Current title: {script.get('title')}
Script: {blob}
Real YouTube searches people type, best match first: {kw['keywords'][:14]}
Primary keyword: {kw['primary']}

Return JSON only:
{{"title": "{'(keep the current title exactly)' if keep_title else 'optimized title'}",
  "lead": "first line of the description, max 150 characters",
  "tags": ["15-20 lowercase tags"], "hashtags": ["#..", "#..", "#.."]}}

Rules:
- Title: {'copy the current title unchanged.' if keep_title else 'keep the curiosity hook of the current title but put the primary keyword (or its main word, e.g. the animal or the name) in the first 40 characters. 20-70 characters. No clickbait that the video does not deliver. Max one emoji. No "Animal: Subtitle" colon titles.'}
{'' if keep_title else brief('long' if script.get('type') == 'long' else 'short')}
- Lead: one natural, exciting sentence that contains the primary keyword word for word and makes people want to watch. No hashtags.
- Tags: exact search phrases from the list first, then the animal, the name, the place, broad ones (animals, wildlife, true story / funny animals).
- Hashtags: exactly 3, the first about the animal or the name, lowercase, no spaces.
- Never use the words educational, study, lesson, blood, kill."""

    def check(d: dict) -> list[str]:
        p = [] if keep_title else _title_problems(str(d.get("title", "")), kw["primary"], script)
        lead = str(d.get("lead", ""))
        if not 30 <= len(lead) <= 170:
            p.append("lead must be 30-150 characters")
        if not isinstance(d.get("tags"), list) or len(d["tags"]) < 8:
            p.append("give 15-20 tags")
        return p
    data, _ = generate_json("You write YouTube metadata that ranks in search and gets clicks. JSON only.",
                            user, 2200, validate=check)
    return data


def _translate(script: dict, pack: dict) -> dict:
    """Title + short description in every big YouTube language, plus the phrase locals would search."""
    from src.llm import generate_json
    langs = [l for l in SEO.get("localize", DEFAULT_LANGS) if l in LANGS and l != CONFIG.get("language", "en")]
    if not langs:
        return {}
    body = str(script.get("description", "")).strip()[:400]
    user = f"""Translate this YouTube video's metadata for native speakers so it ranks in their own YouTube search.
Title: {pack.get('title') or script['title']}
Opening line: {pack.get('lead') or ''}
Description: {body}
English keyword: {pack.get('primary')}

Return JSON only: {{{', '.join(f'"{l}": {{"title": "...", "description": "...", "keyword": "..."}}' for l in langs)}}}
({', '.join(f'{l} = {LANGS[l]}' for l in langs)})

Rules:
- title: natural, catchy, max 90 characters, the local keyword early, keep names and emojis. Not word for word.
- description: the opening line + description in 1-3 natural sentences, max 300 characters. No hashtags, no links.
- keyword: 2-4 words a native speaker would type into YouTube search to find this video, in their own script.
- Never words meaning educational, study, lesson, blood, kill."""

    def check(d: dict) -> list[str]:
        ok = [l for l in langs if isinstance(d.get(l), dict) and d[l].get("title") and d[l].get("description")]
        return [] if len(ok) >= max(1, len(langs) * 2 // 3) else [f"give all {len(langs)} languages: {langs}"]
    data, _ = generate_json("You are a native-level YouTube localization expert. JSON only.", user, 6000,
                            validate=check)
    from src.script import text_problems
    out = {}
    for l in langs:
        v = data.get(l)
        if isinstance(v, dict) and v.get("title") and v.get("description") and not text_problems(
                f"{v.get('title')} {v.get('description')}"):
            out[l] = {"title": str(v["title"]).strip()[:100], "description": str(v["description"]).strip()[:600],
                      "keyword": str(v.get("keyword", "")).strip().lower()[:60]}
    return out


def local_searches(locs: dict) -> dict[str, list[str]]:
    """Real autocomplete searches for each language's keyword (they become tags, which work in every language)."""
    out = {}
    for lang, v in locs.items():
        kw = v.get("keyword", "")
        if not kw:
            continue
        hl = SUGGEST_HL.get(lang, lang)
        sugg = [x for x in suggest(kw, hl, "") if any(w in x for w in kw.split() if len(w) > 2)]
        out[lang] = list(dict.fromkeys([kw] + sugg[:2]))
    return out


# ---------------------------------------------------------------- the package
def prepare(script: dict, ai: bool = True) -> dict:
    """Compute (once) script['seo'] = title, lead, tags, hashtags, localizations, keywords. Never raises.
    `ai`: False for test renders, which are never uploaded and need no free AI requests for titles and translations."""
    if script.get("seo") or not SEO.get("enabled", True):
        return script.get("seo") or {}
    try:
        kw = research(script)
    except Exception as exc:  # noqa: BLE001
        print(f"[seo] keyword research skipped: {exc}")
        kw = {"primary": "", "keywords": []}
    ai = ai and SEO.get("llm", True)
    pack: dict = {"primary": kw["primary"], "keywords": kw["keywords"]}
    if ai and kw["primary"]:
        try:
            pack.update({k: v for k, v in _llm(script, kw).items() if k in ("title", "lead", "tags", "hashtags")})
        except Exception as exc:  # noqa: BLE001  (free LLMs all busy: keep the writer's metadata)
            print(f"[seo] LLM pass skipped: {str(exc)[:200]}")
    pack["title"] = best_title(script, pack)
    if ai:
        try:                                   # global reach: native titles + descriptions + local searches
            pack["localizations"] = _translate(script, pack)
            pack["local_keywords"] = local_searches(pack["localizations"])
        except Exception as exc:  # noqa: BLE001
            print(f"[seo] translations skipped: {str(exc)[:200]}")
    script["seo"] = pack
    print(f"[seo] keyword '{pack['primary']}' | title: {pack['title']} | {len(pack['keywords'])} searches found | "
          f"{len(pack.get('localizations') or {})} languages")
    return pack


def best_title(script: dict, pack: dict) -> str:
    orig = str(script["title"]).strip()
    primary = pack.get("primary", "")
    if script.get("hand_written"):          # the creator's own words stay; just make sure search can find it
        if primary and not has_keyword(orig, primary):
            suffix = " | " + primary.title()
            if len(orig) + len(suffix) <= 75:
                return orig + suffix
        return orig[:100]
    new = str(pack.get("title") or "").strip()
    if new and not _title_problems(new, primary, script):
        return new
    return orig[:100]


def tags(script: dict, base: list[str]) -> list[str]:
    """Exact searches first, then the writer's tags, the brand and the broad ones, within 500 characters."""
    pack = script.get("seo") or {}
    local = [v[0] for v in (pack.get("local_keywords") or {}).values() if v]
    pool = ([pack.get("primary", "")] + list(pack.get("tags") or [])[:12] + list(pack.get("keywords") or [])[:6]
            + list(script.get("tags") or [])[:6] + [CONFIG["name"].lower()] + local
            + list(pack.get("tags") or [])[12:] + list(base))
    seen, out, total = set(), [], 0
    for t in pool:
        t = re.sub(r"[<>,\"]", "", str(t)).strip().lstrip("#").lower()
        cost = len(t) + (2 if " " in t else 0) + (1 if out else 0)   # quotes for multi-word tags + comma
        if t and t not in seen and len(t) <= 100 and total + cost <= 490:
            seen.add(t)
            out.append(t)
            total += cost
    return out


def hashtags(script: dict) -> list[str]:
    pack = script.get("seo") or {}
    funny = script.get("kind") == "funny"
    pool = list(script.get("hashtags") or []) + list(pack.get("hashtags") or []) + (
        ["#funnyanimals", "#funnypets", "#animals"] if funny else ["#animals", "#wildlife", "#truestory"])
    out = []
    for h in pool:
        h = "#" + re.sub(r"[^\w]", "", str(h).lstrip("#").lower())
        if len(h) > 2 and h not in out and h != "#shorts":
            out.append(h)
    return out[:3]


def valid_chapters(chapters: list[tuple[float, str]] | None) -> list[tuple[float, str]]:
    """YouTube only shows chapters if the first is at 0:00, there are >= 3, and each is >= 10 s long."""
    if not chapters:
        return []
    ch = sorted((float(t), str(n).strip()) for t, n in chapters if str(n).strip())
    if ch and ch[0][0] > 0:
        ch = ([(0.0, "Intro")] + ch) if ch[0][0] >= 10 else [(0.0, ch[0][1])] + ch[1:]
    out: list[tuple[float, str]] = []
    for t, n in ch:
        if not out or t - out[-1][0] >= 10:
            out.append((t, n))
    return out if len(out) >= 3 else []


def localizations(script: dict, english_desc: str) -> dict:
    loc = (script.get("seo") or {}).get("localizations") or {}
    out = {}
    for lang, v in loc.items():
        if lang not in LANGS or lang == CONFIG.get("language", "en") or not isinstance(v, dict):
            continue
        title = re.sub(r"[<>]", "", str(v.get("title", "")).strip())[:100]
        text = re.sub(r"[<>]", "", str(v.get("description") or v.get("lead") or "").strip())
        if title and text:
            out[lang] = {"title": title, "description": (text + "\n\n" + english_desc)[:4900]}
    return out


# ---------------------------------------------------------------- captions
def _srt_ts(t: float) -> str:
    ms = int(round(max(t, 0) * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def srt(cues: list[tuple[float, float, str]]) -> str:
    return "".join(f"{i}\n{_srt_ts(s)} --> {_srt_ts(e)}\n{text}\n\n" for i, (s, e, text) in enumerate(cues, 1))


def cues(lines, offsets: list[float], max_words: int = 7) -> list[tuple[float, float, str]]:
    """Caption cues from narration: word timings when the voice gave them, else one cue per line."""
    out = []
    for ln, off in zip(lines, offsets):
        words = getattr(ln, "words", None) or []
        if not words:
            out.append((off, off + ln.dur, ln.text))
            continue
        for i in range(0, len(words), max_words):
            chunk = words[i:i + max_words]
            end = off + (words[i + max_words][0] if i + max_words < len(words) else ln.dur)
            out.append((off + chunk[0][0], end, " ".join(w[2] for w in chunk)))
    return out
