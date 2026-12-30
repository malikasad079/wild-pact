"""Every video is reviewed twice, without Claude.

1. Before the upload (final_check): one look at the finished Short by a free vision model. A public video's file can never
   be swapped on YouTube, so a fault has to be found here: no animal in the first picture, pictures that contradict the
   words, unreadable text. A Short that fails is not uploaded and the run takes another script.
2. Every night (run), ~5 of the 10,000 free API units, in the owner's order: the channel (growth, way to monetization),
   then each published video by its numbers and its state on YouTube, then what the top animal channels do and where we are
   weaker (src/rivals.py, ~70 units more and up to three free AI requests), then the decisions for the next scripts.
   -> data/reviews.json (the script writer reads the best and weakest openings and which kinds of story to lean to),
   reports/videos.md
"""
from __future__ import annotations

import subprocess
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from src.common import DATA, ROOT, duration, ffmpeg, load_json, save_json

REVIEWS = DATA / "reviews.json"
MIN_VIEWS, MIN_DAYS = 100, 3          # numbers from fewer views or a younger video say nothing yet
STRONG, WEAK = 1.2, 0.75              # against our own median
MAX_WRONG = 0.34                      # share of pictures that may miss the words before a Short is held back
# support.google.com/youtube/answer/12843009 and /13429240 (Dec 2026); the ad-money line doubles on 1 Feb 2027
GOALS = {"Fan funding": (500, 3000, 3_000_000), "Ad money (from 1 Feb 2027)": (1000, 8000, 20_000_000)}


# ---------------------------------------------------------------- before the upload
def _sheet(video: Path, times: list[float]) -> bytes:
    """The very first picture and one from the middle of every line, numbered, in one image."""
    n = len(times)
    inputs = [a for t in times for a in ("-ss", f"{t:.2f}", "-t", "0.2", "-i", str(video))]
    cells = ";".join(f"[{i}:v]trim=end_frame=1,scale=300:-2,drawtext=text='{i + 1}':x=8:y=6:fontsize=40:fontcolor=yellow:borderw=4"
                     f":bordercolor=black:font='DejaVu Sans'[c{i}]" for i in range(n))
    cols = min(4, n)
    layout = "|".join(f"{(i % cols) * 300}_{'+'.join(['h0'] * (i // cols)) or 0}" for i in range(n))
    r = subprocess.run([ffmpeg(), "-loglevel", "error", *inputs, "-filter_complex",
                        f"{cells};{''.join(f'[c{i}]' for i in range(n))}xstack=inputs={n}:layout={layout}:fill=black",
                        "-frames:v", "1", "-f", "image2pipe", "-c:v", "mjpeg", "-q:v", "4", "-"], capture_output=True)
    if r.returncode or not r.stdout:
        raise RuntimeError(f"no pictures from {video.name}: {r.stderr[-200:]!r}")
    return r.stdout


def _moments(script: dict, cues: list | None, total: float) -> list[tuple[float, str]]:
    """(second, spoken words) for the first picture and up to 10 lines."""
    lines = [str(x["text"]) for x in script["lines"]]
    sizes = [max(1, len(t.split())) for t in lines]
    spoken = min(total, float(cues[-1][1])) if cues else total
    out, at = [(0.05, lines[0])], 0.0
    for text, size in zip(lines, sizes):
        span = spoken * size / sum(sizes)
        out.append((min(total - 0.3, at + span * 0.6), text))
        at += span
    return out[:1] + out[1:][:10]


def _judge(data: dict, count: int) -> list[str]:
    """The model's answer -> real problems only; jokes, moods and calm pictures are fine."""
    pics = {}
    for p in data.get("pictures") or []:
        try:
            pics[int(p["n"])] = p
        except (KeyError, TypeError, ValueError):
            continue
    if len(pics) < 0.7 * count:
        raise ValueError("not every picture was described")
    out = []
    first = pics.get(1, {})
    if first.get("animal_visible") is False:
        out.append("the first picture shows no animal")
    wrong = [p for n, p in pics.items() if n > 1 and (p.get("other_species") is True or p.get("contradicts") is True)]
    if len(wrong) > MAX_WRONG * (count - 1):
        out.append(f"{len(wrong)} of {count - 1} pictures do not fit the words: "
                   + "; ".join(f"{p['n']}: {str(p.get('shows', ''))[:60]}" for p in wrong[:4]))
    cut = [n for n, p in pics.items() if p.get("text_cut_off") is True]
    if len(cut) > count // 2:
        out.append("the subtitles are cut off or unreadable")
    return out


