"""Shared paths, config and small helpers."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Keep EVERYTHING inside the project folder (on the PC: D:\Projects\Animal Helping\wild-pact), never on C:.
# Python temp files, pip, Hugging Face / Kokoro voice models, torch and matplotlib caches all default to the
# user profile on C:, so point them here before any of those libraries is imported.
CACHE = ROOT / ".cache"
TMP = CACHE / "tmp"
TMP.mkdir(parents=True, exist_ok=True)
import os as _os
import tempfile as _tempfile
for _k, _v in {"TEMP": TMP, "TMP": TMP, "TMPDIR": TMP, "PIP_CACHE_DIR": CACHE / "pip",
               "HF_HOME": CACHE / "huggingface", "TORCH_HOME": CACHE / "torch", "XDG_CACHE_HOME": CACHE,
               "MPLCONFIGDIR": CACHE / "matplotlib", "NLTK_DATA": CACHE / "nltk"}.items():
    _os.environ[_k] = str(_v)
_tempfile.tempdir = str(TMP)
CONFIG = json.loads((ROOT / "config" / "channel.json").read_text(encoding="utf-8"))
DATA = ROOT / "data"
OUT = ROOT / "output"
WORK = ROOT / "work"
_env = ROOT / ".env"          # PC only (gitignored): free API keys copied by scripts/pc_setup.py
if _env.exists():
    import os
    for _line in _env.read_text(encoding="utf-8").splitlines():
        _k, _, _v = _line.partition("=")
        # Gemini: this project's own key counts, also when Windows holds another project's key under the same name
        if _k.strip() and _v.strip() and (_k.strip() == "GEMINI_API_KEY" or not os.getenv(_k.strip())):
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
                            "default=nw=1:nk=1", str(path)], capture_output=True, text=True, errors="replace")
        try:
            return float(r.stdout.strip())
        except ValueError:
            pass
    r = subprocess.run([ffmpeg(), "-i", str(path)], capture_output=True, text=True, errors="replace")
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", r.stderr)
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0.0


def has_audio(path) -> bool:
    r = subprocess.run([ffmpeg(), "-i", str(path)], capture_output=True, text=True, errors="replace")
    return "Audio:" in r.stderr


def run(cmd: list[str]) -> None:
    r = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    if r.returncode:
        raise RuntimeError(f"command failed: {' '.join(cmd[:6])} ...\n{r.stderr[-1500:]}")


def free_space() -> None:
    """After an upload: delete downloaded clips and temp files (clips are never reused for 60 days anyway).
    Voice models in .cache/huggingface are kept so they are not downloaded again every day."""
    for d in (WORK / "clips", TMP):
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True, exist_ok=True)
    for d in WORK.iterdir() if WORK.exists() else []:
        if d.is_dir() and d.name != "clips":
            shutil.rmtree(d, ignore_errors=True)
    for f in OUT.rglob("*"):
        if f.is_file() and f.suffix.lower() in (".mp4", ".wav", ".mp3", ".jpg", ".png"):
            f.unlink(missing_ok=True)
