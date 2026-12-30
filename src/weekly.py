"""Weekly competitor comparison + self-improvement (runs Sunday night on GitHub, ~3 min, ~315 API units).

1. Benchmarks top wildlife channels from public RSS feeds (no quota): views/day of their newest uploads,
   best titles, most common title words  -> data/competitor_insights.json (fed into every new script).
   Also lists public animal Shorts of the last months with over a million views -> data/viral_hits.json.
2. Reads our own last 4 weeks: views, likes, comments and (if allowed) average % viewed per video.
3. Re-weights topic kinds (ally / hunt / clever) and narrative formats toward what our viewers watch.
4. Asks the free LLM to compare us with the leaders, list our weaknesses with concrete fixes and propose
   10 fresh true-behaviour topics  -> data/learned.json, data/fresh_topics.json, reports/weekly_DATE.md
"""
from __future__ import annotations

import re
import statistics
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone

from src.demand import trending_questions
from src.common import CONFIG, DATA, ROOT, load_json, save_json
from src.llm import generate_json
from src.script import text_problems

INSIGHTS = DATA / "competitor_insights.json"
LEARNED = DATA / "learned.json"
IDS = DATA / "competitor_ids.json"
HITS = DATA / "viral_hits.json"           # public animal Shorts with over a million views, whole of YouTube
RETENTION = DATA / "retention.json"       # video id -> stayed / avg_viewed_pct; last known values when the API is off
NS = {"a": "http://www.w3.org/2005/Atom", "m": "http://search.yahoo.com/mrss/",
      "yt": "http://www.youtube.com/xml/schemas/2015"}
UA = {"User-Agent": "Mozilla/5.0", "Accept-Language": "en-US,en;q=0.9"}
# "I rescued abandoned puppies" clips top the charts, but YouTube does not pay channels built on animals in distress
BAIT = re.compile(r"\b(rescu\w*|abandon\w*|stray\w*|distress\w*|suffer\w*|injur\w*|starv\w*|adopt\w*|saved from)\b", re.I)


# YouTube's own help pages: publish time, upload frequency and tags do not decide long-term reach, and "subscribe"
# lines break the loop. A script cannot act on such tips, so they never reach the writer.
NOT_A_SCRIPT_TIP = re.compile(r"\b(UTC|hashtags?|tags?|publish\w*|upload\w*|post(?:ing|ed)? (?:time|at|on|daily)|schedul\w*|"
                              r"subscrib\w*|call[- ]to[- ]action|CTA)\b"
                              # and these break our own script rules (slow "did you know" hooks, length, banned words)
                              r"|did you know|have you ever|\b\d+ (?:seconds|words) total|under \d+ (?:seconds|words)|"
                              r"explained|rescued?|educational|science|scientific|BBC|earth\b", re.I)


def safe(texts) -> list[str]:
    return [str(t) for t in texts or [] if not BAIT.search(str(t))]


def script_tips(texts) -> list[str]:
    return [t for t in safe(texts) if not NOT_A_SCRIPT_TIP.search(t)][:5]


STOP = set("the a an of to in and for is are on how why what you your this that with it its from by at as was be i we "
           "they my our their will can just do does did not no vs about into than more most new shorts short".split())


def _get(url: str) -> str:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=25) as r:
        return r.read().decode("utf-8", "replace")


def _channel_id(handle: str, cache: dict) -> str | None:
    if handle not in cache:
        try:
            html = _get(f"https://www.youtube.com/@{handle}")
            m = re.search(r'"(?:channelId|externalId)":"(UC[\w-]{22})"', html)
            if m:
                cache[handle] = m.group(1)
        except Exception as exc:  # noqa: BLE001
            print(f"[weekly] @{handle}: {exc}")
    return cache.get(handle)


def _about_animals(title: str) -> bool:
    from src.rivals import ANIMALISH
    from src.studio import _animal_in
    return bool(_animal_in(title) or ANIMALISH.search(title))


