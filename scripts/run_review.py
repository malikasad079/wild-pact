"""Started by Task Scheduler at 23:00 (task "WildPact Review"): tells GitHub to start tonight's reviews now.

The reviews run on GitHub, which has all the keys; that takes this PC a few seconds. Only when GitHub cannot run them
(limit used up, outage) are they made here, and Claude is asked only when that fails too (src/backup.py). Then the
daily Shorts get a try here as well, because GitHub could not make them either. Is the PC off, GitHub's own (late)
schedule does the reviews. Log: logs\\review.log
"""
from __future__ import annotations

import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(Path(__file__).resolve().parent)]
from src import backup  # noqa: E402

LOG = ROOT / "logs" / "review.log"
TRIES, WAIT = 3, 120                                     # the network may need a moment after the PC wakes up


def start(workflow: str, log) -> str | None:
    """The time (UTC) at which GitHub took the run, None when it refused."""
    for attempt in range(TRIES):
        if attempt:
            time.sleep(WAIT)
        since = f"{datetime.now(timezone.utc) - timedelta(minutes=2):%Y-%m-%dT%H:%M:%SZ}"      # clocks differ a little
        res = backup.gh("workflow", "run", workflow, "--repo", backup.REPO, "--ref", "main", "-f", "tonight=true")
        print(f"{workflow}: {'started' if res.returncode == 0 else res.stderr.strip()}", file=log, flush=True)
        if res.returncode == 0:
            return since
    return None


def without_github(kinds: list[str], log) -> int:
    """Needs the lock: a long video that is being made here uses the same folder."""
    from run_long import BOT, save_data, sh, sync_packages, take_lock
    print(f"GitHub could not run: {', '.join(kinds)}. This PC does it now.", file=log, flush=True)
    lock = take_lock(wait_hours=5)
    if not lock:
        print("a video is still being made, the next night makes the review", file=log)
        return 1
    try:
        sh(["git", *BOT, "pull", "-q", "--rebase", "--autostash"], log)
        sync_packages(log)
        ok = [backup.review_here(kind, log) for kind in kinds if backup.due(kind)]
        sh(["git", "add", "reports"], log)
        save_data(log, "review made on the PC")
    finally:
        lock.close()
    print("reviews done" if all(ok) else "a review could not be made", file=log, flush=True)
    sh([sys.executable, str(ROOT / "scripts" / "run_short.py")], log)      # stops at once when the Shorts are on YouTube
    return 0 if all(ok) else 1


def main() -> int:
    LOG.parent.mkdir(exist_ok=True)
    old = LOG.read_text(encoding="utf-8", errors="replace").splitlines()[-300:] if LOG.exists() else []
    LOG.write_text("".join(f"{line}\n" for line in old), encoding="utf-8")
    with open(LOG, "a", encoding="utf-8") as log:
        print(f"===== {datetime.now():%a %Y-%m-%d %H:%M:%S} =====", file=log)
        since = {kind: start(workflow, log) for kind, workflow in backup.WORKFLOWS.items()}
        missed = [k for k, at in since.items() if not at or not backup.github_ran(backup.WORKFLOWS[k], at, log)]
        if not missed:
            print("GitHub ran them", file=log)
            return 0
        return without_github(missed, log)


if __name__ == "__main__":
    sys.exit(main())
