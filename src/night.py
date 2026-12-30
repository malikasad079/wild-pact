"""Are tonight's reviews still to do? The owner wants every channel and video review at night, from 11 PM.

  python src/night.py daily | weekly       # prints due=true or due=false (for $GITHUB_OUTPUT)
  python src/night.py plan                 # due=true when the PC's next long video has no plan yet

The owner's PC starts the reviews at 23:00 sharp (scripts/run_review.py). GitHub's own schedule is the backup for a PC
that is off; it often starts hours late, so whichever comes second finds the review done and stops. A review that a
night could not make (PC off, YouTube's daily limit used up) is made the next night, never during the day.
Standard library only: this runs before anything is installed.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

HOME = ZoneInfo("Europe/Stockholm")
START, END = time(23, 0), time(9, 0)
WEEKLY_DAY = 6                                           # Sunday night, so the report is there on Monday morning
DATA = Path(__file__).resolve().parents[1] / "data"
FILES = {"daily": "reviews.json", "weekly": "learned.json"}       # both carry the time of their last review


def due(kind: str, now: datetime, last: datetime | None) -> bool:
    now = now.astimezone(HOME)
    if END <= now.time() < START:
        return False
    first = now.date() if now.time() >= START else now.date() - timedelta(days=1)      # the evening this night began
    if kind == "weekly":
        first -= timedelta(days=(first.weekday() - WEEKLY_DAY) % 7)
    return last is None or last < datetime.combine(first, START, HOME)


def last_review(kind: str) -> datetime | None:
    try:
        return datetime.fromisoformat(json.loads((DATA / FILES[kind]).read_text(encoding="utf-8"))["updated"])
    except (OSError, ValueError, KeyError):
        return None


PLAN_NIGHTS = (4, 6)                                     # Friday and Sunday: the PC renders the evening after


def plan_missing(now: datetime, plans: int) -> bool:
    """long_plan.yml writes the plans on these two days, but its run can fail or start very late."""
    now = now.astimezone(HOME)
    evening = now.date() if now.time() >= START else now.date() - timedelta(days=1)
    return not END <= now.time() < START and evening.weekday() in PLAN_NIGHTS and plans == 0


if __name__ == "__main__":
    what, clock = sys.argv[1], datetime.now(HOME)
    yes = plan_missing(clock, len(list((DATA / "long_plans").glob("*.json")))) if what == "plan" else due(what, clock, last_review(what))
    print(f"due={str(yes).lower()}")