def final_check(video: Path, script: dict, cues: list | None = None) -> dict:
    """{"ok": True | False | None, "problems": [...]}; None = nobody could look, which never stops the daily Short."""
    from src import match
    from src.llm import extract_json
    try:
        moments = _moments(script, cues, duration(video))
        jpg = _sheet(video, [t for t, _ in moments])
    except Exception as exc:  # noqa: BLE001
        print(f"[review] could not look at the finished Short: {str(exc)[:160]}")
        return {"ok": None, "problems": []}
    said = "\n".join(f"{i}. {text}" for i, (_, text) in enumerate(moments, 1))
    question = f"""These {len(moments)} numbered pictures come from ONE finished vertical video, in time order. Picture 1 is the very first
frame. The voice says at that moment:
{said}
The story is about: {', '.join(script.get('footage_seed') or [])[:120]}.
For every picture say only what is really visible. "contradicts" is true only when the picture shows the opposite or a
clearly wrong scene (the voice says it runs, the animal sleeps); a calm picture of the right animal is fine, and so is a
landscape for a line about a place. "other_species" is true only when you clearly see a different animal than the story's.
"text_cut_off" is true when subtitle words run off the screen (a title still sliding in does not count). Reply with JSON only:
{{"pictures": [{{"n": 1, "shows": "3-8 words", "animal_visible": true, "other_species": false, "contradicts": false, "text_cut_off": false}}]}}"""

    def ask(model, url, key):
        return _judge(extract_json(match._chat(url, key, model, question, jpg)), len(moments))
    problems = match._ask(ask, "the finished Short")
    if problems:                                             # one mistaken look must not cost a Short: it has to be seen twice
        again = match._ask(ask, "the finished Short again")
        problems = problems if again else []
    ok = None if problems is None else not problems
    print(f"[review] finished Short: {'not looked at, the free models are used up' if ok is None else 'good' if ok else '; '.join(problems)}")
    return {"ok": ok, "problems": problems or []}


