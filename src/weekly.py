"""Weekly competitor comparison + self-improvement (runs Mondays on GitHub, ~3 min, ~10 API units).

1. Benchmarks top wildlife channels from public RSS feeds (no quota): views/day of their newest uploads,
   best titles, most common title words  -> data/competitor_insights.json (fed into every new script).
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
NS = {"a": "http://www.w3.org/2005/Atom", "m": "http://search.yahoo.com/mrss/",
      "yt": "http://www.youtube.com/xml/schemas/2015"}
UA = {"User-Agent": "Mozilla/5.0", "Accept-Language": "en-US,en;q=0.9"}
# "I rescued abandoned puppies" clips top the charts, but YouTube does not pay channels built on animals in distress
BAIT = re.compile(r"\b(rescu\w*|abandon\w*|stray\w*|distress\w*|suffer\w*|injur\w*|starv\w*|adopt\w*|saved from)\b", re.I)


def safe(texts) -> list[str]:
    return [str(t) for t in texts or [] if not BAIT.search(str(t))]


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
            pub = datetime.fromisoformat(e.findtext("a:published", "", NS).replace("Z", "+00:00"))
            stats = e.find("m:group/m:community/m:statistics", NS)
            views = int(stats.get("views", 0)) if stats is not None else 0
            days = max(0.5, (now - pub).total_seconds() / 86400)
            rows.append({"channel": handle, "title": title, "views": views, "vpd": views / days * weight,
                         "published": pub.isoformat(), "hour_utc": pub.hour, "weekday": pub.strftime("%A")})
    save_json(IDS, cache)
    rows.sort(key=lambda r: r["vpd"], reverse=True)
    words = Counter(w for r in rows[:40] for w in re.findall(r"[a-z']+", r["title"].lower()) if w not in STOP and len(w) > 2)
    top = rows[:40]
    data = {"updated": now.isoformat(), "top_titles": safe(r["title"] for r in rows[:30])[:12],
            "top_words": [w for w, _ in words.most_common(25)],
            "best_hours_utc": Counter(r["hour_utc"] for r in top).most_common(5),
            "best_days": Counter(r["weekday"] for r in top).most_common(4),
            "median_title_len": statistics.median([len(r["title"]) for r in top]) if top else 0,
            "rows": rows[:60]}
    save_json(INSIGHTS, data)
    return data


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
                        "format": u.get("format"), "voice": u.get("voice"), "views": int(s.get("viewCount", 0)),
                        "likes": int(s.get("likeCount", 0)), "comments": int(s.get("commentCount", 0)),
                        "vpd": int(s.get("viewCount", 0)) / days})
    try:   # retention (needs yt-analytics.readonly; skipped if the token lacks it)
        from googleapiclient.discovery import build
        ya = build("youtubeAnalytics", "v2", credentials=yt._http.credentials, cache_discovery=False)
        end, start = date.today(), date.today() - timedelta(days=28)
        rep = ya.reports().query(ids="channel==MINE", startDate=str(start), endDate=str(end),
                                 metrics="averageViewPercentage,averageViewDuration", dimensions="video",
                                 maxResults=50, sort="-averageViewPercentage").execute()
        ret = {r[0]: (r[1], r[2]) for r in rep.get("rows", [])}
        for o in out:
            if o["id"] in ret:
                o["avg_viewed_pct"], o["avg_view_sec"] = ret[o["id"]]
    except Exception as exc:  # noqa: BLE001
        print(f"[weekly] retention unavailable: {exc}")
    return out


def reweight(mine: list[dict]) -> dict:
    learned = load_json(LEARNED, {})
    shorts = [m for m in mine if m.get("type") == "short"]
    if len(shorts) >= 6:
        med = statistics.median([m["vpd"] for m in shorts]) or 1
        story = [m for m in shorts if str(m.get("format", "")).startswith("story")]
        funny = [m for m in shorts if str(m.get("format", "")).startswith("funny")]
        classic = [m for m in shorts if m not in story and m not in funny]
        for field, key, base, subset in (("kind", "kind_weights", {"ally": .45, "hunt": .35, "clever": .2}, classic),
                                         ("format", "format_weights", {}, classic),
                                         ("kind", "story_weights", {"true": .3, "journey": .15, "pet": .3, "trained": .25}, story),
                                         ("format", "funny_weights", {}, funny)):
            if len(subset) < 4:
                continue
            groups = defaultdict(list)
            for m in subset:
                score = m["vpd"] / med * (1 + (m.get("avg_viewed_pct", 70) - 70) / 100)
                groups[m.get(field)].append(score)
            old = learned.get(key, base)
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
        print(f"[weekly] own stats unavailable: {exc}")
        mine = []
    learned = reweight(mine)
    ours = sorted(mine, key=lambda m: m["vpd"], reverse=True)
    asked = trending_questions()
    prompt = f"""You are the growth analyst for the wildlife YouTube channel {CONFIG['name']} (real footage, narrated Shorts
daily + long videos twice a week). Compare us with the leading wildlife channels and find our weaknesses.

