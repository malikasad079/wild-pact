"""Wild Pact end-to-end runner.

  python -m src.pipeline --short            # GitHub Actions, daily: story script -> voice -> real footage -> upload
  python -m src.pipeline --short --story hachiko   # a chosen story from content/stories.json
  python -m src.pipeline --short --classic  # the old fact-style Short instead of a story
  python -m src.pipeline --funny            # GitHub Actions, daily: funny animal Short (2nd slot, see config)
  python -m src.pipeline --long             # owner's PC (Task Scheduler), Sat + Mon evening
  python -m src.pipeline --short --dry-run  # render only, no upload, keeps the mp4 in output/
  python -m src.pipeline --banner           # one-time: upload branding/banner_2560x1440.png
  python -m src.pipeline --weekly           # competitor comparison + self-tuning

Videos are uploaded as private with publishAt = the peak slot (config/channel.json -> schedule), so YouTube
releases them at the right minute. After a successful upload the local mp4 and all work files are deleted
(owner's rule: no copies kept on GitHub or the PC).
"""
from __future__ import annotations

import argparse
import shutil
import sys
from datetime import date, datetime, timedelta, timezone

from src.common import CONFIG, DATA, OUT, WORK, load_json, save_json
from src.script import remember, write_long, write_short


def _slot(days_ahead: int, hhmm: str) -> datetime:
    h, m = map(int, hhmm.split(":"))
    d = datetime.now(timezone.utc) + timedelta(days=days_ahead)
    return d.replace(hour=h, minute=m, second=0, microsecond=0)


def next_short_slot() -> datetime:
    sch = CONFIG["schedule"]
    for ahead in (0, 1):
        day = datetime.now(timezone.utc) + timedelta(days=ahead)
        hhmm = sch["fridayShortPublishUtc"] if day.strftime("%A") == "Friday" else sch["shortPublishUtc"]
        slot = _slot(ahead, hhmm)
        if slot - datetime.now(timezone.utc) > timedelta(minutes=25):   # YouTube needs a little lead time
            return slot
    return _slot(1, sch["shortPublishUtc"])


def free_short_slot() -> datetime:
    """The first story slot without a Short, for the new version of a public video. That day's own run then finds the
    slot taken and makes nothing, so a remake costs no extra video."""
    from src.upload import published_since
    taken = [datetime.fromisoformat(v["when"].replace("Z", "+00:00")) for v in published_since(24 * 8, 180)]
    sch, now = CONFIG["schedule"], datetime.now(timezone.utc)
    for ahead in range(7):
        friday = (now + timedelta(days=ahead)).strftime("%A") == "Friday"
        slot = _slot(ahead, sch["fridayShortPublishUtc" if friday else "shortPublishUtc"])
        if slot - now > timedelta(minutes=45) and all(abs(t - slot) > timedelta(hours=3) for t in taken):
            return slot
    raise RuntimeError("every story slot of the next week is taken")


def next_long_slot() -> datetime:
    sch = CONFIG["schedule"]
    for ahead in range(0, 8):
        day = datetime.now(timezone.utc) + timedelta(days=ahead)
        if day.strftime("%A") in sch["longDays"]:
            slot = _slot(ahead, sch["longPublishUtc"])
            if slot - datetime.now(timezone.utc) > timedelta(hours=1):
                return slot
    return _slot(2, sch["longPublishUtc"])


def next_funny_slot() -> datetime:
    """Tomorrow's (or the next) funny slot at least 6 h away, so a late GitHub run never misses it."""
    hhmm = CONFIG["schedule"].get("funnyPublishUtc", "16:00")
    for ahead in (0, 1, 2):
        slot = _slot(ahead, hhmm)
        if slot - datetime.now(timezone.utc) > timedelta(hours=6):
            return slot
    return _slot(2, hhmm)


