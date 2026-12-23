"""Started by run_long.bat (Task Scheduler). Pull the latest code and plan, make the long video, save the data files.

The .bat only starts this file: cmd reads a .bat line by line while it runs, so a `git pull` that changed the .bat
broke the 19 Dec 2026 run half way.
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOG = ROOT / "logs" / "long.log"
LOCK = ROOT / "work" / "long.lock"
TRIES, WAIT = 3, 600
BOT = ["-c", "user.name=wild-pact-bot", "-c", "user.email=actions@users.noreply.github.com"]


def sh(cmd: list[str], log, **kw) -> int:
    log.flush()
    return subprocess.run(cmd, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, **kw).returncode


def save_data(log, what: str = "data: long video") -> None:
    sh(["git", "add", "data", "studio"], log)
    if sh(["git", "diff", "--cached", "--quiet"], log):
        sh(["git", *BOT, "commit", "-qm", f"{what} {datetime.now():%Y-%m-%d}"], log)
    for _ in range(3):                                   # the daily Short may push at the same moment
        if sh(["git", *BOT, "pull", "-q", "--rebase", "--autostash", "-X", "theirs"], log) == 0 \
                and sh(["git", "push", "-q"], log) == 0:
            return
        if any((ROOT / ".git" / d).exists() for d in ("rebase-merge", "rebase-apply")):
            sh(["git", "rebase", "--abort"], log)        # never leave the folder half way; the commit is kept
        time.sleep(20)


def sync_packages(log) -> None:
    """Install new packages into .venv when a pull changed requirements.txt."""
    venv, req = ROOT / ".venv", ROOT / "requirements.txt"
    done = venv / "requirements.done"
    if venv.exists() and (not done.exists() or done.read_text(encoding="utf-8") != req.read_text(encoding="utf-8")):
        env = {**os.environ, "PIP_CACHE_DIR": str(ROOT / ".cache" / "pip")}
        if sh([sys.executable, "-m", "pip", "install", "-q", "-r", str(req)], log, env=env) == 0:
            done.write_text(req.read_text(encoding="utf-8"), encoding="utf-8")


def wait_for_power(log, hours: float = 4) -> bool:
    """An hour of rendering empties a laptop battery: below 50 % wait until it is plugged in."""
    class Power(ctypes.Structure):
        _fields_ = [("ac", ctypes.c_byte), ("flag", ctypes.c_byte), ("percent", ctypes.c_ubyte),
                    ("saver", ctypes.c_byte), ("left", ctypes.c_ulong), ("full", ctypes.c_ulong)]
    power, told = Power(), False
    for _ in range(int(hours * 30)):
        ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(power))
        if power.ac != 0 or power.percent >= 50:              # plugged in, desktop PC (255 = no battery), or enough
            return True
        if not told:
            print(f"battery at {power.percent}%: waiting for the charger", file=log, flush=True)
            told = True
        time.sleep(120)
    print("still not plugged in, trying again at the next scheduled run", file=log, flush=True)
    return False


def take_lock(wait_hours: float = 0):
    """Held by an open file, so Windows frees it even if the PC is switched off mid-run."""
    import msvcrt
    LOCK.parent.mkdir(exist_ok=True)
    handle, end = open(LOCK, "a+"), time.time() + wait_hours * 3600
    while True:
        try:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            return handle
        except OSError:
            if time.time() >= end:
                return None
            time.sleep(60)


def main() -> int:
    LOG.parent.mkdir(exist_ok=True)
    lock = take_lock(wait_hours=1)                       # the daily Shorts may be rendering
    if LOG.exists() and lock:                            # keep the log small
        lines = LOG.read_text(encoding="utf-8", errors="replace").splitlines()[-3000:]
        LOG.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with open(LOG, "a", encoding="utf-8") as log:
        print(f"===== {datetime.now():%a %Y-%m-%d %H:%M:%S} =====", file=log)
        if not lock:
            print("a long video is already being made, nothing to do", file=log)
            return 0
        if not wait_for_power(log):
            return 1
        # keep the PC awake only while this runs; the render has low priority so the PC stays usable
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)
        env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8", "X264_PRESET": "veryfast"}
        code = 1
        for attempt in range(1, TRIES + 1):
            sh(["git", *BOT, "pull", "-q", "--rebase", "--autostash"], log)
            sync_packages(log)
            code = sh([sys.executable, "-m", "src.pipeline", "--long"], log, env=env,
                      creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS)
            save_data(log)
            if code == 0:
                break
            print(f"attempt {attempt} of {TRIES} failed", file=log, flush=True)
            if attempt < TRIES:
                time.sleep(WAIT)
        return code


if __name__ == "__main__":
    sys.exit(main())