# ---------------------------------------------------------------- after publishing
def _time(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def faults(videos: list[dict], now: datetime) -> dict[str, list[str]]:
    """Real problems on YouTube, by video id. Few views are no fault: that is what the numbers are for."""
    out: dict[str, list[str]] = {}
    live = [v for v in videos if v["status"].get("privacyStatus") == "public" or v["status"].get("publishAt")]
    slots: dict[str, str] = {}
    marks: dict[str, str] = {}
    for v in live:
        st, p = v["status"], []
        if st.get("uploadStatus") in ("failed", "rejected", "deleted"):
            p.append(f"YouTube {st['uploadStatus']} it ({st.get('failureReason') or st.get('rejectionReason') or 'no reason given'})")
        at = st.get("publishAt")
        if at and st.get("privacyStatus") != "public" and _time(at) < now - timedelta(hours=1):
            p.append(f"it should have gone public at {at}")
        if v["contentDetails"].get("contentRating", {}).get("ytRating") == "ytAgeRestricted":
            p.append("YouTube age-restricted it: no ads, hardly any recommendations")
        if v["contentDetails"].get("regionRestriction", {}).get("blocked"):
            p.append("it is blocked in some countries")
        if at and at in slots:
            p.append(f"goes public at the same moment as {slots[at]}")
        slots.setdefault(at or v["id"], v["id"])
        if at and v.get("script") and v["script"] in marks:
            p.append(f"is the same script as {marks[v['script']]}")
        if v.get("script"):
            marks.setdefault(v["script"], v["id"])
        if p:
            out[v["id"]] = p
    return out


def verdicts(rows: list[dict], now: datetime) -> None:
    """strong / usual / weak against our own Shorts, once enough people saw the video."""
    import statistics
    ripe = [r for r in rows if r["type"] == "short" and r["views"] >= MIN_VIEWS and "stayed" in r
            and now - _time(r["published"]) >= timedelta(days=MIN_DAYS)]
    if len(ripe) < 5:
        return
    stay = statistics.median(r["stayed"] for r in ripe) or 1
    seen = statistics.median(r.get("avg_viewed_pct", 60) for r in ripe) or 1
    for r in ripe:
        score = 0.7 * r["stayed"] / stay + 0.3 * min(1.6, r.get("avg_viewed_pct", 60) / seen)
        r["score"] = round(score, 2)
        r["verdict"] = "strong" if score >= STRONG else "weak" if score < WEAK else "usual"


def progress(yt, ya) -> dict:
    """Subscribers, watch hours outside the Shorts feed (365 days) and Shorts views (90 days): what monetization counts."""
    stats = yt.channels().list(part="statistics", mine=True).execute()["items"][0]["statistics"]
    out = {"subscribers": int(stats.get("subscriberCount", 0)), "views": int(stats.get("viewCount", 0))}
    today = date.today()

    def total(metric: str, days: int, kinds: tuple[str, ...]) -> float:
        rep = ya.reports().query(ids="channel==MINE", startDate=str(today - timedelta(days=days)), endDate=str(today),
                                 metrics=metric, dimensions="creatorContentType").execute()
        return sum(v for k, v in rep.get("rows", []) if str(k).lower() in kinds)
    out["watch_hours"] = round(total("estimatedMinutesWatched", 365, ("videoondemand", "video_on_demand", "livestream", "live_stream")) / 60, 1)
    out["shorts_views"] = int(total("engagedViews", 90, ("shorts",)))
    return out


def openings(rows: list[dict]) -> str:
    """For the script writer: what our own viewers stayed for, and what they swiped away."""
    judged = sorted((r for r in rows if r.get("verdict") and r.get("score")), key=lambda r: -r["score"])
    if len(judged) < 5:
        return ""

    def show(r: dict) -> str:
        line = f"\"{r['hook']}\"" if r.get("hook") else f"the Short titled \"{r['title']}\""     # never a title sold as a first line
        return f"{line} ({r['stayed']:.0f} of 100 stayed)"
    return ("Openings our own viewers stayed for: " + "; ".join(map(show, judged[:3]))
            + ". Openings they swiped away: " + "; ".join(map(show, judged[-3:])) + ". Learn from the difference, never copy.")


EARLY = (4, 12)                       # seconds: after the first look, before the story has them


def _at(curve: list, seconds: float, second: float) -> float:
    return min(curve, key=lambda p: abs(p[0] * seconds - second))[1]


def leaks(ya, rows: list[dict]) -> None:
    """row["left_early"]: of 100 people who still watch at second 4, how many are gone at second 12. YouTube's own retention
    curve, one Analytics request per Short (their own free limit, not the 10,000 units). "stayed" only says who did not swipe."""
    for r in rows:
        if r["type"] != "short" or r["views"] < MIN_VIEWS or r.get("seconds", 0) < EARLY[1] + 3:
            continue
        try:
            curve = ya.reports().query(ids="channel==MINE", startDate=r["published"][:10], endDate=str(date.today()), metrics="audienceWatchRatio",
                                       dimensions="elapsedVideoTimeRatio", filters=f"video=={r['id']}").execute().get("rows", [])
        except Exception as exc:  # noqa: BLE001
            print(f"[review] no retention curve tonight: {str(exc)[:160]}")
            return
        if len(curve) >= 50 and _at(curve, r["seconds"], EARLY[0]) > 0:
            r["left_early"] = round(100 * (1 - _at(curve, r["seconds"], EARLY[1]) / _at(curve, r["seconds"], EARLY[0])))


def leak(rows: list[dict]) -> dict:
    """Our newest 15 Shorts with a curve: {"usual": 48, "best": row, "worst": row}, {} without enough of them."""
    import statistics
    got = sorted((r for r in rows if "left_early" in r), key=lambda r: r["published"], reverse=True)[:15]
    if len(got) < 5:
        return {}
    got.sort(key=lambda r: r["left_early"])
    return {"usual": round(statistics.median(r["left_early"] for r in got)), "best": got[0], "worst": got[-1]}


def early_rule(rows: list[dict]) -> str:
    """For the script writer, as long as the second to fourth line lose more than a third of the viewers."""
    if not (d := leak(rows)) or d["usual"] < 33:
        return ""
    return (f"Our weakest spot, measured by YouTube: of 100 people still watching at second 4, {d['usual']} are gone by second 12 (best: only "
            f"{d['best']['left_early']} in \"{d['best']['title']}\"). So lines 2 to 4 must carry the danger or the open question on, each with something "
            "new happening. No date, place, age or background there: say those later, in a few words inside an action.")


LEAN_FROM, LEAN = 3, (0.7, 1.4)       # judged Shorts a kind needs, and how far one night may lean


def leaning(rows: list[dict]) -> dict[str, float]:
    """{kind of story: factor for its chance to be next}. Worked out new every night from all judged Shorts, so it never
    piles up; the weekly review still sets the weights themselves, and every kind keeps being tried."""
    kinds: dict[str, list[float]] = {}
    for r in rows:
        if r.get("verdict") and r.get("score") and r.get("kind"):
            kinds.setdefault(r["kind"], []).append(r["score"])
    return {k: round(min(LEAN[1], max(LEAN[0], sum(v) / len(v))), 2) for k, v in kinds.items() if len(v) >= LEAN_FROM}


def lean(weights: dict[str, float]) -> dict[str, float]:
    """The weights a picker uses, moved by last night's decision."""
    by = load_json(REVIEWS, {}).get("lean", {})
    return {k: w * by.get(k, 1.0) for k, w in weights.items()}


def run() -> int:
    from googleapiclient.discovery import build
    from src.upload import client
    from src.rivals import STUDY, _seconds, study
    from src.weekly import RETENTION, retention
    yt, now = client(), datetime.now(timezone.utc)
    up = yt.channels().list(part="contentDetails", mine=True).execute()["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
    ids = [i["contentDetails"]["videoId"] for i in
           yt.playlistItems().list(part="contentDetails", playlistId=up, maxResults=50).execute().get("items", [])]
    videos = yt.videos().list(part="snippet,status,contentDetails,statistics,localizations", id=",".join(ids)).execute().get("items", []) if ids else []
    used = {u.get("video_id"): u for u in load_json(DATA / "used_topics.json", [])}
    ya, numbers, goal, before = None, load_json(RETENTION, {}), {}, load_json(REVIEWS, {}).get("progress", {})
    try:
        ya = build("youtubeAnalytics", "v2", credentials=yt._http.credentials, cache_discovery=False)
        goal = progress(yt, ya)
        numbers.update(retention(ya))
        save_json(RETENTION, numbers)
    except Exception as exc:  # noqa: BLE001
        print(f"[review] viewer numbers unavailable, using the last known ones: {str(exc)[:200]}")
    rows = []
    for v in videos:
        u = used.get(v["id"], {})
        v["script"] = u.get("script")
        if v["status"].get("privacyStatus") != "public":
            continue
        rows.append({"id": v["id"], "title": v["snippet"]["title"], "published": v["snippet"]["publishedAt"],
                     "type": u.get("type") or "short", "kind": u.get("kind"), "hook": u.get("hook"), "check": u.get("check"),
                     "views": int(v["statistics"].get("viewCount", 0)), "likes": int(v["statistics"].get("likeCount", 0)),
                     "seconds": _seconds(v["contentDetails"].get("duration", "")), **numbers.get(v["id"], {})})
    verdicts(rows, now)
    if ya:
        leaks(ya, rows)
    bad = faults(videos, now)
    save_json(REVIEWS, {"updated": now.isoformat(), "progress": goal, "faults": bad, "lean": leaning(rows), "videos": rows})
    try:
        rivals = study(yt, sorted(rows, key=lambda r: r["published"], reverse=True), now)
    except Exception as exc:  # noqa: BLE001  (our own review is saved either way; the writers keep the last study)
        print(f"::warning::the top channels could not be studied tonight: {str(exc)[:300]}")
        rivals = load_json(STUDY, {})
    text = report(rows, bad, goal, {v["id"]: v["snippet"]["title"] for v in videos}, now, before, coming(videos, used), rivals)
    (ROOT / "reports").mkdir(exist_ok=True)
    (ROOT / "reports" / "videos.md").write_text(text, encoding="utf-8")
    print(text)
    for vid, p in bad.items():
        print(f"::error::https://youtu.be/{vid} needs a look: {'; '.join(p)}")
    return len(bad)


def coming(videos: list[dict], used: dict) -> list[str]:
    """What is waiting on YouTube for its release, soonest first, and the long video plans the PC can still make."""
    from src.night import HOME
    wait = sorted((v for v in videos if v["status"].get("publishAt") and v["status"].get("privacyStatus") != "public"),
                  key=lambda v: v["status"]["publishAt"])
    out = []
    for v in wait:
        ok = (used.get(v["id"], {}).get("check") or {}).get("ok")
        langs = len([code for code in v.get("localizations") or {} if code != "en"])
        out.append(f"- {_time(v['status']['publishAt']).astimezone(HOME):%a %d %b %H:%M} Stockholm: [{v['snippet']['title']}](https://youtu.be/{v['id']}), "
                   f"look before upload: {'good' if ok else 'not good' if ok is False else 'none'}, {langs} other languages")
    plans = sorted(p.stem.split("_", 1)[-1].replace("-", " ") for p in (DATA / "long_plans").glob("*.json"))
    return (out or ["- nothing is waiting on YouTube"]) + [f"- long videos planned for the PC: {', '.join(plans) or 'none'}"]


def report(rows: list[dict], bad: dict, goal: dict, titles: dict, now: datetime, before: dict | None = None,
           next_up: list[str] | None = None, rivals: dict | None = None) -> str:
    from src.rivals import report as top_channels
    md = [f"# Channel and videos, reviewed {now:%Y-%m-%d}", "", "## 1. The channel", ""]
    if not goal:
        md += ["- YouTube gave no channel numbers tonight", ""]
    else:
        def since(key: str) -> str:
            return f" ({goal[key] - before[key]:+,} since the last review)" if before and key in before and key in goal else ""
        if "views" in goal:
            md.append(f"- {goal['views']:,} views in all{since('views')}")
        md += [f"- {goal['subscribers']:,} subscribers{since('subscribers')}", "", "Way to monetization:", *[
            f"- {name}: {goal['subscribers']:,} of {subs:,} subscribers, and {goal['watch_hours']:,} of {hours:,} watch hours "
            f"(or {goal['shorts_views']:,} of {views:,} Shorts views in 90 days)" for name, (subs, hours, views) in GOALS.items()], ""]
    md += ["## 2. The videos", "", "Needs a look:",
           *([f"- {titles.get(i, i)} (https://youtu.be/{i}): {'; '.join(p)}" for i, p in bad.items()] or ["- nothing"]), "",
           *(["Coming up:", *next_up, ""] if next_up else []),
           "Published, newest first:", "", "| Video | Views | Stayed | Watched | New subscribers | Verdict |", "|---|---|---|---|---|---|"]
    for r in sorted(rows, key=lambda r: r["published"], reverse=True):
        stay, seen = (f"{r[k]:.0f}%" if k in r else "-" for k in ("stayed", "avg_viewed_pct"))
        title = r["title"].replace("|", "/")
        md.append(f"| [{title}](https://youtu.be/{r['id']}) | {r['views']:,} | {stay} | {seen} | {r.get('subs', '-')} | {r.get('verdict', 'too early')} |")
    from src.story import story_weights
    used = {*story_weights(), "funny"}                      # only kinds that are still made: a decision nobody follows is none
    say = {k: "more often" if f > 1.05 else "less often" if f < 0.95 else "as before" for k, f in leaning(rows).items() if k in used}
    if say.get("funny") == "less often" and leaning(rows)["funny"] < 0.9:
        say["funny"] = "one a week, until more people stay"
    if lost := leak(rows):
        md += ["", f"Where people leave: of 100 who still watch a Short at second {EARLY[0]}, {lost['usual']} are gone at second {EARLY[1]}. "
                   f"Best: {lost['best']['title']} ({lost['best']['left_early']}), worst: {lost['worst']['title']} ({lost['worst']['left_early']})."]
    md += ["", *top_channels(rivals or {}), "## 5. Decisions for the next scripts", "",
           *[f"- From the top channels, for {name}: {rule}" for k, name in (("short", "Shorts"), ("long", "long videos")) for rule in (rivals or {}).get(k, [])],
           *[f"- Stories of the kind \"{k}\": {s}" for k, s in say.items()],
           *([f"- {early_rule(rows)}"] if early_rule(rows) else []),
           f"- {openings(rows) or 'Too few videos with enough views to learn from their openings yet.'}"]
    return "\n".join(md) + "\n"