def funny_day(slot: datetime) -> bool:
    """Funny Shorts go out on schedule.funnyDays only (no list = every day); funnyDaysFrom = {date: the days from then on}."""
    days = CONFIG["schedule"].get("funnyDays")
    for start, later in sorted(CONFIG["schedule"].get("funnyDaysFrom", {}).items()):
        if f"{slot:%Y-%m-%d}" >= start:
            days = later
    if days and len(days) > 1 and load_json(DATA / "reviews.json", {}).get("lean", {}).get("funny", 1) < 0.9:
        days = days[-1:]                             # people swipe them away: one a week until the numbers get better
    return not days or slot.strftime("%A") in days


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def cleanup(*paths) -> None:
    for p in paths:
        if p:
            shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)


def already_scheduled(slot: datetime, max_seconds: int, window_hours: float | None = None, again: bool = True) -> bool:
    """A video already set for this slot? With window_hours, only one published within that many hours of the slot
    counts (the story Short and the funny Short share a day, at different times)."""
    from src import upload
    from src.upload import published_since
    if again:      # asked once more right before the upload: the PC and GitHub must never both fill a slot
        upload.taken = lambda: already_scheduled(slot, max_seconds, window_hours, again=False)
    try:
        for v in published_since(36, max_seconds):
            when = datetime.fromisoformat(v["when"].replace("Z", "+00:00"))
            near = abs((when - slot).total_seconds()) <= window_hours * 3600 if window_hours else True
            if when.date() == slot.date() and near:
                print(f"Already have one for {slot.date()}: {v['title']}")
                return True
    except Exception as exc:  # noqa: BLE001  (never block on the guard)
        if again and "quota" in str(exc).lower():      # nothing can be uploaded either: keep the free AI for a run that can
            print("::warning::YouTube's free daily limit is used up; the next run fills this slot")
            return True
        print(f"guard skipped: {exc}")
    return False


def _has_footage(story: dict, need: int = 6) -> bool:
    """Stock libraries barely film some animals (salmon, godwits): pick stories we can actually show."""
    from src.footage import find_clips
    seen: set[str] = set()
    for q in story["footage"][:2]:
        seen |= {c["id"] for c in find_clips(q, True, need=need, exclude=seen)}
    print(f"[short] footage check '{story['id']}': {len(seen)} usable clips")
    return len(seen) >= need


def _story_script(story_id: str | None, clips: bool = True) -> dict:
    from src.common import CONFIG as C
    from src.llm import LLMError
    from src.story import pick_story, write_story_short
    from src.seen import pick_animal
    pick = pick_story
    if clips and C.get("storySource") == "clips" and (not story_id or pick_animal(story_id)):
        def pick(story_id=None):         # the famous stories wait: a plain story about an animal our clips do show
            return pick_animal(story_id)
    story = pick(story_id=story_id)
    if not story_id and C.get("storyVisual") == "footage":
        for _ in range(3):
            if _has_footage(story):
                break
            story = pick()
    from src.match import guide
    from src.seen import own_story
    if story["kind"] == "seen" and (ours := own_story(story)):
        return ours
    try:
        return write_story_short(story, extra=guide(story["footage"]) if C.get("storyVisual") == "footage" else "")
    except LLMError as exc:          # a risky or unwritable story: try a different one before giving up
        print(f"[short] story '{story['id']}' rejected ({exc}); trying another")
        return write_story_short(pick())


replacing: str | None = None             # the faulty scheduled Short this run makes again (--replace)