def benchmark() -> dict:
    cache = load_json(IDS, {})
    now = datetime.now(timezone.utc)
    rows = []
    for handle, weight in CONFIG["competitors"].items():
        cid = _channel_id(handle, cache)
        if not cid:
            continue
        try:
            root = ET.fromstring(_get(f"https://www.youtube.com/feeds/videos.xml?channel_id={cid}"))
        except Exception as exc:  # noqa: BLE001
            print(f"[weekly] feed {handle}: {exc}")
            continue
        for e in root.findall("a:entry", NS):
            title = e.findtext("a:title", "", NS)
            if not _about_animals(title):                    # BBC Earth's concrete and moon rocks taught us nothing
                continue
            pub = datetime.fromisoformat(e.findtext("a:published", "", NS).replace("Z", "+00:00"))
            stats = e.find("m:group/m:community/m:statistics", NS)
            views = int(stats.get("views", 0)) if stats is not None else 0
            days = max(0.5, (now - pub).total_seconds() / 86400)
            rows.append({"channel": handle, "title": title, "views": views, "vpd": views / days * weight,
                         "published": pub.isoformat(), "hour_utc": pub.hour, "weekday": pub.strftime("%A")})
    save_json(IDS, cache)
    rows.sort(key=lambda r: r["vpd"], reverse=True)
    words = Counter(w for r in rows[:40] for w in re.findall(r"[a-z']+", r["title"].lower()) if w not in STOP and len(w) > 2 and not BAIT.search(w))
    top = rows[:40]
    data = {"updated": now.isoformat(), "top_titles": safe(r["title"] for r in rows[:30])[:12],
            "top_words": [w for w, _ in words.most_common(25)],
            "best_hours_utc": Counter(r["hour_utc"] for r in top).most_common(5),
            "best_days": Counter(r["weekday"] for r in top).most_common(4),
            "median_title_len": statistics.median([len(r["title"]) for r in top]) if top else 0,
            "rows": rows[:60]}
    save_json(INSIGHTS, data)
    return data


HIT_SEARCHES = ("smart animal", "animals helping each other", "true animal story")   # 100 of our 10,000 daily units each
NOT_REAL = re.compile(r"roblox|minecraft|animal hospital|animation|cartoon|songs?\b|\bkids?\b|nursery|drawing|\bgame\w*|toys?\b", re.I)
HIT_VIEWS, HIT_DAYS = 1_000_000, 180


