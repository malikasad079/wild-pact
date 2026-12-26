"""Started by Task Scheduler at 23:00 (task "WildPact Review"): tells GitHub to start tonight's reviews now.

The reviews themselves run on GitHub, which has all the keys, so this takes a few seconds and never gets in the way of
a video that is being rendered here. Is the PC off, GitHub's own (late) schedule does them. Log: logs\\review.log
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOG = ROOT / "logs" / "review.log"
REPO = "malikasad079/wild-pact"
TRIES, WAIT = 6, 300                                     # the network may need a moment after the PC wakes up


def start(workflow: str, log) -> bool:
    gh = shutil.which("gh") or r"C:\Program Files\GitHub CLI\gh.exe"
    for attempt in range(TRIES):
        if attempt:
            time.sleep(WAIT)
        res = subprocess.run([gh, "workflow", "run", workflow, "--repo", REPO, "--ref", "main", "-f", "tonight=true"],
                             capture_output=True, text=True)
        print(f"{workflow}: {'started' if res.returncode == 0 else res.stderr.strip()}", file=log, flush=True)
        if res.returncode == 0:
            return True
    return False


def main() -> int:
    LOG.parent.mkdir(exist_ok=True)
    old = LOG.read_text(encoding="utf-8", errors="replace").splitlines()[-300:] if LOG.exists() else []
    LOG.write_text("".join(f"{line}\n" for line in old), encoding="utf-8")
    with open(LOG, "a", encoding="utf-8") as log:
        print(f"===== {datetime.now():%a %Y-%m-%d %H:%M:%S} =====", file=log)
        return 0 if all([start(w, log) for w in ("video_review.yml", "weekly_review.yml")]) else 1


if __name__ == "__main__":
    sys.exit(main())
