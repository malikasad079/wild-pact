"""FFmpeg renderer: real clips cut to the narration, word-by-word captions, natural sound bed.

Short: 1080x1920, a new shot every ~2.5 s, ends cleanly on the last word so the loop restarts seamlessly.
Long : 1920x1080, chapter cards, slower 4-6 s shots.
"""
from __future__ import annotations

import json
import os
import random
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

from src import framing, look as looks, look_long as wide, thumb as thumbs
from src.common import CONFIG, OUT, WORK, duration, ffmpeg, has_audio, run
from src.footage import download, find_clips, mark_used
from src.smooth import FPS, SLOWEST, breaks
from src.soundtrack import mood_for
from src.vision import shows_animal
from src.voice import KOKORO, LONG_PACE, RATE, TAKE, Line, _read, narrate, pauses

FONT = os.getenv("CAPTION_FONT") or ("Arial Black" if sys.platform == "win32" else "DejaVu Sans")
THUMB_CLIPS = 14                 # so many of the video's clips are searched for its thumbnail
GRADE = "eq=contrast=1.06:saturation=1.12:gamma=0.98,unsharp=5:5:0.5,vignette=angle=PI/6"   # + soft cinematic vignette


# ---------------------------------------------------------------- footage
class NoFootage(RuntimeError):
    """The free libraries have no usable clip of this animal: make another video, never show a wrong animal."""


def _shot(src: Path, dur: float, w: int, h: int, out: Path, avoid: list[float], query: str = "",
          window: tuple[float, float] | None = None, at: list[float] | None = None, frames: int = 0, grade: str = GRADE,
          exact: bool = False) -> None:
    """One shot, framed on the animal (src/framing.py). `avoid` = starts already used from this clip."""
    total = duration(src)
    frames = frames or round(dur * FPS)
    slow = min(SLOWEST, max(1.0, (dur + 0.15) / max(0.5, total)))       # a little too short: slower, not twice
    real = dur / slow
    loop = ["-stream_loop", "-1"] if total < real + 0.1 else []
    p = framing.plan(framing.analyse(src, query), real, w, h, avoid, window, at, breaks(src), exact)
    avoid.append(p["start"])
    chain = (f"setpts={slow:.4f}*(PTS-STARTPTS)," if slow > 1 else "") + framing.filters(p, dur, w, h, grade)
    run([ffmpeg(), "-y", "-loglevel", "error", *loop, "-ss", f"{p['start']:.2f}", "-i", str(src),
         "-filter_complex", f"{chain},tpad=stop_mode=clone:stop_duration=1", "-frames:v", str(frames), "-an", "-c:v", "libx264", "-preset", "veryfast",
         "-crf", "18", str(out)])


def _ambience(src: Path, dur: float, out: Path) -> bool:
    """Keep the clip's own natural sound (birds, water, wind) when it has any; it fades at every cut, never jumps."""
    if not has_audio(src):
        return False
    try:
        run([ffmpeg(), "-y", "-loglevel", "error", "-stream_loop", "-1", "-i", str(src), "-t", f"{dur:.3f}",
             "-vn", "-ac", "2", "-ar", "48000",
             "-af", f"afade=t=in:d=0.08,afade=t=out:st={max(0.0, dur - 0.08):.3f}:d=0.08", str(out)])
        return True
    except RuntimeError:
        return False


