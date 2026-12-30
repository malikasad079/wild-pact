"""When GitHub cannot run tonight's reviews: this PC makes them, and Claude only when the PC cannot either.

GitHub counts as unable to run only when it refuses to start a run, or when a run never gets a machine (minutes used up,
billing, an outage). A run that did start and then failed is a real problem with its own mail; doing it again here
would not help. Used by scripts/run_review.py. Standard library only.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = "malikasad079/wild-pact"
WORKFLOWS = {"daily": "video_review.yml", "weekly": "weekly_review.yml"}
STEP = {"daily": "--review", "weekly": "--weekly"}
WAIT_FOR_GITHUB, LOOK_EVERY = 30 * 60, 60
CLAUDE_MINUTES = 30


def gh(*args: str) -> subprocess.CompletedProcess:
    exe = shutil.which("gh") or r"C:\Program Files\GitHub CLI\gh.exe"
    return subprocess.run([exe, *args], capture_output=True, text=True, encoding="utf-8", errors="replace")


def ran(jobs: list[dict]) -> bool | None:
    """Did GitHub give the run a machine? None = not yet known."""
    if any(j.get("steps") for j in jobs):
        return True
    return False if jobs and all(j.get("status") == "completed" for j in jobs) else None


def github_ran(workflow: str, since: str, log) -> bool:
    """Waits for the run started at `since` (UTC, ISO). False when GitHub never really ran it."""
    end = time.time() + WAIT_FOR_GITHUB
    while True:
        res = gh("api", f"repos/{REPO}/actions/workflows/{workflow}/runs?event=workflow_dispatch&created=%3E%3D{since}&per_page=1")
        try:
            runs = json.loads(res.stdout)["workflow_runs"] if res.returncode == 0 else []
            if runs:
                jobs = gh("api", f"repos/{REPO}/actions/runs/{runs[0]['id']}/jobs")
                answer = ran(json.loads(jobs.stdout)["jobs"]) if jobs.returncode == 0 else None
                if answer is None and runs[0]["status"] == "completed":
                    answer = False                                      # ended without ever having a job
                if answer is not None:
                    return answer
        except (ValueError, KeyError) as exc:
            print(f"{workflow}: unclear answer from GitHub ({exc})", file=log, flush=True)
        if time.time() >= end:
            return False
        time.sleep(LOOK_EVERY)


def due(kind: str) -> bool:
    from src.night import HOME, due as is_due, last_review
    return is_due(kind, datetime.now(HOME), last_review(kind))


def ask_claude(kind: str, log) -> None:
    exe = shutil.which("claude") or str(Path.home() / ".local" / "bin" / "claude.exe")
    if not Path(exe).exists():
        print("Claude Code is not installed on this PC", file=log, flush=True)
        return
    prompt = (f"Tonight's {kind} review of the YouTube channel Wild Pact failed on GitHub and on this PC. Read the end of "
              f"logs/review.log for the reason. Run `python -m src.pipeline {STEP[kind]}` again; if a small change in "
              "src/review.py or src/weekly.py is needed to get through, make it. If YouTube's daily limit is used up, or the "
              "sign-in is refused, stop: nothing helps tonight. Never upload, change or delete a video. Do not commit or "
              "push. End with one line that says what was wrong.")
    env = {**os.environ, "PATH": f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}"}
    allowed = "Read,Grep,Glob,Edit(/src/review.py),Edit(/src/weekly.py)," + ",".join(
        f"{tool}(python -m src.pipeline {STEP[kind]})" for tool in ("Bash", "PowerShell"))
    files = ["src/review.py", "src/weekly.py"]
    clean = subprocess.run(["git", "diff", "--quiet", "HEAD", "--", *files], cwd=ROOT).returncode == 0
    print("asking Claude", file=log, flush=True)
    try:
        subprocess.run([exe, "-p", prompt, "--model", "sonnet", "--allowedTools", allowed, "--permission-mode", "dontAsk"],
                       cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env, timeout=CLAUDE_MINUTES * 60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"Claude did not finish: {exc}", file=log, flush=True)
    if clean:       # the change helped tonight and is kept in the log; left in the folder it would block the next git pull
        subprocess.run(["git", "--no-pager", "diff", "--", *files], cwd=ROOT, stdout=log)
        subprocess.run(["git", "checkout", "-q", "--", *files], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)


def review_here(kind: str, log) -> bool:
    """The same command GitHub runs. A used-up YouTube limit is no failure: the next night makes the review."""
    env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}

    def once() -> bool:
        log.flush()
        return subprocess.run([sys.executable, "-m", "src.pipeline", STEP[kind]], cwd=ROOT, stdout=log,
                              stderr=subprocess.STDOUT, env=env).returncode == 0
    if once():
        return True
    ask_claude(kind, log)
    return not due(kind)
