"""The daily Shorts on the owner's PC (scripts/run_short.py), in place of GitHub's daily_short.yml.

  python -m src.pc_short story | funny          # make and schedule the next missing one; exits at once if none is
  python -m src.pc_short story --check          # only say what it would do

YouTube is asked first which release times already have a Short, and again right before the upload. Without a clear
answer nothing is made: a day without a Short is better than the same slot twice.
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src import pipeline
from src.common import CONFIG, OUT, TMP, WORK

NEEDED = ("GROQ_API_KEY", "PIXABAY_API_KEY")             # the script writer and the clip library
WINDOW = timedelta(hours=28, minutes=45)                 # from 18:30 local this reaches tomorrow's slot, not further
LEAD = {"story": timedelta(minutes=45), "funny": timedelta(minutes=60)}      # render, upload and YouTube's processing
NO_KEYS = 2


def missing_keys() -> list[str]:
    return [k for k in NEEDED if not os.getenv(k, "").strip()]


def slots(kind: str, now: datetime) -> list[datetime]:
    """This kind's release times that can still be made now, soonest first."""
    sch, out = CONFIG["schedule"], []
    for ahead in range(3):
        day = now + timedelta(days=ahead)
        if kind == "funny":
            hhmm = sch.get("funnyPublishUtc", "16:00")
        else:
            hhmm = sch["fridayShortPublishUtc"] if day.strftime("%A") == "Friday" else sch["shortPublishUtc"]
        h, m = map(int, hhmm.split(":"))
        slot = day.replace(hour=h, minute=m, second=0, microsecond=0)
        if LEAD[kind] < slot - now <= WINDOW and (kind == "story" or pipeline.funny_day(slot)):
            out.append(slot)
    return out


def free_slot(kind: str, now: datetime | None = None) -> datetime | None:
    """The first slot without a Short. Raises when YouTube cannot be asked."""
    from src.upload import published_since
    todo = slots(kind, now or datetime.now(timezone.utc))
    if not todo:
        return None
    have = [datetime.fromisoformat(v["when"].replace("Z", "+00:00")) for v in published_since(48, 180)]
    return next((s for s in todo if not any(abs(w - s) <= timedelta(hours=3) for w in have)), None)


def _files() -> set[Path]:
    return {p for d in (WORK, WORK / "clips", OUT, OUT / "shorts", TMP) if d.exists() for p in d.iterdir()}


def clean_up(before: set[Path]) -> None:
    """Delete only what this run made: a long video waiting in work\\ or output\\ is never touched."""
    keep = {WORK / "clips", OUT / "shorts", WORK / "long.lock"}
    for p in _files() - before - keep:
        shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("kind", choices=["story", "funny"])
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    slot = free_slot(a.kind)
    if not slot:
        print(f"[pc] {a.kind}: nothing to make now")
        return 0
    print(f"[pc] {a.kind}: {slot:%a %d %b %H:%M} UTC has no Short yet")
    if missing_keys():
        print(f"[pc] cannot make it, missing in .env: {', '.join(missing_keys())}")
        return NO_KEYS
    if not (os.getenv("CF_ACCOUNT_ID") and os.getenv("CF_API_TOKEN")):
        print("[pc] no Cloudflare keys: the check that a clip shows the right animal is off")
    if a.check:
        return 0
    before = _files()
    try:
        return pipeline.do_short(False, slot=slot) if a.kind == "story" else pipeline.do_funny(False, slot=slot)
    finally:
        clean_up(before)


if __name__ == "__main__":
    sys.exit(main())
