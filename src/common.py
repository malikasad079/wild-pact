"""Shared paths, config and small helpers."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / "config" / "channel.json").read_text(encoding="utf-8"))
DATA = ROOT / "data"
OUT = ROOT / "output"
WORK = ROOT / "work"
_env = ROOT / ".env"          # PC only (gitignored): free API keys copied by scripts/pc_setup.py
if _env.exists():
    import os
    for _line in _env.read_text(encoding="utf-8").splitlines():
        _k, _, _v = _line.partition("=")
        if _k.strip() and _v.strip() and not os.getenv(_k.strip()):
            os.environ[_k.strip()] = _v.strip()
for _d in (DATA, OUT, WORK):
    _d.mkdir(parents=True, exist_ok=True)


def load_json(path: Path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save_json(path: Path, obj) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60]


def ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError as exc:
        raise RuntimeError("ffmpeg not found (install ffmpeg or imageio-ffmpeg)") from exc


def ffprobe() -> str | None:
    return shutil.which("ffprobe")


def duration(path) -> float:
    probe = ffprobe()
    if probe:
        r = subprocess.run([probe, "-v", "error", "-show_entries", "format=duration", "-of",
                            "default=nw=1:nk=1", str(path)], capture_output=True, text=True)
        try:
            return float(r.stdout.strip())
        except ValueError:
            pass
    r = subprocess.run([ffmpeg(), "-i", str(path)], capture_output=True, text=True)
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", r.stderr)
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0.0


def has_audio(path) -> bool:
    r = subprocess.run([ffmpeg(), "-i", str(path)], capture_output=True, text=True)
    return "Audio:" in r.stderr


def run(cmd: list[str]) -> None:
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"command failed: {' '.join(cmd[:6])} ...\n{r.stderr[-1500:]}")