def do_short(dry: bool, topic: str | None = None, force: bool = False, story: str | None = None,
             classic: bool = False, slot: datetime | None = None) -> int:
    from src.llm import LLMError
    from src.render import NoFootage, render_short
    slot = slot or next_short_slot()
    if not dry and not force and already_scheduled(slot, 180, window_hours=3):
        return 0
    if replacing and not story and not topic:        # the same script again: allowed only because its video has a problem
        from src.script import USED, load_json
        from src.studio import script_of
        if old := script_of(replacing):
            return _finish_short(old[0], slot, dry, render_short, old[1])
        story = next((u.get("topic") for u in load_json(USED, []) if u.get("video_id") == replacing
                      and u.get("kind") != "seen"), None)      # its own story had a problem with these clips: another animal
    if not topic and not classic and CONFIG.get("shortMode", "story") == "story":
        from src.studio import next_queued
        waiting: set[str] = set()
        for _ in range(0 if story else 4):           # hand-written scripts in studio/queue/ go first
            queued = next_queued(funny=False, skip=waiting)
            if not queued:
                break
            try:
                return _finish_short(queued[0], slot, dry, render_short, queued[1])
            except NoFootage as exc:                 # stays in the queue; today gets the next one
                print(f"[short] {queued[1].name}: {exc}; telling another story today")
                waiting.add(queued[1].name)
        from src.story import from_clips
        if CONFIG.get("storySource") == "clips" and not story and not replacing and not from_clips():
            for _ in range(2):                       # a true story of the bank, if our clips can carry it
                try:
                    return _finish_short(_story_script(None, clips=False), slot, dry, render_short)
                except (NoFootage, LLMError) as exc:
                    print(f"[short] {str(exc)[:200]}; trying another story")
        if CONFIG.get("storySource") == "clips":
            from src.seen import pick_animal, write_seen_short
            script = write_seen_short(story) if not story or pick_animal(story) else None
            if script:
                try:
                    return _finish_short(script, slot, dry, render_short)
                except NoFootage as exc:
                    print(f"[short] {exc}; telling another story today")
        for attempt in range(3):
            try:
                return _finish_short(_story_script(story if not attempt else None), slot, dry, render_short,
                                     strict=attempt < 2)
            except NoFootage as exc:
                print(f"[short] {exc}; trying another story")
                if attempt == 2:
                    raise
    chosen, extra = None, ""
    if topic:   # "kind|topic|footage1,footage2,footage3[|format]" from a manual run
        parts = topic.split("|")
        chosen = {"kind": parts[0], "topic": parts[1], "footage": parts[2].split(",")}
        extra = ("This is a flagship video: the hook must stop the scroll in the first second with a shocking true "
                 "number or contrast, every line must escalate, and the last line must make people replay it.")
    script = write_short(chosen, parts[3] if topic and len(parts) > 3 else None, extra)
    return _finish_short(script, slot, dry, render_short)


def _come_back(script: dict, queue_file) -> None:
    """Reasons to return: a numbered series, and the real next story teased on screen and in the description."""
    from src.common import DATA, load_json
    from src.studio import teaser_after
    series = next((s for s in (("pet", "trained"), ("pact",)) if script.get("kind") in s), None)
    if series:
        done = [u for u in load_json(DATA / "used_topics.json", []) if u.get("kind") in series]
        script["episode"] = len(done) + 1
    if script.get("kind") != "funny":
        script["next_up"] = teaser_after(queue_file)


def _finish_short(script: dict, slot: datetime, dry: bool, render_short, queue_file=None, strict: bool = True) -> int:
    from src.match import align
    from src.render import NoFootage
    from src.script import made_before
    _come_back(script, queue_file)
    if not dry and (old := made_before(script, replacing)):
        raise NoFootage(f"this script is already a video ({old}), one script is one video")      # callers take another one
    if not dry and not replacing and (why := held_back(script)):
        raise NoFootage(f"held back earlier: {why}")            # the same clips would only be rendered and refused again
    from src.real import fetch
    from src.scenes import fill
    fetch(script)                       # the real animal itself, where a free photograph of it exists
    fill(script)                        # then a few scenes of our own, for moments no clip can show
    align(script, strict)               # funny scripts are already written from their shots; stories are matched here
    print(f"[short] {script['title']}  ({script['kind']}/{script['format']}, {script['voice']}) -> {slot}")
    print("[short] script:\n  " + "\n  ".join(f"[{x.get('beat', '-')}] {x['text']}  ({x['footage']})"
                                             for x in script["lines"]))
    res = render_short(script)
    print(f"[short] rendered {res['video']} ({res['duration']:.1f}s)")
    if dry:
        _seo_preview(script, res)
        save_json(res["video"].with_suffix(".json"), script)
        return 0
    _look_once_more(script, res)
    from src.upload import description, upload
    script["clips"] = [c["id"] for c in res["credits"]]
    vid = upload(res["video"], script, description(script, res["credits"]), _iso(slot), thumb=res.get("thumbnail"),
                 captions=res.get("captions"))
    remember(script, vid)
    if queue_file:
        from src.studio import mark_done
        mark_done(queue_file)
    cleanup(res["video"], res.get("thumbnail"), WORK / script["slug"])
    return 0