def _silence(dur: float, out: Path) -> None:
    run([ffmpeg(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
         "-t", f"{dur:.3f}", str(out)])


def _good_clip(path: Path, query: str) -> bool:
    """The clip shows an animal (vision check) and the animal is really in the picture long enough to frame it."""
    if not (framing.detector_on() and framing.expects_animal(query)):
        return shows_animal(path, query)                   # species the detector doesn't know (or no detector)
    if framing.usable(framing.analyse(path, query), query):
        return True
    print(f"[framing] dropped {path.name} for '{query}': the animal is hardly ever in the picture")
    return False


def _worth_showing(clip: dict, path: Path, query: str) -> bool:
    """A clip found by name only: its tags must name this animal, and it must not be nearly black."""
    from src.longform import clear_picture, right_animal, unfit
    named = not unfit(clip, query) if clip["id"].startswith("commons-") else right_animal(clip, query)
    return named and clear_picture(path)


def _opening(src: Path, dur: float, w: int, h: int, workdir: Path, query: str, grade: str,
             moment: dict | None = None) -> float:
    """Cut the clip exactly as the Short would open with it, and score what is on screen (framing.opening)."""
    test = workdir / "opening_test.mp4"
    try:
        _shot(src, dur, w, h, test, [], query, (moment["start"], moment["end"]) if moment else None,
              moment.get("at") if moment else None, grade=grade, exact=bool(moment and moment.get("exact")))
        return framing.opening(test, query)
    except RuntimeError as exc:
        print(f"[opening] {src.name} could not be tested: {str(exc)[:100]}")
        return 0.0
    finally:
        test.unlink(missing_ok=True)


def _too_dark(shot: Path) -> bool:
    import subprocess
    r = subprocess.run([ffmpeg(), "-i", str(shot), "-vf", "blackdetect=d=0.4:pix_th=0.08", "-an", "-f", "null", "-"],
                       capture_output=True, text=True, errors="replace")
    return "black_start" in r.stderr


def build_shots(lines: list[Line], queries: list[str], seed_words: list[str], w: int, h: int,
                shot_len: float, workdir: Path, gap: float = 0.10,
                chosen: list[list[dict]] | None = None,
                moments: list[dict | None] | None = None, grade: str = GRADE,
                pictures: list[str | None] | None = None, at: list[float] | None = None,
                labels: list[str] | None = None) -> tuple[list[Path], list[Path], list[dict]]:
    """`chosen`: clips already picked and checked for each line (long videos planned on GitHub); no search then.
    `moments`: the exact seconds of a clip in which the animal does what the line says (src/match.py).
    `pictures`: a photograph of the real animal (src/real.py) or an AI picture (src/scenes.py), with a slow camera move.
    `at`: where the animal is in a photograph, from left (0) to right (1). `labels`: what each picture is."""
    portrait = h > w
    shots, ambi, credits, used_ids = [], [], [], set()
    starts: dict[str, list[float]] = {}
    shot_queries: list[str] = []
    n, clock, move = 0, 0.0, 0

    def frames(sec: float) -> int:
        """Exact frame count up to the shot's end on the video's clock, so cuts never drift away from the voice."""
        nonlocal clock
        first = round(clock * FPS)
        clock += sec
        return round(clock * FPS) - first
    for idx, (line, query) in enumerate(zip(lines, queries)):
        span = line.dur + (gap if idx < len(lines) - 1 else 0.0)   # keep picture locked to the voice incl. pauses
        pieces = max(1, round(span / shot_len))
        piece_dur = span / pieces
        if pictures and pictures[idx]:
            from src.illustrate import animate
            said = labels[idx] if labels else ""             # what this picture is, on the picture itself
            again = idx and pictures[idx - 1] == pictures[idx]
            move = move + 1 if again else idx                  # push in, pull out, pans: never the same move twice
            out, a = workdir / f"shot{n:03d}.mp4", workdir / f"amb{n:03d}.wav"
            if str(pictures[idx]).endswith(".mp4"):
                from src.motion import play
                play(Path(pictures[idx]), span, w, h, out, frames(span), said)
            elif Path(pictures[idx]).name.startswith("real_"):
                from src.real import show
                show(Path(pictures[idx]), w, h, out, move, frames(span), at[idx] if at else 0.5, said)
            else:
                animate(Path(pictures[idx]), span, w, h, out, move, frames(span), said)
            _silence(span, a)
            shots.append(out)
            ambi.append(a)
            shot_queries.append("")                            # nothing for the framing report to check
            n += 1
            continue
        moment = moments[idx] if moments else None
        path = download(moment["clip"]) if moment else None
        began, moment_mark = clock, 0.0
        ready_made = list(chosen[idx]) if chosen and chosen[idx] else []
        first = idx == 0 and portrait and not ready_made       # the opening shot decides whether people swipe
        if path and first:
            moment_mark = _opening(path, min(span, framing.OPEN_SECONDS), w, h, workdir, query, grade, moment)
            if moment_mark < framing.OPEN_OK and not moment.get("exact"):                  # weak: only used if the search finds nothing better
                path = None
        for clip, path in [(moment["clip"], path)] if path else []:   # one unbroken shot of the action, for the whole line
            out = workdir / f"shot{n:03d}.mp4"
            _shot(path, span, w, h, out, starts.setdefault(clip["id"], []), query, (moment["start"], moment["end"]),
                  moment.get("at"), frames(span), grade, bool(moment.get("exact")))
            if not _too_dark(out):
                a = workdir / f"amb{n:03d}.wav"
                _ambience(path, span, a) or _silence(span, a)
                shots.append(out)
                ambi.append(a)
                shot_queries.append(query)
                used_ids.add(clip["id"])
                if clip not in credits:
                    credits.append(clip)
                n += 1
                break
            clock = began
        if clock != began:
            continue
        key = [[c["id"] for c in ready_made], round(piece_dur, 3), pieces, w, h, grade]
        made = [workdir / f"shot{n + p:03d}.json" for p in range(pieces)]
        if ready_made and all(m.exists() for m in made):       # made before a break in this long video: keep it
            old = [json.loads(m.read_text(encoding="utf-8")) for m in made]
            if all(o["key"] == key for o in old):
                for o in old:
                    shots.append(workdir / f"shot{n:03d}.mp4")
                    ambi.append(workdir / f"amb{n:03d}.wav")
                    shot_queries.append(query)
                    used_ids.add(o["clip"]["id"])
                    starts.setdefault(o["clip"]["id"], []).extend(o["starts"])
                    if o["clip"] not in credits:
                        credits.append(o["clip"])
                    n += 1
                clock += span
                continue
        clips = ready_made or find_clips(query, portrait, need=pieces + 5, exclude=used_ids)   # spares for the shot check
        for fallback in seed_words if not ready_made else []:  # other footage of this story; never random wildlife
            if len(clips) >= pieces + 2:
                break
            clips += find_clips(fallback, portrait, need=pieces + 2 - len(clips),
                                exclude=used_ids | {c["id"] for c in clips})
        want = pieces + (4 if first else 2 if idx == 0 else 0)     # the first shot decides the swipe: choose from more
        ready: list[tuple[dict, Path]] = []
        spare = None
        for clip in clips:                                     # downloads can 404 or be too big: keep going
            if len(ready) >= want:
                break
            path = download(clip)
            if not path:
                used_ids.add(clip["id"])                       # too big or gone: don't ask again
            # a planned clip is checked against its own search (the intro shows several animals in one line)
            if path and not (_good_clip(path, clip.get("query", query) if ready_made else query)
                             and (ready_made or _worth_showing(clip, path, query))):
                used_ids.add(clip["id"])                       # remembered, so it is not offered again
                spare = spare or (clip, path)
                continue
            if path:
                ready.append((clip, path))
        if not ready and ready_made and spare:                 # it passed the check on GitHub: right animal, small in frame
            ready = [spare]
        weak = download(moment["clip"]) if first and moment else None      # fits the words, but opens weakly
        as_told = {**moment["clip"], "window": (moment["start"], moment["end"]), "at": moment.get("at")} if weak else {}
        if weak and not ready:
            ready = [(as_told, weak)]
        for fallback in seed_words if not ready else []:       # every result failed to download: widen
            for clip in find_clips(fallback, portrait, need=3, exclude=used_ids | {c["id"] for c in clips}):
                path = download(clip)
                if path and _good_clip(path, fallback):
                    ready.append((clip, path))
                    break
            if ready:
                break
        if not ready and credits:                              # reuse a clip already in this video
            for clip in random.sample(credits, len(credits)):
                path = download(clip)
                if path and (not framing.expects_animal(query) or _good_clip(path, query)):
                    ready = [(clip, path)]
                    break
        if not ready:
            raise NoFootage(f"no usable footage for '{query}' (are PEXELS/PIXABAY keys set?)")
        if first:                                              # open on the picture a stranger understands at once
            marks = {c["id"]: _opening(p, min(piece_dur, framing.OPEN_SECONDS), w, h, workdir, query, grade)
                     for c, p in ready}
            if weak and as_told["id"] not in marks:            # the shot that fits the words, when it is as good
                ready.append((as_told, weak))
                marks[as_told["id"]] = moment_mark + 0.05
            ready.sort(key=lambda cp: -marks[cp[0]["id"]])
            print(f"[opening] first shot {marks[ready[0][0]['id']]:.2f} of 1, chosen from "
                  f"{', '.join(f'{m:.2f}' for m in sorted(marks.values(), reverse=True))}")
        elif idx == 0 and not ready_made:                      # wide videos: the clearest, biggest view of the animal
            ready.sort(key=lambda cp: -framing.quality(framing.analyse(cp[1], query)))
        for p in range(pieces):
            count = frames(piece_dur)
            out = workdir / f"shot{n:03d}.mp4"
            clip, path = ready[p % len(ready)]
            _shot(path, piece_dur, w, h, out, starts.setdefault(clip["id"], []),
                  clip.get("query", query) if ready_made else query, clip.get("window"), clip.get("at"), count, grade)
            others = ready_made or [c for c, _ in ready]
            for other in [c for c in others if c["id"] != clip["id"]] if _too_dark(out) else []:
                other_path = download(other)                   # one black shot would fail the whole long video
                if other_path:
                    clip, path = other, other_path
                    _shot(path, piece_dur, w, h, out, starts.setdefault(clip["id"], []), clip.get("query", query),
                          clip.get("window"), clip.get("at"), count, grade)
                    if not _too_dark(out):
                        break
            used_ids.add(clip["id"])
            if clip not in credits:
                credits.append(clip)
            shots.append(out)
            shot_queries.append(query)
            a = workdir / f"amb{n:03d}.wav"
            if _ambience(path, piece_dur, a):
                ambi.append(a)
            else:
                _silence(piece_dur, a)
                ambi.append(a)
            if ready_made:
                (workdir / f"shot{n:03d}.json").write_text(json.dumps(
                    {"key": key, "clip": clip, "starts": starts[clip["id"]][-1:]}), encoding="utf-8")
            n += 1
    mark_used(list(used_ids))
    framing.report(shots, shot_queries)
    return shots, ambi, credits


# ---------------------------------------------------------------- captions
def _ts(t: float) -> str:
    h, rem = divmod(max(0.0, t), 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


POWER = re.compile(r"^(never|ever|only|first|last|every|still|alone|always|nobody|nothing|everything|forever|"
                   r"home|saved?|finally|instead|why|secret|impossible|biggest|smallest|fastest|deadliest|"
                   r"years?|miles|days|hours|thousands?|millions?|hundreds?|wrong|refused|waited|died|"
                   r"lived|loyal|love[sd]?|best|worst|true|real)$", re.I)


def _word(raw: str, active: bool) -> str:
    """The spoken word turns yellow; numbers and power words stay green. Colour only, never size: a word that grows
    pushes its neighbours sideways and the whole line jumps."""
    w = raw.upper().replace("{", "").replace("}", "")
    core = re.sub(r"[^\w']", "", w)
    if active:
        return r"{\c&H0000E5FF&}" + w + r"{\r}"
    if re.search(r"\d", core) or POWER.match(core):
        return r"{\c&H007AFF55&}" + w + r"{\r}"
    return w


LINE_CHARS = 18         # capitals that fit across a Short at the caption size


def _two_lines(words: list[str]) -> int | None:
    """Where to break a caption so its two lines are about equally wide (0 = one line is enough, None = too long)."""
    def width(ws: list[str]) -> int:
        return len(" ".join(ws))
    if len(words) == 1 or width(words) <= LINE_CHARS:
        return 0
    cut = min(range(1, len(words)), key=lambda k: max(width(words[:k]), width(words[k:])))
    fits = all(len(part) == 1 or width(part) <= LINE_CHARS for part in (words[:cut], words[cut:]))
    return cut if fits else None


def _short_captions(words: list[str], two_lines=_two_lines) -> list[tuple[int, int]]:
    """Captions of a Short as (first, last + 1) word: whole phrases of up to two lines that stay still while they are
    spoken. A caption never runs on into the next sentence, except that a tiny one ("Gently.") joins its neighbour.
    `two_lines` measures in the font of this Short (src/look.py)."""
    sentences, first = [], 0
    for k, word in enumerate(words):
        if word[-1:] in ".?!" or k == len(words) - 1:
            sentences.append((first, k + 1))
            first = k + 1
    joined: list[tuple[int, int]] = []
    for a, b in sentences:
        if joined and min(b - a, joined[-1][1] - joined[-1][0]) <= 2 and two_lines(words[joined[-1][0]:b]) is not None:
            joined[-1] = (joined[-1][0], b)
        else:
            joined.append((a, b))
    return [cap for a, b in joined for cap in _phrases(words, a, b, two_lines)]


# words that belong to the next one: a caption never ends on them if it can be helped
LEANS = {"a", "an", "the", "of", "to", "in", "on", "at", "by", "for", "from", "with", "near", "into", "and", "or", "but",
         "so", "that", "his", "her", "its", "their", "my", "your", "our", "is", "was", "are", "were", "than", "as",
         "she", "he", "they", "it", "named", "who", "when", "every", "other", "own"}


def _phrases(words: list[str], a: int, b: int, two_lines=_two_lines) -> list[tuple[int, int]]:
    """words[a:b] cut into as few captions as fit, at a comma if there is one, never between "18" and "feet"."""
    def cost(x: int, y: int) -> float:
        last = words[y - 1].lower()
        ends = 0 if y == b or last[-1:] in ",;:" else 5 if last in LEANS or last[-1:].isdigit() else 2
        return 4 + ends + (2 if y - x <= 2 else 0) + (0.05 * abs(y - x - 5))

    best: dict[int, tuple[float, list[tuple[int, int]]]] = {b: (0.0, [])}
    for x in range(b - 1, a - 1, -1):
        best[x] = min((cost(x, y) + best[y][0], [(x, y), *best[y][1]]) for y in range(x + 1, b + 1)
                      if two_lines(words[x:y]) is not None)
    return best[a][1]


def timed_captions(lines: list[Line], offsets: list[float], two_lines=_two_lines) -> list[tuple[float, list, float]]:
    """(start of the line, words, end on the video's clock) of every caption, without a blink in between."""
    caps = [(off, line.words[a:b], off + (line.words[b][0] if b < len(line.words) else line.dur))
            for line, off in zip(lines, offsets) for a, b in _short_captions([w[2] for w in line.words], two_lines)]
    out = []
    for n, (off, chunk, end) in enumerate(caps):
        if n + 1 < len(caps):                      # hold it until the next one starts: no blink between lines
            following = caps[n + 1][0] + caps[n + 1][1][0][0]
            end = following if following - end < 0.5 else end
        out.append((off, chunk, end))
    return out


def _short_events(lines: list[Line], offsets: list[float]) -> list[str]:
    events = []
    for off, chunk, end in timed_captions(lines, offsets):
        cut = _two_lines([c[2] for c in chunk])
        for j, (ws, _, _) in enumerate(chunk):     # same words, same place: only the yellow moves on
            until = off + chunk[j + 1][0] if j + 1 < len(chunk) else end
            text = "".join((r"\N" if k and k == cut else " " if k else "") + _word(c[2], k == j)
                           for k, c in enumerate(chunk))
            events.append(f"Dialogue: 0,{_ts(off + ws)},{_ts(until)},Cap,,0,0,0,,{{\\q2}}{text}")
    return events


def captions_ass(lines: list[Line], offsets: list[float], w: int, h: int, out: Path, short: bool,
                 hook_text: str = "", tag: tuple[str, str] | None = None, next_up: str = "") -> None:
    size = 80 if short else 66
    # Shorts: hung from the top (alignment 8), so the first line is always at the same height, with one line or two;
    # inside the middle third, clear of the UI
    align, margin = (8, 1070) if short else (2, 70)
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{FONT},{size},&H00FFFFFF,&H0000E5FF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,{6 if short else 4},2,{align},60,60,{margin},1
Style: Tag,{FONT},{46 if short else 34},&H0000E5FF,&H00FFFFFF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,4,1,7,60,60,{170 if short else 40},1
Style: Next,{FONT},{54 if short else 40},&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,5,3,8,70,70,{330 if short else 60},1
Style: Hook,{FONT},132,&H0000E5FF,&H00FFFFFF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,9,4,8,70,70,330,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []
    if short and hook_text:            # huge on-screen hook for the first 2.2 s: stops the scroll on muted phones
        txt = hook_text.upper().replace("{", "").replace("}", "")
        events.append(r"Dialogue: 1,0:00:00.00,0:00:02.20,Hook,,0,0,0,," + txt)
    if tag:                            # "TRUE STORY / Illustrative footage": honest label, top-left, first 4 s
        big, small = (t.replace("{", "").replace("}", "") for t in tag)
        events.append(f"Dialogue: 2,0:00:00.00,0:00:04.00,Tag,,0,0,0,,{{\\fad(150,300)}}{big.upper()}"
                      + (f"\\N{{\\fs{30 if short else 24}\\c&H00FFFFFF&\\b0}}{small}" if small else ""))
    if next_up and lines:              # last seconds: the next story, a reason to come back (text only, so the loop holds)
        end = offsets[-1] + lines[-1].dur
        events.append(f"Dialogue: 2,{_ts(max(2.4, end - 2.6))},{_ts(end + 0.2)},Next,,0,0,0,,"
                      r"{\fad(200,0)\c&H0000E5FF&}NEXT STORY\N{\c&H00FFFFFF&}"
                      + next_up.upper().replace("{", "").replace("}", ""))
    if short:
        events += _short_events(lines, offsets)
    for line, off in zip(lines, offsets) if not short else ():
        words = line.words
        i = 0
        while i < len(words):                      # a caption never runs on into the next sentence
            end_s = next((k + 1 for k in range(i, len(words)) if words[k][2][-1:] in ".?!"), len(words))
            rest = end_s - i                       # the words left in this sentence, split evenly: no lone last word
            after = i + -(-rest // -(-rest // 6))
            end = off + (words[after][0] if after < len(words) else line.dur)
            events.append(f"Dialogue: 0,{_ts(off + words[i][0])},{_ts(end)},Cap,,0,0,0,,"
                          + " ".join(w[2] for w in words[i:after]))
            i = after
    out.write_text(head + "\n".join(events) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- assemble
def _concat(files: list[Path], out: Path, workdir: Path, reencode_audio: bool = False) -> None:
    lst = workdir / f"{out.stem}_list.txt"
    lst.write_text("".join(f"file '{f.resolve().as_posix()}'\n" for f in files), encoding="utf-8")
    codec = ["-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2"] if reencode_audio else ["-c", "copy"]
    run([ffmpeg(), "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), *codec, str(out)])


# the narrator: chest and weight around 120 Hz, clear consonants at 3 kHz so phones still carry every word
VOICE_TONE = ("highpass=f=60,equalizer=f=120:t=q:w=1:g=3,acompressor=threshold=-20dB:ratio=3:attack=5:release=120,"
              "equalizer=f=3000:t=q:w=1:g=2")


def _escaped(path: Path) -> str:
    return path.resolve().as_posix().replace(":", r"\:")


def _dressed(look: dict, cuts: list[float], ass: Path, workdir: Path, short: bool = True) -> tuple[str, list[str]]:
    """Filter chain that sets the picture in its layout: picture -> scene changes -> frame -> text. ([frame] = the PNG)"""
    style = looks if short else wide
    x, y, w, h = style.LAYOUTS[look["layout"]]["win"]
    vf = "tpad=stop_mode=clone:stop_duration=2"
    if (w, h) != (style.W, style.H):
        vf += f",pad={style.W}:{style.H}:{x}:{y}"
    changes = workdir / "changes.ass"
    if style.write_changes(look, cuts, changes):
        vf += f",ass='{_escaped(changes)}'"
    text = f"ass='{_escaped(ass)}':fontsdir='{_escaped(looks.FONTS)}'"
    png = style.frame(look, workdir / "frame.png")
    if not png:
        return f"{vf},{text}", []
    return f"{vf}[pic];[pic][frame]overlay=0:0,{text}", ["-i", str(png)]


def assemble(lines: list[Line], shots: list[Path], ambi: list[Path], w: int, h: int, out: Path,
             workdir: Path, short: bool, gap: float = 0.10, cards: list[tuple[float, str]] | None = None,
             hook_text: str = "", tag: tuple[str, str] | None = None, mood: str | None = None,
             seed: str = "", next_up: str = "", look: dict | None = None) -> Path:
    """`look`: the template of this video (src/look.py for Shorts, src/look_long.py for long ones); None = plain style."""
    # narration track with tiny breaths between lines
    pieces, offsets, t = [], [], 0.0
    silence = workdir / "gap.wav"
    run([ffmpeg(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
         "-t", f"{gap:.2f}", str(silence)])
    for i, line in enumerate(lines):
        wav = workdir / f"v{i:02d}.wav"
        run([ffmpeg(), "-y", "-loglevel", "error", "-i", str(line.audio), "-ar", "48000", "-ac", "2", str(wav)])
        offsets.append(t)
        pieces.append(wav)
        t += line.dur
        if i < len(lines) - 1:
            pieces.append(silence)
            t += gap
    voice = workdir / "voice.wav"
    _concat(pieces, voice, workdir, reencode_audio=True)
    total = duration(voice)
    # footage: stretch the cut list to the voice length (gaps included)
    video = workdir / "video.mp4"
    _concat(shots, video, workdir)
    amb = workdir / "ambience.wav"
    _concat(ambi, amb, workdir, reencode_audio=True)
    ass = workdir / "captions.ass"
    if look and not short:
        wide.write_text(look, lines, offsets, ass, tag, cards)
        vf, frame_in = _dressed(look, [c[0] for c in cards or []], ass, workdir, short=False)
    elif look:
        looks.write_text(look, lines, offsets, ass, hook_text, tag, next_up)
        vf, frame_in = _dressed(look, offsets[1:], ass, workdir)
    else:
        captions_ass(lines, offsets, w, h, ass, short, hook_text, tag, next_up)
        vf, frame_in = f"tpad=stop_mode=clone:stop_duration=2,ass='{_escaped(ass)}'", []
    if cards and not look:
        for start, txt in cards:                                   # chapter titles (long videos)
            safe = txt.replace("'", "").replace(":", " ")
            size = min(96, int(w * 0.86 / (0.68 * max(1, len(safe)))))          # long titles stay inside the frame
            vf += (f",drawtext=text='{safe.upper()}':fontcolor=white:fontsize={size}:borderw=6:bordercolor=black"
                   f":x=(w-text_w)/2:y=h*0.12:enable='between(t,{start:.2f},{start + 2.8:.2f})'"
                   + (":font='DejaVu Sans'" if sys.platform != "win32" else ":font='Arial'"))
    # sound: voice mastered for phones + the clips' own nature sound + faint air bed so it never sounds dead
    # + (studio) an original mood score that ducks under every word, whooshes on scene changes, a hit on the hook
    extra_in, music_on = [], bool(mood) and CONFIG.get("music", {}).get("enabled", True)
    if music_on:
        from src.soundtrack import music_track, sfx_track
        mcfg = CONFIG.get("music", {})
        length = total + 2.5
        music_track(mood, length, workdir / "music.wav", seed or out.stem, lead=look["lead"] if look else "house")
        cuts = [offsets[i] for i in range(1, len(lines))] if short else [c[0] for c in cards or [] if c[0] > 1]
        sfx_track(length, workdir / "sfx.wav", cuts if mcfg.get("whooshes", True) else [],
                  with_hit=short and bool(hook_text) and mcfg.get("hookHit", True), seed=seed or out.stem,
                  level=float(mcfg.get("sfxLevel", 0.30)), style=look["sound"] if look else "whoosh")
        extra_in = ["-i", str(workdir / "music.wav"), "-i", str(workdir / "sfx.wav")]
        mvol = float(mcfg.get("level", 0.17) if short else mcfg.get("longLevel", 0.13))
        af = (f"[0:a]{VOICE_TONE},volume=1.0,asplit=2[v][key];"
              "[1:a]volume=0.16,lowpass=f=9000[a];"
              "anoisesrc=color=brown:amplitude=0.02:r=48000,lowpass=f=500,volume=0.35[n];"
              f"[2:a]volume={mvol},equalizer=f=2500:t=q:w=1.2:g=-4[mraw];"     # carve room for the voice
              "[mraw][key]sidechaincompress=threshold=0.04:ratio=6:attack=15:release=350:makeup=1[m];"
              "[3:a]volume=1.0[fx];"
              "[v][a][n][m][fx]amix=inputs=5:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=9[out]")
    else:
        af = (f"[0:a]{VOICE_TONE},volume=1.0[v];"
              "[1:a]volume=0.16,lowpass=f=9000[a];"
              "anoisesrc=color=brown:amplitude=0.02:r=48000,lowpass=f=500,volume=0.5[n];"
              "[v][a][n]amix=inputs=3:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=9[out]")
    # The sound is mixed on its own and then copied in. Mixed in the same pass as the picture, ffmpeg 8 loses whole
    # seconds of it whenever the picture is slow to encode.
    sound = workdir / "sound.m4a"
    run([ffmpeg(), "-y", "-loglevel", "error", "-i", str(voice), "-i", str(amb), *extra_in, "-filter_complex", af,
         "-map", "[out]", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", str(sound)])
    out.parent.mkdir(parents=True, exist_ok=True)
    # -reinit_filter 0: a shot with other colour tags must not restart the filters, that would drop the still frame image
    run([ffmpeg(), "-y", "-loglevel", "error", "-reinit_filter", "0", "-i", str(video), "-i", str(sound), *frame_in,
         "-filter_complex", f"[0:v]{vf.replace('[frame]', '[2:v]')}[vid]", "-map", "[vid]", "-map", "1:a",
         "-t", f"{total + (0.15 if short else 1.5):.3f}", "-r", "30",
         "-c:v", "libx264", "-preset", os.getenv("X264_PRESET", "medium"), "-crf", "19", "-pix_fmt", "yuv420p",
         "-profile:v", "high", "-c:a", "copy", "-movflags", "+faststart", str(out)])
    return out


def sound_problems(video: Path, total: float) -> list[str]:
    """Is the finished video's sound complete? Lost pieces leave no silence to detect: the sound that is left is
    simply shorter than the narration (`total` seconds)."""
    try:
        heard = _read(video)
    except subprocess.CalledProcessError:
        return ["the video has no sound"]
    out = []
    if len(heard) / RATE < total - 0.3:
        out.append(f"{total - len(heard) / RATE:.1f}s of the sound is missing")
    step = RATE // 10
    loud = np.sqrt((heard[:len(heard) // step * step].reshape(-1, step) ** 2).mean(1)) > 0.003        # -50 dB
    quiet = longest = 0
    for x in loud:
        quiet = 0 if x else quiet + 1
        longest = max(longest, quiet)
    if longest >= 10:                                        # music, air and nature sound never stop for a second
        out.append(f"the sound is silent for {longest / 10:.1f}s")
    return out


def frame_problems(video: Path, png: Path) -> list[str]:
    """Is the coloured frame around the picture still there at the end? (24 Dec 2026: it turned black after 9 s.)"""
    if not png.exists():
        return []
    from PIL import Image
    img = Image.open(png).convert("RGBA")
    w, h = img.width // 10, img.height // 10
    small = img.resize((w, h))
    want, solid = np.asarray(small)[..., :3].astype(int), np.asarray(small)[..., 3] == 255
    if solid.mean() < 0.05:                                  # only thin lines: nothing to compare
        return []
    r = subprocess.run([ffmpeg(), "-loglevel", "error", "-ss", f"{max(0.0, duration(video) - 0.8):.2f}", "-i", str(video),
                        "-frames:v", "1", "-vf", f"scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True)
    if len(r.stdout) != w * h * 3:
        return []
    got = np.frombuffer(r.stdout, np.uint8).reshape(h, w, 3).astype(int)
    off = float(np.median(np.abs(got - want).mean(2)[solid]))
    return [f"the coloured frame is lost before the end (off by {off:.0f})"] if off > 14 else []


def quality_check(video: Path, voice: Path, short: bool, max_pause: float = 0.6,
                  window: tuple[int, int, int, int] | None = None) -> list[str]:
    """Reject a render before upload if the narration has a dead gap, sound is missing or the picture freezes / goes black.
    `window`: where the picture is (x, y, w, h), so a still frame around it does not count as a freeze."""
    problems = []
    total = duration(voice)
    for start, dur in pauses(voice, max_pause):
        if start < total - 0.8:                              # ignore the very end
            problems.append(f"narration silent {dur:.1f}s at {start:.1f}s")
    problems += sound_problems(video, total)
    crop = "crop={2}:{3}:{0}:{1},".format(*window) if window else ""
    r = subprocess.run([ffmpeg(), "-i", str(video), "-vf", crop + "freezedetect=n=0.002:d=2.0,blackdetect=d=0.5:pix_th=0.08",
                        "-an", "-f", "null", "-"], capture_output=True, text=True, errors="replace")
    vdur = duration(video)
    for t in re.findall(r"freeze_start: ([\d.]+)", r.stderr):
        if float(t) < vdur - 2.2:                            # the last frame is held on purpose
            problems.append(f"picture frozen from {float(t):.1f}s")
    for t in re.findall(r"black_start:([\d.]+)", r.stderr):
        problems.append(f"black picture at {float(t):.1f}s")
    if abs(vdur - total) > (0.6 if short else 2.0):
        problems.append(f"video {vdur:.1f}s vs narration {total:.1f}s")
    return problems


def thumbnail(frame_src: Path, text: str, out: Path, w: int, h: int, look: dict | None = None) -> Path | None:
    try:
        from PIL import Image, ImageDraw, ImageFont, ImageEnhance
        tmp = out.with_suffix(".frame.jpg")
        d = duration(frame_src)
        run([ffmpeg(), "-y", "-loglevel", "error", "-ss", f"{d * 0.4:.2f}", "-i", str(frame_src), "-frames:v", "1",
             "-vf", f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}", str(tmp)])
        img = ImageEnhance.Contrast(Image.open(tmp).convert("RGB")).enhance(1.15)
        img = ImageEnhance.Color(img).enhance(1.25)
        if look:
            wide.thumbnail(look, img, text).save(out, quality=92)
            tmp.unlink(missing_ok=True)
            return out
        draw = ImageDraw.Draw(img)
        font = None
        for f in ("C:/Windows/Fonts/ariblk.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                  "C:/Windows/Fonts/arialbd.ttf"):
            if Path(f).exists():
                font = ImageFont.truetype(f, int(h * 0.13))
                break
        font = font or ImageFont.load_default()
        txt = text.upper()[:28]
        tw = draw.textlength(txt, font=font)
        x, y = (w - tw) / 2, h * 0.70
        draw.text((x, y), txt, font=font, fill=(255, 229, 0), stroke_width=int(h * 0.012), stroke_fill=(0, 0, 0))
        img.save(out, quality=92)
        tmp.unlink(missing_ok=True)
        return out
    except Exception as exc:  # noqa: BLE001
        print(f"[render] thumbnail skipped: {exc}")
        return None


def story_tag(script: dict) -> tuple[str, str] | None:
    if str(script.get("format", "")).startswith("story"):
        big = "True story" if script.get("kind") == "true" or script["type"] == "long" else "Wild story"
        series = {"pet": CONFIG.get("geniusSeries", "Genius animals"), "pact": CONFIG.get("pactSeries", "Wild pact")}
        series["trained"] = series["pet"]
        if script.get("kind") in series:                    # a numbered series people can follow
            big = series[script["kind"]] + (f" #{script['episode']}" if script.get("episode") else "")
        if script.get("visual") == "illustrated":
            return big, "AI-generated visuals"
        if script.get("photos"):
            if script.get("ai_scenes"):
                return big, "Real photos, some scenes AI-generated"
            return big, "Real photos" if all(x.get("real") for x in script["lines"]) else "Real photos and illustrative footage"
        if script.get("ai_scenes"):
            return big, "AI-generated visuals" if script["ai_scenes"] == "all" else "Some scenes are AI-generated"
        return big, "Illustrative footage" if script.get("illustrative") else ""
    return None


def _punctuated(lines: list[Line]) -> list[Line]:
    """Captions: the voice returns bare words; put the script's own punctuation back."""
    for ln in lines:
        written = ln.text.split()
        sizes = [len(w.split()) for _, _, w in ln.words]          # "18 feet" can come back as one word
        if len(written) == sum(sizes) and all(sizes):
            rest = iter(written)
            ln.words = [(a, b, " ".join(next(rest) for _ in range(n))) for (a, b, _), n in zip(ln.words, sizes)]
    return lines


def _one_voice(texts: list[str], voice: str, folder: Path, **how) -> list[Line]:
    """The whole video in one voice: if the narrator stops answering, start again with a backup that sounds alike."""
    last: Exception | None = None
    for v in [*[voice, *(x for x in CONFIG["voices"] if x != voice)][:3], KOKORO]:
        try:
            return narrate(texts, v, folder, **how)
        except RuntimeError as exc:
            last = exc
            print(f"[voice] {v} is not answering, recording the whole video with another voice")
    raise last or RuntimeError("no voice")


def _voice_once(texts: list[str], voice: str, work: Path) -> list[Line]:
    """Narrate, and keep the result: a run that is cut off later does not have to voice 100 lines again."""
    saved = work / "lines.json"
    if saved.exists():
        data = json.loads(saved.read_text(encoding="utf-8"))
        data = data if isinstance(data, dict) and data.get("pace") == [LONG_PACE, TAKE] else {"lines": []}   # another pace: again
        old = [Line(x["text"], Path(x["audio"]), x["dur"], [tuple(t) for t in x["words"]]) for x in data["lines"]]
        if [x.text for x in old] == texts and all(x.audio.exists() for x in old):
            print("[voice] narration already recorded")
            return old
    lines = _one_voice(texts, voice, work / "voice", patient=True)
    saved.write_text(json.dumps({"pace": [LONG_PACE, TAKE], "lines": [
        {"text": x.text, "audio": str(x.audio), "dur": x.dur, "words": x.words} for x in lines]}), encoding="utf-8")
    return lines


def _thumbnail(script: dict, credits: list[dict], video: Path, size: tuple[int, int]) -> Path | None:
    """The big thumbnail (src/thumb.py), from the very clips that are in the video."""
    if script.get("visual") == "illustrated":
        return None
    clips = [p for c in credits[:THUMB_CLIPS] if (p := download(c))]          # already on disk
    text = script.get("thumbnail_text") or script.get("hook_text") or ""
    query = script["lines"][0]["footage"] if size == thumbs.SHORT else ""      # a long video has many animals
    return thumbs.make(clips, text, video.with_suffix(".jpg"), size, query, script["slug"], script.get("kind") == "funny",
                       [Path(x["picture"]) for x in script["lines"] if x.get("real")])


def _shot_at(shots: list[Path], t: float) -> Path:
    for s in shots:
        t -= duration(s)
        if t < 0:
            return s
    return shots[-1]


def _cues(lines: list[Line], gap: float) -> list[tuple[float, float, str]]:
    """Caption cues on the same timeline as assemble() (each line starts after the previous line + gap)."""
    from src.seo import cues
    offsets, t = [], 0.0
    for ln in lines:
        offsets.append(t)
        t += ln.dur + gap
    return cues(lines, offsets)


def render_short(script: dict) -> dict:
    work = WORK / script["slug"]
    work.mkdir(parents=True, exist_ok=True)
    texts = [x["text"] for x in script["lines"]]
    queries = [x["footage"] for x in script["lines"]]
    look = script["look"] = looks.pick(script)          # saved with the topic, so no later Short looks the same
    print(f"[look] {looks.describe(look)}")
    window = looks.LAYOUTS[look["layout"]]["win"]
    w, h = window[2:]
    lines = _punctuated(_one_voice(texts, script["voice"], work / "voice", max_total=script.get("max_seconds", 38.0)))
    # fact Shorts cut every ~1.8 s to keep thumbs off the swipe; stories breathe a little more (~2.3 s)
    if script.get("visual") == "illustrated":
        from src.illustrate import build_scenes
        shots, ambi, credits, made = build_scenes(lines, script, w, h, work, gap=0.06)
        print(f"[render] {made} AI-illustrated scenes")
        if not made:                                   # image service down: honest real-footage video instead
            script["visual"], script["synthetic"] = "footage", False
            script["illustrative"] = script.get("kind") in ("true", "pet", "trained", "pact")
    if script.get("visual") != "illustrated":
        shots, ambi, credits = build_shots(lines, queries, script["footage_seed"], w, h,
                                           script.get("shot_len", 1.8) * look["pace"], work, gap=0.06,
                                           grade=looks.GRADES[look["grade"]],
                                           moments=[x.get("moment") for x in script["lines"]],
                                           pictures=[x.get("picture") for x in script["lines"]],
                                           at=[x.get("at", 0.5) for x in script["lines"]],
                                           labels=[x.get("label", "") for x in script["lines"]])
    out = OUT / "shorts" / f"{script['slug']}.mp4"
    assemble(lines, shots, ambi, 1080, 1920, out, work, short=True, gap=0.06,
             hook_text=script.get("hook_text") or script.get("thumbnail_text", ""), tag=story_tag(script),
             mood=mood_for(script), seed=script["slug"], next_up=script.get("next_up", ""), look=look)
    problems = quality_check(out, work / "voice.wav", short=True, window=window) + frame_problems(out, work / "frame.png")
    if problems:
        raise RuntimeError("quality check failed, not uploading: " + "; ".join(problems))
    thumb = _thumbnail(script, credits, out, thumbs.SHORT)
    return {"video": out, "credits": credits, "duration": duration(out), "captions": _cues(lines, 0.06), "thumbnail": thumb}


def render_long(script: dict) -> dict:
    work = WORK / script["slug"]
    work.mkdir(parents=True, exist_ok=True)
    saved = work / "look.json"                 # a render that was cut off goes on in the same look, whatever came out since
    look = script["look"] = json.loads(saved.read_text(encoding="utf-8")) if saved.exists() else wide.pick(script)
    saved.write_text(json.dumps(look), encoding="utf-8")
    print(f"[look] {wide.describe(look)}")
    window = wide.LAYOUTS[look["layout"]]["win"]
    texts, queries, chapter_at_line = [script["intro"]], [script.get("intro_footage") or "wildlife"], {}
    for c in script["chapters"]:
        if c.get("heading"):                       # studio scripts may have no chapter titles
            chapter_at_line[len(texts)] = c["heading"]
        for x in c["lines"]:
            texts.append(x["text"])
            queries.append(x["footage"])
    texts.append(script["outro"])
    queries.append(queries[-1])
    lines = _punctuated(_voice_once(texts, script["voice"], work))
    seeds = [q.split()[0] for q in queries]
    chosen = [script.get("intro_clips") or [], *(x.get("clips") or [] for c in script["chapters"] for x in c["lines"]),
              script.get("outro_clips") or []]
    shots, ambi, credits = build_shots(lines, queries, seeds, *window[2:], 5.0 * look["pace"], work, gap=0.25, chosen=chosen,
                                       grade=looks.GRADES[look["grade"]])
    t, cards, chapters = 0.0, [], []
    for i, ln in enumerate(lines):
        if i in chapter_at_line:
            cards.append((t, chapter_at_line[i]))
            chapters.append((t, chapter_at_line[i]))
        t += ln.dur + 0.25
    out = OUT / "long" / f"{script['slug']}.mp4"
    assemble(lines, shots, ambi, 1920, 1080, out, work, short=False, gap=0.25, cards=cards, tag=story_tag(script),
             mood=mood_for(script), seed=script["slug"], look=look)
    problems = quality_check(out, work / "voice.wav", short=False, window=window) + frame_problems(out, work / "frame.png")
    if problems:
        raise RuntimeError("quality check failed, not uploading: " + "; ".join(problems))
    thumb = _thumbnail(script, credits, out, thumbs.LONG) or thumbnail(
        _shot_at(shots, chapters[-1][0] + 1) if chapters else shots[len(shots) // 2], script.get("thumbnail_text", ""),
        out.with_suffix(".jpg"), 1280, 720, look)
    return {"video": out, "credits": credits, "duration": duration(out), "chapters": chapters, "thumbnail": thumb,
            "captions": _cues(lines, 0.25)}