Leaders' best recent titles (views/day order): {comp['top_titles']}
Words in their best titles: {comp['top_words']}
Their best upload hours UTC: {comp['best_hours_utc']}; days: {comp['best_days']}
Our recent videos (title | type | kind | format | views/day | avg % viewed | comments):
{chr(10).join(f"- {m['title']} | {m['type']} | {m['kind']} | {m['format']} | {m['vpd']:.0f} | {m.get('avg_viewed_pct', '?')} | {m['comments']}" for m in ours[:25]) or '- (no data yet: channel is new)'}

What people type into YouTube search about pets and clever animals right now: {asked}

Return JSON: {{"weaknesses": ["...5 concrete weaknesses vs the leaders..."],
 "tips": ["...5 short, specific instructions for next week's scripts (hooks, titles, pacing, topics)..."],
 "fresh_topics": [{{"kind": "ally|hunt|clever", "topic": "...true, well documented animal behaviour...",
                   "footage": ["animal word", "animal action", "habitat"]}}  ...10 items],
 "fresh_stories": [{{"kind": "pet|trained|true|journey", "id": "short-kebab-id", "title_seed": "one-line hook of the story",
                    "facts": ["5-6 short facts. true = a real, well documented individual animal (name, place, year);
                              journey = a real species' documented life challenge;
                              trained = a real animal that learned something astonishing (name, place, year);
                              pet = published research that answers one of the searches above about dogs, cats,
                              horses, parrots... Only facts you are sure of."],
                    "search": ["1-3 of the searches above it answers"],
                    "footage": ["species word", "species action", "habitat"]}}  ...8 items, at least 4 of them pet or trained, none involving animal
                    cruelty, staged rescues or gore],
 "schedule_note": "one sentence: keep or change our posting times and why"}}
Never suggest rescue, adoption or abandoned-animal angles, distress bait, gore, or calling the channel educational."""
    try:
        advice, _ = generate_json("You are a precise YouTube growth analyst. Reply with JSON only.", prompt, 3000,
                                  validate=lambda d: [] if d.get("tips") and d.get("fresh_topics") else ["missing keys"])
    except Exception as exc:  # noqa: BLE001
        advice = {"weaknesses": [], "tips": [], "fresh_topics": [], "schedule_note": f"LLM unavailable: {exc}"}
    learned["tips"] = safe(advice.get("tips"))[:5]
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
                and t.get("kind") in ("true", "journey", "pet", "trained") and not BAIT.search(str(t.get("title_seed", "")))
                and not text_problems(" ".join(map(str, t["facts"])))):
            stories.append({k: t[k] for k in ("kind", "id", "title_seed", "facts", "footage", "search") if k in t})
    save_json(DATA / "fresh_stories.json", stories[-80:])
    today = date.today().isoformat()
    md = [f"# {CONFIG['name']} weekly review, {today}", "",
          "## Leaders this week", *[f"- {r['channel']}: {r['title']} ({r['views']:,} views)" for r in comp["rows"][:10]], "",
          "## Our videos", *([f"- {m['title']}: {m['views']:,} views, {m['vpd']:.0f}/day, "
                              f"{m.get('avg_viewed_pct', '?')}% viewed, {m['comments']} comments" for m in ours[:20]]
                             or ["- no published videos yet"]), "",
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