HELD = DATA / "held_back.json"
HELD_DAYS = 14                       # after that there may be other clips
_held_back: list[str] = []           # a run holds back one Short at most: a daily video matters more than a doubtful picture


def held_back(script: dict) -> str | None:
    """Why this script's finished Short was refused in the last two weeks."""
    from src.script import fingerprint
    old = load_json(HELD, {}).get(fingerprint(script))
    return old["why"] if old and date.today() - date.fromisoformat(old["day"]) < timedelta(days=HELD_DAYS) else None


def _look_once_more(script: dict, res: dict) -> None:
    """The finished Short is looked at before the upload, because a public video can never be swapped."""
    from src.render import NoFootage
    from src.review import final_check
    script["check"] = final_check(res["video"], script, res.get("captions"))
    if script["check"]["ok"] is False and not _held_back:
        from src.script import fingerprint
        why = "; ".join(script["check"]["problems"])
        _held_back.append(script["title"])
        save_json(HELD, load_json(HELD, {}) | {fingerprint(script): {"day": str(date.today()), "title": script["title"], "why": why}})
        cleanup(res["video"], res.get("thumbnail"), WORK / script["slug"])
        raise NoFootage(f"the finished Short is not good enough: {why}")


def _seo_preview(script: dict, res: dict) -> None:
    """Dry runs show the title, description and tags without the free AI's part (its title, translations): a test must
    not use up the requests the real videos need."""
    from src import seo
    from src.upload import description, tags_for, title_for
    seo.prepare(script, ai=False)
    desc = description(script, res["credits"], res.get("chapters"))
    script["seo_preview"] = {"title": title_for(script), "description": desc, "tags": tags_for(script)}
    print(f"[seo] title: {script['seo_preview']['title']}\n[seo] tags: {', '.join(script['seo_preview']['tags'])}"
          f"\n[seo] description:\n{desc}")


def do_funny(dry: bool, force: bool = False, seed: str | None = None, slot: datetime | None = None) -> int:
    from src.funny import pet_question, pet_question_day, write_funny_short
    from src.render import render_short
    slot = slot or next_funny_slot()
    if not dry and not force and not seed and not funny_day(slot):
        print(f"[short] no funny Short planned for {slot:%A}")
        return 0
    if not dry and not force and already_scheduled(slot, 180, window_hours=3):
        return 0
    from src.studio import next_queued
    from src.render import NoFootage
    for attempt in range(3):
        queued = None if seed or attempt else next_queued(funny=True)
        script = queued[0] if queued else write_funny_short(seed if not attempt else None)
        if pet_question_day(slot):          # Mon / Wed / Fri: ask viewers about their own pets
            script["pet_question"] = pet_question(slot)
            script["question"] = script["pet_question"]
        try:
            return _finish_short(script, slot, dry, render_short, queued[1] if queued else None)
        except NoFootage as exc:            # not enough clips of this animal: another animal, not a wrong picture
            print(f"[short] {exc}; trying another animal")
            if attempt == 2:
                raise
    return 1


def do_long(dry: bool, theme: str | None) -> int:
    if not theme:                       # normal run: a plan made on GitHub (src/longform.py), rendered here
        from src.long_job import run
        return run(dry)
    from src.render import render_long
    slot = next_long_slot()
    script = write_long(theme)
    print(f"[long] {script['title']} -> {slot}")
    res = render_long(script)
    print(f"[long] rendered {res['video']} ({res['duration'] / 60:.1f} min)")
    if dry:
        _seo_preview(script, res)
        save_json(res["video"].with_suffix(".json"), script)
        return 0
    from src.upload import description, upload
    vid = upload(res["video"], script, description(script, res["credits"], res["chapters"]), _iso(slot),
                 thumb=res.get("thumbnail"), captions=res.get("captions"))
    remember(script, vid)
    cleanup(res["video"], res.get("thumbnail"), WORK / script["slug"])
    return 0


