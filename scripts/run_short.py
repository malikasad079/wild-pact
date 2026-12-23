"""Started by run_short.bat (Task Scheduler): the daily Shorts on this PC. Log: logs\\short.log

Runs several times a day; when the Shorts are already on YouTube it only looks and stops. It shares the long video's
lock, so the two never render at the same time.
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_long import BOT, ROOT, save_data, sh, sync_packages, take_lock, wait_for_power  # noqa: E402

LOG = ROOT / "logs" / "short.log"


def main() -> int:
    LOG.parent.mkdir(exist_ok=True)
    lock = take_lock(wait_hours=5)                       # a long video may be rendering
    if lock and LOG.exists():                            # keep the log small
        lines = LOG.read_text(encoding="utf-8", errors="replace").splitlines()[-3000:]
        LOG.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with open(LOG, "a", encoding="utf-8") as log:
        print(f"===== {datetime.now():%a %Y-%m-%d %H:%M:%S} =====", file=log)
        if not lock:
            print("another video is still being made, trying again at the next run", file=log)
            return 0
        if not wait_for_power(log, hours=1):
            return 1
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)      # stay awake while this runs
        env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8", "X264_PRESET": "veryfast"}
        sh(["git", *BOT, "pull", "-q", "--rebase", "--autostash"], log)
        sync_packages(log)
        worst = 0
        for kind in ("story", "funny"):
            for attempt in (1, 2):
                code = sh([sys.executable, "-m", "src.pc_short", kind], log, env=env,
                          creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS)
                save_data(log, f"data: {kind} short")    # at once, so the next one never repeats a story
                if code in (0, 2) or attempt == 2:       # 2: keys missing, trying again does not help
                    break
                time.sleep(120)
            worst = max(worst, code)
        return worst


if __name__ == "__main__":
    sys.exit(main())
