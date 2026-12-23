"""No breaks in the picture: where a stock clip freezes, goes black or jumps to another scene.

Stock clips sometimes hold a hidden cut, a still second or a fade to black. A shot that starts just before one looks
like a glitch, so every clip is scanned once and shots are placed between its breaks (framing.plan).
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from src.common import ffmpeg

FPS = 30
SLOWEST = 1.7                   # a clip a little too short is slowed down this much at most, instead of starting again
_seen: dict[str, list[tuple[float, float]]] = {}


def breaks(path: Path) -> list[tuple[float, float]]:
    """[(from, to)] in seconds; a hidden cut is a point. Empty when the clip is clean or cannot be scanned."""
    key = str(path)
    if key not in _seen:
        r = subprocess.run([ffmpeg(), "-hide_banner", "-i", key, "-an", "-vf",
                            "scale=240:-2,freezedetect=n=0.0003:d=0.6,blackdetect=d=0.1:pix_th=0.06,scdet=t=14",
                            "-f", "null", "-"], capture_output=True, text=True, errors="replace")
        log = r.stderr
        out = [(float(a), float(b)) for a, b in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", log)]
        ends = [float(x) for x in re.findall(r"freeze_end: ([\d.]+)", log)] + [9e9]
        out += list(zip([float(x) for x in re.findall(r"freeze_start: ([\d.]+)", log)], ends))
        out += [(float(t), float(t)) for t in re.findall(r"lavfi\.scd\.time: ?([\d.]+)", log)]
        _seen[key] = sorted(out)
    return _seen[key]


def clean(start: float, dur: float, found: list[tuple[float, float]]) -> bool:
    return not any(a < start + dur - 0.02 and b > start + 0.02 for a, b in found)


def clean_starts(total: float, dur: float, found: list[tuple[float, float]]) -> list[float]:
    """Starts just after each break that leave room for the whole shot."""
    return [round(b + 0.05, 2) for _, b in found if b + 0.05 + dur <= total and clean(b + 0.05, dur, found)]