def _review_unless_limit(run) -> int:
    """At 23:00 YouTube's daily limit may be used up (it renews at 09:00 Stockholm time). Then nothing is saved and the
    next night makes the review; that is no failure to mail the owner about."""
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        if "quota" not in str(exc).lower():
            raise
        print("::warning::YouTube's daily limit is used up, the review is made the next night")
    return 0


def do_banner() -> int:
    from googleapiclient.http import MediaFileUpload
    from src.common import ROOT
    from src.upload import client
    yt = client()
    url = yt.channelBanners().insert(media_body=MediaFileUpload(str(ROOT / "branding" / "banner_2560x1440.png"))
                                     ).execute()["url"]
    ch = yt.channels().list(part="brandingSettings", mine=True).execute()["items"][0]
    bs = ch["brandingSettings"]
    bs.setdefault("image", {})["bannerExternalUrl"] = url
    bs.setdefault("channel", {})["unsubscribedTrailer"] = bs["channel"].get("unsubscribedTrailer", "")
    yt.channels().update(part="brandingSettings", body={"id": ch["id"], "brandingSettings": bs}).execute()
    print("banner set")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--short", action="store_true")
    ap.add_argument("--long", action="store_true")
    ap.add_argument("--funny", action="store_true", help="funny animal Short for the second daily slot")
    ap.add_argument("--seed", help="seed id from content/funny.json for --funny")
    ap.add_argument("--weekly", action="store_true")
    ap.add_argument("--review", action="store_true", help="review every published video by its numbers (no AI)")
    ap.add_argument("--banner", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--theme")
    ap.add_argument("--topic", help="kind|topic|footage,words[|format] for a hand-picked Short")
    ap.add_argument("--force", action="store_true", help="skip the once-a-day guard")
    ap.add_argument("--story", help="story id from content/stories.json")
    ap.add_argument("--replace", help="id of a scheduled or public Short with a problem: upload a new one, then make the old one private")
    ap.add_argument("--hold", help="id of a scheduled video that must not go public (it stays private); makes nothing")
    ap.add_argument("--classic", action="store_true", help="old fact-style Short instead of a story")
    a = ap.parse_args()
    if a.hold:
        from src.upload import hold_back
        hold_back(a.hold)
        return 0
    if a.short or a.long or a.funny:
        from src.common import free_space
        try:
            if a.funny:
                return do_funny(a.dry_run, a.force, a.seed)
            if a.short and a.replace:
                from src.upload import hold_back, scheduled_for
                global replacing
                replacing = a.replace
                from src import footage                     # its good clips may be shown again: the faulty video goes private
                footage.again_for = {c for u in load_json(DATA / "used_topics.json", []) if u.get("video_id") == replacing
                                     for c in u.get("clips") or []}
                if a.dry_run:                               # a look at the new version first: nothing on the channel changes
                    return do_short(True, a.topic, True, a.story, a.classic)
                at = scheduled_for(a.replace)
                done = do_short(False, a.topic, True, a.story, a.classic, slot=at or free_short_slot())
                try:
                    hold_back(a.replace, public_too=at is None)            # only after the new one is safely uploaded
                except Exception as exc:  # noqa: BLE001  (the new one is up: its story must still be saved as used)
                    print(f"::error::the old Short is still public or scheduled as well: {str(exc)[:200]}")
                return done
            return do_short(a.dry_run, a.topic, a.force, a.story, a.classic) if a.short else do_long(a.dry_run, a.theme)
        finally:
            if not a.dry_run and not a.long:   # long videos clean up themselves, only after YouTube confirms
                # uploaded (or failed): leave no clips, renders or temp files behind
                free_space()
    if a.review:
        from src.review import run
        return _review_unless_limit(run)
    if a.weekly:
        from src.weekly import run
        return _review_unless_limit(run)
    if a.banner:
        return do_banner()
    ap.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