def viral_hits(yt) -> list[dict]:
    """Public English animal Shorts of the last HIT_DAYS with at least HIT_VIEWS views, biggest first. Titles are
    shown to the writer as style, never to copy. The last known list stays when YouTube does not answer."""
    since = (datetime.now(timezone.utc) - timedelta(days=HIT_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    ids = []
    try:
        for q in HIT_SEARCHES:
            res = yt.search().list(part="id", q=q, type="video", videoDuration="short", order="viewCount",
                                   relevanceLanguage="en", publishedAfter=since, maxResults=25).execute()
            ids += [i["id"]["videoId"] for i in res.get("items", []) if i["id"]["videoId"] not in ids]
        rows = []
        for i in range(0, len(ids), 50):
            for v in yt.videos().list(part="snippet,statistics", id=",".join(ids[i:i + 50])).execute().get("items", []):
                title = re.sub(r"\s*#\S+", "", v["snippet"]["title"]).strip()
                views = int(v["statistics"].get("viewCount", 0))
                if views >= HIT_VIEWS and len(title) >= 12 and _latin(title) and safe([title]) and not NOT_REAL.search(v["snippet"]["title"]):
                    rows.append({"title": title, "views": views, "channel": v["snippet"].get("channelTitle", ""), "id": v["id"]})
    except Exception as exc:  # noqa: BLE001
        print(f"[weekly] viral hits unavailable, keeping the last list: {exc}")
        return load_json(HITS, [])
    rows = sorted(rows, key=lambda r: r["views"], reverse=True)[:20]
    if rows:
        save_json(HITS, rows)
    return rows or load_json(HITS, [])


def _latin(title: str) -> bool:
    letters = [c for c in title if c.isalpha()]
    return bool(letters) and sum(c.isascii() for c in letters) / len(letters) > 0.9


def our_stats() -> list[dict]:
    from src.upload import client
    used = [u for u in load_json(DATA / "used_topics.json", []) if u.get("video_id")][-40:]
    if not used:
        return []
    yt = client()
    by_id = {u["video_id"]: u for u in used}
    out = []
    for i in range(0, len(used), 50):
        ids = ",".join(list(by_id)[i:i + 50])
        for v in yt.videos().list(part="statistics,snippet", id=ids).execute().get("items", []):
            s = v["statistics"]
            pub = datetime.fromisoformat(v["snippet"]["publishedAt"].replace("Z", "+00:00"))
            days = max(0.5, (datetime.now(timezone.utc) - pub).total_seconds() / 86400)
            u = by_id[v["id"]]
            out.append({"id": v["id"], "title": v["snippet"]["title"], "type": u.get("type"), "kind": u.get("kind"),
                        "format": u.get("format"), "voice": u.get("voice"), "look": u.get("look") or {}, "views": int(s.get("viewCount", 0)),
                        "likes": int(s.get("likeCount", 0)), "comments": int(s.get("commentCount", 0)),
                        "vpd": int(s.get("viewCount", 0)) / days})
    known = load_json(RETENTION, {})
    try:   # needs yt-analytics.readonly in the token and the YouTube Analytics API enabled in the Google project
        from googleapiclient.discovery import build
        ya = build("youtubeAnalytics", "v2", credentials=yt._http.credentials, cache_discovery=False)
        known.update(retention(ya))
        save_json(RETENTION, known)
    except Exception as exc:  # noqa: BLE001
        print(f"[weekly] retention unavailable, using the last known numbers: {exc}")
    for o in out:
        o.update(known.get(o["id"], {}))
    return out


def retention(ya) -> dict:
    """{video id: stayed, avg_viewed_pct, subs}. `stayed` = engaged views / views in %: close to Studio's "stayed to
    watch" (48 against 54 on our elephant Short), the number that says whether the first second worked."""
    end, start = date.today(), date.today() - timedelta(days=60)
    ask = dict(ids="channel==MINE", startDate=str(start), endDate=str(end), dimensions="video", maxResults=200, sort="-views")
    rep = ya.reports().query(metrics="views,engagedViews,averageViewPercentage,subscribersGained", **ask).execute()
    return {vid: {"stayed": round(100 * engaged / views, 1), "avg_viewed_pct": round(pct, 1), "subs": subs}
            for vid, views, engaged, pct, subs in rep.get("rows", []) if views >= MIN_VIEWS}


MIN_VIEWS = 100          # fewer views than this say nothing about the first second


def _median(values, default: float) -> float:
    values = list(values)
    return (statistics.median(values) if values else default) or default


def appeal(m: dict, shorts: list[dict]) -> float:
    """1.0 = our usual Short. Views a day alone mostly reward the newest video, so half of the score is what viewers
    did: stayed instead of swiping, and how much they watched (a loop counts, but not without limit)."""
    reach = m["vpd"] / _median((x["vpd"] for x in shorts), 1)
    if "stayed" not in m:
        return min(3.0, reach)
    kept = m["stayed"] / _median((x["stayed"] for x in shorts if "stayed" in x), 38)
    watched = min(1.3, max(0.6, m.get("avg_viewed_pct", 65) / 65))
    return 0.5 * min(3.0, reach) + 0.5 * min(3.0, kept * watched)


TEST_SIZE, TEST_GAP = 8, 5.0


def title_test(mine: list[dict]) -> dict:
    """Shorts with and without the hook title over the picture (look.opening_title): who stayed? A winner needs
    TEST_SIZE Shorts on each side and TEST_GAP points between them."""
    side = {t: [m["stayed"] for m in mine if "stayed" in m and (m.get("look") or {}).get("title") == t]
            for t in ("on", "off")}
    res = {t: {"n": len(v), "stayed": round(statistics.mean(v), 1) if v else None} for t, v in side.items()}
    if min(len(v) for v in side.values()) >= TEST_SIZE:
        gap = res["on"]["stayed"] - res["off"]["stayed"]
        if abs(gap) >= TEST_GAP:
            res["winner"] = "on" if gap > 0 else "off"
    return res


def reweight(mine: list[dict]) -> dict:
    learned = load_json(LEARNED, {})
    shorts = [m for m in mine if m.get("type") == "short"]
    if len(shorts) >= 6:
        story = [m for m in shorts if str(m.get("format", "")).startswith("story_")]
        funny = [m for m in shorts if str(m.get("format", "")).startswith("funny")]
        classic = [m for m in shorts if m not in story and m not in funny]
        for field, key, base, subset in (("kind", "kind_weights", {"ally": .45, "hunt": .35, "clever": .2}, classic),
                                         ("format", "format_weights", {}, classic),
                                         ("kind", "story_weights", {"true": .3, "journey": .15, "pet": .3, "trained": .25, "pact": .4, "seen": .3}, story),
                                         ("format", "funny_weights", {}, funny)):
            if len(subset) < 4:
                continue
            groups = defaultdict(list)
            for m in subset:
                groups[m.get(field)].append(appeal(m, shorts))
            old = learned.get(key, base)
            if field == "kind":                      # kinds that got in by mistake (ally and clever among the stories)
                old = {k: w for k, w in old.items() if k in base}
            new = dict(old)
            for g, scores in groups.items():
                if g:   # move 30% toward observed performance, never below 0.08 so every kind keeps being tested
                    new[g] = max(0.08, round(0.7 * old.get(g, 1 if field == "format" else .3) +
                                             0.3 * statistics.mean(scores) * old.get(g, 1 if field == "format" else .3), 3))
            learned[key] = new
    return learned


def run() -> str:
    comp = benchmark()
    try:
        mine = our_stats()
    except Exception as exc:  # noqa: BLE001
        if "quota" in str(exc).lower():      # a review without our own numbers teaches nothing: leave it for the next night
            raise
        print(f"[weekly] own stats unavailable: {exc}")
        mine = []
    try:
        from src.upload import client
        hits = viral_hits(client())
    except Exception as exc:  # noqa: BLE001
        print(f"[weekly] viral hits unavailable: {exc}")
        hits = load_json(HITS, [])
    learned = reweight(mine)
    test = title_test(mine)
    if test.get("winner"):
        learned["opening_title"] = test["winner"]
    ours = sorted(mine, key=lambda m: (m.get("stayed", 0), m["vpd"]), reverse=True)
    asked = trending_questions()
    from src.rivals import STUDY, _sentence
    measured = [_sentence(f) for f in load_json(STUDY, {}).get("found", [])]
    prompt = f"""You are the growth analyst for the wildlife YouTube channel {CONFIG['name']} (real footage, narrated Shorts
daily + long videos twice a week). Compare us with the leading wildlife channels and find our weaknesses.

Leaders' best recent titles (views/day order): {comp['top_titles']}
Animal Shorts from all of YouTube with over a million views: {[f"{h['title']} ({h['views'] / 1e6:.0f}M)" for h in hits[:12]]}
Measured differences between the biggest and the usual videos of top animal channels: {measured or '(none yet)'}
What decides reach on Shorts: how many people stay instead of swiping away in the first second, how much of it they
watch, and whether they liked it. Publish time, tags and upload frequency do not, so give no tips about them.

Our recent videos, best "stayed" first (title | type | kind | format | stayed % | avg % viewed | views/day | comments):
{chr(10).join(f"- {m['title']} | {m['type']} | {m['kind']} | {m['format']} | {m.get('stayed', '?')} | {m.get('avg_viewed_pct', '?')} | {m['vpd']:.0f} | {m['comments']}" for m in ours[:25]) or '- (no data yet: channel is new)'}

What people type into YouTube search about pets and clever animals right now: {asked}

Return JSON: {{"weaknesses": ["...5 concrete weaknesses vs the leaders..."],
 "tips": ["...5 short, specific instructions for next week's scripts (first line, first picture, titles, pacing, topics), drawn from what our best 'stayed' videos have in common; warm stories, never "the science behind it" or a channel's name..."],
 "fresh_topics": [{{"kind": "ally|hunt|clever", "topic": "...true, well documented animal behaviour...",
                   "footage": ["animal word", "animal action", "habitat"]}}  ...10 items],
 "fresh_stories": [{{"kind": "pet|trained|true|journey|pact", "id": "short-kebab-id", "title_seed": "one-line hook of the story",
                    "facts": ["5-6 short facts. true = a real, well documented individual animal (name, place, year);
                              pact = a real species whose members protect, teach or feed each other;
                              journey = a real species' documented life challenge;
                              trained = a real animal that learned something astonishing (name, place, year);
                              pet = published research that answers one of the searches above about dogs, cats,
                              horses, parrots... Only facts you are sure of."],
                    "search": ["1-3 of the searches above it answers"],
                    "footage": ["species word", "species action", "habitat"]}}  ...8 items, at least 3 of them pact and 3 pet or trained, none involving animal
                    cruelty, staged rescues or gore],
 "schedule_note": "one sentence: keep or change our posting times and why"}}
Never suggest rescue, adoption or abandoned-animal angles, distress bait, gore, or calling the channel educational."""
    try:
        advice, _ = generate_json("You are a precise YouTube growth analyst. Reply with JSON only.", prompt, 3000,
                                  validate=lambda d: [] if d.get("tips") and d.get("fresh_topics") else ["missing keys"])
    except Exception as exc:  # noqa: BLE001
        advice = {"weaknesses": [], "tips": [], "fresh_topics": [], "schedule_note": f"LLM unavailable: {exc}"}
    learned["tips"] = script_tips(advice.get("tips")) or script_tips(learned.get("tips"))
    learned["updated"] = datetime.now(timezone.utc).isoformat()
    save_json(LEARNED, learned)
    fresh = load_json(DATA / "fresh_topics.json", [])
    known = {t["topic"].lower() for t in fresh}
    for t in advice.get("fresh_topics", []):
        if isinstance(t, dict) and t.get("topic") and t.get("footage") and t["topic"].lower() not in known:
            fresh.append({"kind": t.get("kind", "ally"), "topic": t["topic"], "footage": list(t["footage"])[:3]})
    save_json(DATA / "fresh_topics.json", fresh[-120:])
    stories = load_json(DATA / "fresh_stories.json", [])
    known = {t["id"] for t in stories} | {t["id"] for t in load_json(ROOT / "content" / "stories.json", {}).get("stories", [])}
    for t in advice.get("fresh_stories", []):
        if (isinstance(t, dict) and t.get("id") and t.get("facts") and t.get("footage") and t["id"] not in known
                and t.get("kind") in ("true", "journey", "pet", "trained", "pact") and not BAIT.search(str(t.get("title_seed", "")))
                and not text_problems(" ".join(map(str, t["facts"])))):
            stories.append({k: t[k] for k in ("kind", "id", "title_seed", "facts", "footage", "search") if k in t})
    save_json(DATA / "fresh_stories.json", stories[-80:])
    today = date.today().isoformat()
    md = [f"# {CONFIG['name']} weekly review, {today}", "",
          "## Leaders this week", *[f"- {r['channel']}: {r['title']} ({r['views']:,} views)" for r in comp["rows"][:10]], "",
          "## Animal Shorts with over a million views", *([f"- {h['channel']}: {h['title']} ({h['views']:,} views)" for h in hits[:10]]
                                                           or ["- none read yet"]), "",
          "## Our videos, by how many people stayed", *([f"- {m['title']}: {m.get('stayed', '?')}% stayed, {m['views']:,} views, {m['vpd']:.0f}/day, "
                              f"{m.get('avg_viewed_pct', '?')}% viewed, {m.get('subs', '?')} new subscribers, {m['comments']} comments" for m in ours[:20]]
                             or ["- no published videos yet"]), "",
          "## Test: hook title over the first 2 seconds",
          *[f"- title {t}: {test[t]['n']} Shorts, {test[t]['stayed'] or '?'}% stayed" for t in ("on", "off")],
          f"- result: {'title ' + test['winner'] + ' wins, used from now on' if test.get('winner') else 'not clear yet'}", "",
          "## Weaknesses found", *[f"- {w}" for w in advice.get("weaknesses", [])], "",
          "## Fixes applied to next week's scripts", *[f"- {t}" for t in learned["tips"]], "",
          f"## Topic weights now\n- stories: {learned.get('story_weights', 'default')}\n- kinds: {learned.get('kind_weights', 'default')}\n- formats: {learned.get('format_weights', 'default')}",
          "", f"## Schedule\n{advice.get('schedule_note', '')}", ""]
    path = ROOT / "reports" / f"weekly_{today}.md"
    path.parent.mkdir(exist_ok=True)
    path.write_text("\n".join(md), encoding="utf-8")
    (ROOT / "reports" / "latest.md").write_text("\n".join(md), encoding="utf-8")
    print("\n".join(md))
    return str(path)


if __name__ == "__main__":
    run()
