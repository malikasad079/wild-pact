"""Long video on the owner's PC: take a ready plan -> voice -> render -> upload -> confirm -> clean up.

Progress is kept in work/long_job.json, so a run that was cut off (PC switched off, internet down) carries on:
a finished render is uploaded without rendering again, and an upload is never repeated.

Clean-up (owner's rule: no leftovers once a video is out) runs only after YouTube reports the video as processed,
and deletes only what was made for that video: its work folder, its downloaded clips, the mp4 and the thumbnail.
Scripts, branding, settings, keys, voice models and your own Studio renders are never touched.
"""
from __future__ import annotations

import os
import shutil
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.common import CONFIG, DATA, OUT, WORK, load_json, save_json
from src.longform import plans

STATE = WORK / "long_job.json"
FAILS = WORK / "long_fails.json"
MAX_FAILS = 3
LONG_MIN_SECONDS = 181               # anything up to 3 minutes is a Short
LEAD = timedelta(minutes=40)         # YouTube needs time to process before the release


class NoPlan(RuntimeError):
    pass


def free_slot(now: datetime | None = None, taken: list[str] | None = None) -> datetime:
    """The next Sunday / Tuesday slot that has no long video yet."""
    now = now or datetime.now(timezone.utc)
    if taken is None:
        from src.upload import published_since
        taken = [v["when"] for v in published_since(24 * 15, 10 ** 6, min_seconds=LONG_MIN_SECONDS)]
    days = {datetime.fromisoformat(t.replace("Z", "+00:00")).date() for t in taken}
    h, m = map(int, CONFIG["schedule"]["longPublishUtc"].split(":"))
    for ahead in range(15):
        slot = (now + timedelta(days=ahead)).replace(hour=h, minute=m, second=0, microsecond=0)
        if slot.strftime("%A") in CONFIG["schedule"]["longDays"] and slot - now > LEAD and slot.date() not in days:
            return slot
    raise RuntimeError("no free long-video slot in the next two weeks")


def _inside(path: Path, folder: Path) -> bool:
    return folder.resolve() in path.resolve().parents


def clean_up(state: dict) -> int:
    """Delete this video's own files. Returns the bytes freed."""
    freed = 0
    for name in state.get("files", []):
        p = Path(name)
        if not p.exists() or not (_inside(p, WORK) or _inside(p, OUT)):      # never outside work\ and output\
            continue
        if p.is_dir():
            freed += sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
            shutil.rmtree(p, ignore_errors=True)
        else:
            freed += p.stat().st_size
            p.unlink(missing_ok=True)
    print(f"[long] clean-up: {freed / 1e6:.0f} MB freed")
    return freed


def confirm(video_id: str, wait_minutes: float = 40) -> bool:
    """True once YouTube has finished processing the video. Raises if YouTube refused it."""
    from src.upload import video_status
    end = time.time() + wait_minutes * 60
    while True:
        status = video_status(video_id)
        if status in ("failed", "rejected", "deleted", "missing"):
            raise RuntimeError(f"YouTube reports video {video_id} as {status}; local files kept")
        if status == "processed":
            return True
        if time.time() > end:
            return False
        time.sleep(60)


def _finish(state: dict) -> bool:
    if not confirm(state["video_id"]):
        print(f"[long] {state['video_id']} is still processing on YouTube; files kept, the next run cleans them up")
        return False
    clean_up(state)
    STATE.unlink(missing_ok=True)
    return True


def _files(script: dict, res: dict) -> list[str]:
    from src.footage import CLIPS
    clips = [CLIPS / f"{c['id']}{ext}" for c in res["credits"] for ext in (".mp4", ".webm")]
    # clips that were downloaded for this video but not shown
    offered = [c for x in [x for ch in script["chapters"] for x in ch["lines"]] for c in x.get("clips") or []]
    offered += (script.get("intro_clips") or []) + (script.get("outro_clips") or [])
    clips += [CLIPS / f"{c['id']}{ext}" for c in offered for ext in (".mp4", ".webm")]
    video = Path(res["video"])
    return list(dict.fromkeys(str(p) for p in [WORK / script["slug"], video, video.with_suffix(".jpg"),
                                               video.with_suffix(".json"), *clips]))


def _count_failure(plan: Path, script: dict) -> None:
    """A plan that cannot be rendered three times in a row is set aside, so it never blocks the next video."""
    fails = load_json(FAILS, {})
    fails[plan.name] = fails.get(plan.name, 0) + 1
    if fails[plan.name] >= MAX_FAILS:
        del fails[plan.name]
        print(f"[long] {plan.name} failed {MAX_FAILS} times, set aside")
        aside = DATA / "long_plans_failed"
        aside.mkdir(parents=True, exist_ok=True)
        plan.replace(aside / plan.name)
        shutil.rmtree(WORK / script["slug"], ignore_errors=True)
    save_json(FAILS, fails)


def _plan(keep_going: bool = True) -> Path:
    ready = plans()
    if ready:
        return ready[0]
    if keep_going and (os.getenv("GROQ_API_KEY") or os.getenv("OPENROUTER_API_KEY") or os.getenv("GEMINI_API_KEY")):
        from src.longform import make_plan
        return make_plan()
    raise NoPlan("no long video is planned yet: run the 'Wild Pact long video plan' workflow on GitHub")


def run(dry: bool = False) -> int:
    from src.render import render_long
    from src.script import remember
    from src.upload import description, upload
    state = load_json(STATE, {})
    if state.get("video_id") and not _finish(state):       # an earlier video is out but was not cleaned up yet
        return 0
    state = load_json(STATE, {})
    finished = bool(state.get("video")) and Path(state["video"]).exists()
    if not dry and not finished:                            # a finished render never waits: it is only scheduled
        slot = free_slot()
        if slot - datetime.now(timezone.utc) > timedelta(days=4):
            print(f"[long] the coming slots already have videos (next free: {slot:%a %d %b %H:%M} UTC)")
            return 0
    if finished:
        print(f"[long] carrying on with the finished render {state['video']}")
        script = state["script"]
    else:
        plan = _plan()
        script = load_json(plan, {})["script"]
        print(f"[long] {script['title']} (plan {plan.name})")
        try:
            res = render_long(script)
        except Exception:
            _count_failure(plan, script)
            raise
        print(f"[long] rendered {res['video']} ({res['duration'] / 60:.1f} min)")
        state = {"plan": str(plan), "video": str(res["video"]), "thumbnail": str(res.get("thumbnail") or ""),
                 "credits": res["credits"], "chapters": res["chapters"], "captions": res["captions"],
                 "files": _files(script, res), "script": script}
        save_json(STATE, state)
    if dry:
        print("[long] dry run: nothing uploaded, files kept")
        return 0
    slot = free_slot()                                      # again: rendering may have run past the first one
    thumb = Path(state["thumbnail"]) if state.get("thumbnail") else None

    def uploaded(vid: str) -> None:                         # saved at once, so a crash never uploads it twice
        state["video_id"] = vid
        save_json(STATE, state)
        remember(script, vid)
        Path(state["plan"]).unlink(missing_ok=True)
    vid = upload(Path(state["video"]), script, description(script, state["credits"], state["chapters"]),
                 slot.strftime("%Y-%m-%dT%H:%M:%SZ"), thumb=thumb, captions=state["captions"], on_uploaded=uploaded)
    print(f"[long] https://youtu.be/{vid} goes public {slot:%a %d %b %H:%M} UTC")
    _finish(state)
    return 0
