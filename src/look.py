"""A template of its own for every Short: no two of them look, open, move or sound the same.

One look = one value on every axis below (layout, colours, font, caption style, opening title, scene change, picture
grade, sound effects, lead instrument, cutting pace). `pick` reads the looks of earlier Shorts from
data/used_topics.json (script.remember saves them) and
  * leaves out, on every axis, whatever the last Shorts used, so neighbours in the feed differ in everything;
  * never gives the same combination twice, nor the same layout + colours + opening.

What stays the same on purpose: the narrator, the small WILD PACT mark, honest labels, and calm captions
(render._short_captions: whole phrases in one fixed place, only the colour moves).
"""
from __future__ import annotations

import random
import re
from functools import lru_cache
from pathlib import Path

from src.common import DATA, ROOT, load_json

W, H = 1080, 1920
FONTS = ROOT / "assets" / "fonts"
USED = DATA / "used_topics.json"

# ground = frame around the picture, ink / mark = text and highlight on it, accent / power = highlights on the picture
PALETTES = {
    "savanna": dict(ground="#2B1A0E", ink="#FFF3DF", mark="#FFB627", accent="#FFC233", power="#FF8A3D"),
    "jungle": dict(ground="#0F2E22", ink="#F1FBEF", mark="#8BE15A", accent="#A6F065", power="#FFE066"),
    "arctic": dict(ground="#E6F1F7", ink="#12303F", mark="#0A6C99", accent="#7FE3FF", power="#FFFFFF"),
    "ember": dict(ground="#1C0F12", ink="#FFECE4", mark="#FF6B4A", accent="#FF7A59", power="#FFD166"),
    "paper": dict(ground="#F4ECDC", ink="#26201A", mark="#B3361E", accent="#FFE8B8", power="#FF9E80"),
    "reef": dict(ground="#062B3A", ink="#E9FBFF", mark="#2EE6C5", accent="#3DF0CF", power="#FF9F80"),
    "berry": dict(ground="#2A0F2E", ink="#FCEBFF", mark="#FF6FB5", accent="#FF86C3", power="#FFE27A"),
    "sunflower": dict(ground="#FFC928", ink="#1F1A08", mark="#8A2B00", accent="#FFD84A", power="#FFFFFF"),
    "slate": dict(ground="#1D242C", ink="#F2F5F8", mark="#9AD1FF", accent="#A9D8FF", power="#FFC46B"),
    "moss": dict(ground="#D9E2C5", ink="#22301A", mark="#3B6B12", accent="#D4F58A", power="#FFFFFF"),
    "coral": dict(ground="#B93A28", ink="#FFFFFF", mark="#FFDF8A", accent="#FFA08C", power="#FFF0A8"),
    "midnight": dict(ground="#0D1033", ink="#EEF0FF", mark="#B79CFF", accent="#C3ACFF", power="#8CF5D2"),
    "sand": dict(ground="#D8C09A", ink="#2B2114", mark="#7A2E12", accent="#FFDFA3", power="#9FE8FF"),
    "mono": dict(ground="#111111", ink="#FFFFFF", mark="#FF4D4D", accent="#FF6666", power="#FFFFFF"),
}

SERIOUS = ("anton", "bebas-neue", "archivo-black", "oswald", "poppins", "montserrat", "alfa-slab-one", "league-spartan",
           "bitter")
PLAYFUL = ("bangers", "luckiest-guy", "titan-one", "lilita-one", "poppins", "archivo-black", "alfa-slab-one",
           "league-spartan")
FONT_NAMES = tuple(dict.fromkeys(SERIOUS + PLAYFUL))

# win = where the picture is (x, y, w, h; always taller than wide, so the clip search stays on portrait framing)
# cap = captions: centre x, top y, width; ground = they stand on the frame instead of on the picture
# Phones cover the top 130 px, everything below y=1520 and the right edge: nothing to read goes there.
LAYOUTS = {
    "full": dict(win=(0, 0, 1080, 1920), cap=(540, 1070, 900), ground=False),
    "viewfinder": dict(win=(0, 0, 1080, 1920), cap=(540, 1090, 860), ground=False),
    "line": dict(win=(0, 0, 1080, 1920), cap=(540, 1080, 860), ground=False),
    "film": dict(win=(90, 0, 900, 1920), cap=(540, 1080, 800), ground=False),
    "arch": dict(win=(60, 230, 960, 1270), cap=(540, 1130, 840), ground=False),
    "header": dict(win=(0, 420, 1080, 1500), cap=(540, 1110, 900), ground=False),
    "card": dict(win=(60, 240, 960, 1010), cap=(540, 1290, 900), ground=True),
    "polaroid": dict(win=(100, 270, 880, 960), cap=(540, 1262, 840), ground=True),
    "footer": dict(win=(0, 0, 1080, 1260), cap=(540, 1310, 900), ground=True),
    "bands": dict(win=(0, 250, 1080, 1090), cap=(540, 1376, 900), ground=True),
}
PATTERNS = ("plain", "dots", "stripes", "grid", "paws", "waves", "rings")
CAPTIONS = ("outline", "bar", "tile", "reveal", "clean", "underline")
OPENINGS = ("poster", "label", "stack", "ribbon", "typed", "sticker", "hollow")
CHANGES = ("cut", "flash", "dip", "sweep", "slant", "shutter", "blinds")
SHARP = "unsharp=5:5:0.5"
GRADES = {
    "natural": f"eq=contrast=1.06:saturation=1.12:gamma=0.98,{SHARP},vignette=angle=PI/6",
    "golden": f"eq=contrast=1.05:saturation=1.14,colorbalance=rm=0.05:bm=-0.05:rh=0.03:bh=-0.04,{SHARP},vignette=angle=PI/7",
    "cool": f"eq=contrast=1.07:saturation=1.06,colorbalance=rm=-0.03:bm=0.04:bs=0.03,{SHARP},vignette=angle=PI/6",
    "vivid": f"eq=contrast=1.08:saturation=1.26:gamma=1.02,{SHARP}",
    "film": f"curves=all='0/0.035 0.25/0.23 0.75/0.79 1/0.97',eq=saturation=1.02,{SHARP},vignette=angle=PI/5.5",
    "bright": f"eq=contrast=1.03:saturation=1.12:gamma=1.07,{SHARP}",
}
SOUNDS = ("whoosh", "swish", "tick", "drop", "quiet")
LEADS = ("house", "bells", "pluck", "strings")
PACES = (0.86, 1.0, 1.15)

AXES: dict[str, tuple] = {
    "layout": tuple(LAYOUTS), "palette": tuple(PALETTES), "font": FONT_NAMES, "captions": CAPTIONS,
    "opening": OPENINGS, "change": CHANGES, "grade": tuple(GRADES), "pattern": PATTERNS, "sound": SOUNDS,
    "lead": LEADS, "pace": PACES,
}


# ---------------------------------------------------------------- choosing
def _playful(script: dict) -> bool:
    return script.get("kind") == "funny" or str(script.get("format", "")).startswith("funny")


def history(kind: str = "short") -> list[dict]:
    """Looks of earlier videos, oldest first: "short" or "long" (src/look_long.py), which have their own templates."""
    return [u["look"] for u in load_json(USED, []) if isinstance(u.get("look"), dict) and u.get("type", "short") == kind]


def least_recent(options, used: list, rnd: random.Random):
    """A random option among those not used lately (60 % of them rest at any time)."""
    options = list(options)
    rest = set(used[-(len(options) * 3 // 5):]) if len(options) * 3 // 5 else set()
    return rnd.choice([o for o in options if o not in rest] or options)


def opening_title(group: str, past: list[dict]) -> str:
    """"on" = the hook title covers the top of the picture for 2.2 s, "off" = nothing hides the animal.

    Our three Shorts with the most "stayed to watch" had no title, but they differed in other ways too, so this is
    tested: every other story (and every other funny Short) goes without one, and the weekly review compares them.
    Once it has a clear answer (data/learned.json: opening_title) that one is used."""
    learned = load_json(DATA / "learned.json", {})
    winner = learned.get("opening_title") if isinstance(learned, dict) else None
    if winner in ("on", "off"):
        return winner
    last = next((p["title"] for p in reversed(past) if p.get("title") and p.get("group") == group), "on")
    return "off" if last == "on" else "on"


def _key(look: dict) -> tuple:
    return tuple(look.get(a) for a in AXES)


def _face(look: dict) -> tuple:
    return look.get("layout"), look.get("palette"), look.get("opening")


def pick(script: dict, past: list[dict] | None = None) -> dict:
    """The look of this Short. The same script with the same history gets the same look (a retry changes nothing)."""
    if isinstance(script.get("look"), dict):
        return script["look"]
    past = history() if past is None else past
    rnd = random.Random(f"{script.get('slug')}|{len(past)}")
    keys, faces = {_key(p) for p in past}, {_face(p) for p in past}
    look: dict = {}
    for attempt in range(400):
        look = {}
        for axis, values in AXES.items():
            if axis == "font":
                values = PLAYFUL if _playful(script) else SERIOUS
            # nearly every face used up (years from now): forget the resting rule before repeating a face
            used = [p.get(axis) for p in past] if attempt < 300 else []
            look[axis] = least_recent(values, used, rnd)
        if _key(look) not in keys and _face(look) not in faces:
            break
    look["group"] = "funny" if _playful(script) else "story"
    look["title"] = opening_title(look["group"], past)
    return look


def describe(look: dict) -> str:
    return ", ".join(f"{a} {look[a]}" for a in AXES) + f", title {look.get('title', 'on')}"


# ---------------------------------------------------------------- text measuring
@lru_cache(maxsize=None)
def _metrics(font: str) -> tuple[float, float, float]:
    """(line height, ascent, capital height) per em. libass sizes a font by its Windows line height, which only the
    file itself tells: read it from the tables (no extra library on the runner)."""
    import struct
    from PIL import ImageFont
    raw = (FONTS / f"{font}.ttf").read_bytes()
    tables = {raw[12 + 16 * i:16 + 16 * i]: struct.unpack(">I", raw[20 + 16 * i:24 + 16 * i])[0]
              for i in range(struct.unpack(">H", raw[4:6])[0])}
    upem = struct.unpack(">H", raw[tables[b"head"] + 18:tables[b"head"] + 20])[0]
    asc, desc = struct.unpack(">HH", raw[tables[b"OS/2"] + 74:tables[b"OS/2"] + 78])
    capital = -ImageFont.truetype(str(FONTS / f"{font}.ttf"), 1000).getbbox("H", anchor="ls")[1] / 1000
    return (asc + desc) / upem, asc / upem, capital


@lru_cache(maxsize=4096)
def width(text: str, font: str, em: float) -> float:
    from PIL import ImageFont
    return ImageFont.truetype(str(FONTS / f"{font}.ttf"), 200).getlength(text) * em / 200


def em_for_caps(font: str, caps: float) -> float:
    """Fonts differ a lot in height at the same size: ask for capitals of `caps` pixels instead."""
    return caps / _metrics(font)[2]


def ass_size(font: str, em: float) -> float:
    return round(em * _metrics(font)[0], 1)


def family(font: str) -> str:
    return "WP " + font.replace("-", " ").title()


def plain(text: str) -> str:
    """Only what the fonts can draw: no emoji, no ASS control characters."""
    text = text.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"').replace("…", "...")
    return " ".join(re.sub(r"[^\x20-\x7E\u00A0-\u00FF\u2013\u2014]|[{}\\]", "", text).split())


def fit(text: str, font: str, max_w: float, caps: float, max_lines: int) -> tuple[list[str], float]:
    """Break `text` into balanced lines and find the largest size (capitals up to `caps` px) that fits: (lines, em)."""
    words = text.split() or [""]
    best: tuple[float, list[str]] = (0.0, [text])
    for n in range(1, min(max_lines, len(words)) + 1):
        for cuts in _splits(len(words), n):
            lines = [" ".join(words[a:b]) for a, b in zip((0, *cuts), (*cuts, len(words)))]
            em = min(em_for_caps(font, caps), max_w / max(width(x, font, 1.0) for x in lines))
            if em > best[0] * 1.08 or (em >= best[0] * 0.999 and len(lines) == len(best[1])
                                       and _ragged(lines, font) < _ragged(best[1], font)):
                best = (em, lines)
    return best[1], best[0]


def _splits(words: int, lines: int):
    from itertools import combinations
    return combinations(range(1, words), lines - 1)


def _ragged(lines: list[str], font: str) -> float:
    ws = [width(x, font, 1.0) for x in lines]
    return max(ws) - min(ws)


# ---------------------------------------------------------------- ASS pieces
def rgb(hex_: str) -> tuple[int, int, int]:
    return tuple(int(hex_[i:i + 2], 16) for i in (1, 3, 5))  # type: ignore[return-value]


def _c(hex_: str) -> str:
    r, g, b = rgb(hex_)
    return f"&H{b:02X}{g:02X}{r:02X}&"


def luminance(hex_: str) -> float:
    lin = [(v / 255 / 12.92 if v / 255 <= 0.03928 else ((v / 255 + 0.055) / 1.055) ** 2.4) for v in rgb(hex_)]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a: str, b: str) -> float:
    x, y = sorted((luminance(a), luminance(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


def on(colour: str) -> str:
    """Black or white, whichever reads better on `colour`."""
    return "#111111" if contrast("#111111", colour) >= contrast("#FFFFFF", colour) else "#FFFFFF"


def _t(sec: float) -> str:
    cs = max(0, round(sec * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _event(layer: int, a: float, b: float, text: str) -> str:
    return f"Dialogue: {layer},{_t(a)},{_t(b)},L,,0,0,0,,{text}"


def _rect(x: float, y: float, w: float, h: float, colour: str, tags: str = "") -> str:
    place = "" if "\\move" in tags else f"\\pos({x:.0f},{y:.0f})"
    return (f"{{\\an7{place}\\bord0\\shad0\\1c{_c(colour)}{tags}\\p1}}m 0 0 l {w:.0f} 0 {w:.0f} {h:.0f} 0 {h:.0f}")


class Pen:
    """Writes one line of text in the look's font, placed by the top of its capitals."""

    def __init__(self, font: str):
        self.font = font

    def at(self, text: str, x: float, top: float, em: float, colour: str, align: int = 8, outline: float = 0,
           shadow: float = 0, tags: str = "", line: str = "#000000") -> str:
        """align: 7 = x is the left edge, 8 = x is the centre."""
        size, y = ass_size(self.font, em), top - self.lead(em)
        place = "" if "\\move" in tags else f"\\pos({x:.0f},{y:.0f})"
        return (f"{{\\an{align}{place}\\fn{family(self.font)}\\fs{size}\\1c{_c(colour)}\\3c{_c(line)}\\4c&H000000&"
                f"\\bord{outline:.0f}\\shad{shadow:.0f}\\q2{tags}}}{text}")

    def lead(self, em: float) -> float:
        """Empty space above the capitals inside an ASS line."""
        _, ascent, capital = _metrics(self.font)
        return (ascent - capital) * em

    def caps(self, em: float) -> float:
        return _metrics(self.font)[2] * em


def head(w: int = W, h: int = H) -> str:
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: L,DejaVu Sans,60,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


# ---------------------------------------------------------------- opening title, labels
HOOK_SECONDS = 2.2


def opening_events(look: dict, text: str) -> list[str]:
    """The hook title of the first 2.2 seconds, one of seven ways. It comes in once and then stands still."""
    text = plain(text).upper()
    if not text:
        return []
    pal, font, kind = PALETTES[look["palette"]], look["font"], look["opening"]
    pen, end = Pen(font), HOOK_SECONDS
    top, accent, dark = 345.0, pal["accent"], on(pal["accent"])
    out: list[str] = []

    def rows(lines: list[str], em: float, gap: float) -> list[tuple[str, float]]:
        return [(x, top + i * (pen.caps(em) + gap)) for i, x in enumerate(lines)]

    if kind == "stack":
        words = text.split()
        lines, em = (words, min(em_for_caps(font, 150), 880 / max(width(x, font, 1.0) for x in words))) \
            if len(words) <= 4 else fit(text, font, 880, 150, 4)
        em = min(em, em_for_caps(font, (620 - 34 * (len(lines) - 1)) / len(lines)))
        for i, (x, y) in enumerate(rows(lines, em, 34)):
            colour = accent if i == len(lines) - 1 else "#FFFFFF"
            out.append(_event(6, i * 0.13, end, pen.at(x, 80, y, em, colour, 7, 9, 4, r"\fad(90,0)")))
        return out
    if kind == "label":
        lines, em = fit(text, font, 820, 104, 3)
        for i, (x, y) in enumerate(rows(lines, em, 62)):
            w, h = width(x, font, em) + 64, pen.caps(em) + 52
            slide = f"\\move({-w:.0f},{y - 26:.0f},60,{y - 26:.0f},{i * 70},{i * 70 + 200})"
            out.append(_event(5, 0, end, _rect(60, y - 26, w, h, accent, slide)))
            ty = y - pen.lead(em)
            slide = f"\\move({32 - w:.0f},{ty:.0f},92,{ty:.0f},{i * 70},{i * 70 + 200})"
            out.append(_event(6, 0, end, pen.at(x, 92, y, em, dark, 7, tags=slide)))
        return out
    if kind == "ribbon":
        lines, em = fit(text, font, 940, 112, 2)
        all_rows = rows(lines, em, 36)
        h = all_rows[-1][1] + pen.caps(em) - top + 100
        out.append(_event(5, 0, end, _rect(0, top - 50, W, h, "#0B0B0B", r"\1a&H26&\fad(120,0)")))
        out += [_event(5, 0, end, _rect(0, y, W, 10, accent, r"\fad(120,0)")) for y in (top - 60, top - 50 + h)]
        return out + [_event(6, 0, end, pen.at(x, W / 2, y, em, "#FFFFFF" if i % 2 == 0 and len(lines) > 1 else accent,
                                               tags=r"\fad(160,0)")) for i, (x, y) in enumerate(all_rows)]
    if kind == "sticker":
        lines, em = fit(text, font, 760, 112, 3)
        all_rows = rows(lines, em, 34)
        w, h = max(width(x, font, em) for x in lines) + 110, all_rows[-1][1] + pen.caps(em) - top + 96
        turn = f"\\org({W // 2},{top + h / 2 - 48:.0f})\\frz{3 if len(text) % 2 else -3}\\fad(110,0)"
        out.append(_event(5, 0, end, _rect(W / 2 - w / 2 + 14, top - 34, w, h, "#000000", r"\1a&H70&" + turn)))
        out.append(_event(5, 0, end, _rect(W / 2 - w / 2, top - 48, w, h, accent, turn)))
        return out + [_event(6, 0, end, pen.at(x, W / 2, y, em, dark, tags=turn)) for x, y in all_rows]
    lines, em = fit(text, font, 900, 138, 3)
    if kind == "typed":                                    # word by word, each at its final place from the start
        n = 0
        for x, y in rows(lines, em, 40):
            left = W / 2 - width(x, font, em) / 2
            for word in x.split():
                out.append(_event(6, n * 0.14, end, pen.at(word, left, y, em, "#FFFFFF" if n % 2 == 0 else accent, 7, 9, 3)))
                left += width(word + " ", font, em)
                n += 1
        return out
    for i, (x, y) in enumerate(rows(lines, em, 40)):
        if kind == "hollow" and i < max(1, len(lines) - 1) and len(lines) > 1:
            tags = r"\1a&HFF&\fad(140,0)"                  # drawn as a coloured contour with a dark one behind it
            out.append(_event(5, 0, end, pen.at(x, W / 2, y, em, accent, 8, 10, 0, tags)))
            out.append(_event(6, 0, end, pen.at(x, W / 2, y, em, accent, 8, 5, 0, tags, line=accent)))
        else:
            out.append(_event(6, 0, end, pen.at(x, W / 2, y, em, accent, 8, 9, 4, r"\fad(140,0)")))
    return out


def label_events(look: dict, tag: tuple[str, str] | None, next_up: str, total: float, header: str = "") -> list[str]:
    """TRUE STORY / illustrative footage (first 4 s), WILD PACT mark (all the time), next story (last seconds)."""
    pal, pen, out = PALETTES[look["palette"]], Pen(look["font"]), []
    name = look["layout"]
    framed = name in ("arch", "header", "card", "polaroid", "bands")          # the top strip is frame, not picture
    ink, mark = (pal["ink"], pal["mark"]) if framed else ("#FFFFFF", pal["accent"])
    edge = 0 if framed else 4
    left, right = (120, W - 120) if name in ("film", "viewfinder", "line") else (64, W - 64)
    small = em_for_caps("poppins", 21)
    out.append(_event(3, 0, total + 1, Pen("poppins").at("WILD PACT", right, 160, small, ink, 9, edge // 2, 0,
                                                         r"\fsp3\alpha&H30&")))
    if tag:
        big, note = (plain(x) for x in tag)
        em = em_for_caps(look["font"], 34)
        out.append(_event(3, 0, 4, pen.at(big.upper(), left, 146, em, mark, 7, edge, 0, r"\fad(150,300)")))
        if note:
            out.append(_event(3, 0, 4, Pen("poppins").at(note, left, 196, em_for_caps("poppins", 20), ink, 7,
                                                         edge * 3 // 4, 0, r"\fad(150,300)")))
    if name == "header" and header:                         # the title stays in the strip above the picture
        lines, em = fit(plain(header).upper(), look["font"], 950, 64, 2)
        step = pen.caps(em) + 24
        y = 320 - (step * len(lines) - 24) / 2
        for i, x in enumerate(lines):
            out.append(_event(3, 0 if look.get("title") == "off" else HOOK_SECONDS, total + 1, pen.at(x, W / 2, y + i * step, em, ink, tags=r"\fad(200,0)")))
    if next_up:
        a, b = max(2.4, total - 2.6), total + 0.2
        lines, em = fit(plain(next_up).upper(), look["font"], 860, 50, 2)
        step, y = pen.caps(em) + 26, 440.0
        out.append(_event(5, a, b, _rect(0, y - 34, W, 104 + step * len(lines), "#0B0B0B", r"\1a&H30&\fad(200,0)")))
        out.append(_event(6, a, b, pen.at("NEXT STORY", W / 2, y, em_for_caps(look["font"], 34), pal["accent"],
                                          tags=r"\fad(200,0)")))
        out += [_event(6, a, b, pen.at(x, W / 2, y + 64 + i * step, em, "#FFFFFF", tags=r"\fad(200,0)"))
                for i, x in enumerate(lines)]
    return out


# ---------------------------------------------------------------- captions
ONE_LINE = ("bar", "tile")                                 # they stand on a strip of fixed size


class Captions:
    """Size, place and colours of the captions. They never move: one top edge, one size, for the whole Short."""

    def __init__(self, look: dict):
        lay, pal = LAYOUTS[look["layout"]], PALETTES[look["palette"]]
        self.style, self.font = look["captions"], look["font"]
        self.x, self.top, self.max_w = lay["cap"]
        self.ground = lay["ground"]
        self.upper = self.style not in ("clean", "reveal")
        self.pen = Pen(self.font)
        self.em = em_for_caps(self.font, 44 if self.style in ONE_LINE else 56)
        self.em = min(self.em, self.max_w / width("ABCDEFGHIJKLMNOP" if self.upper else "abcdefghijklmnop", self.font, 1.0))
        self.step = self.pen.caps(self.em) + (34 if self.upper else 44)
        self.left = self.style == "clean"
        self.text, self.spoken, self.power = "#FFFFFF", pal["accent"], pal["power"]
        if self.style == "bar":
            self.panel = "#111111"
        elif self.style == "tile":
            self.panel = pal["accent"]
            self.text = self.power = on(self.panel)
            self.spoken = self.text
        elif self.ground:
            self.text, self.spoken, self.power = pal["ink"], pal["mark"], pal["ink"]
        # polaroid: the captions stand on the white card, not on the ground
        if self.ground and look["layout"] == "polaroid" and self.style not in ONE_LINE:
            self.text, self.power = "#1B1B1B", "#1B1B1B"
            self.spoken = pal["mark"] if contrast(pal["mark"], PAPER) >= 3 else "#B3261E"
        self.outline = 0 if self.style in ONE_LINE or self.ground else {"clean": 4}.get(self.style, 7)

    def shown(self, word: str) -> str:
        w = plain(word)
        return w.upper() if self.upper else w

    def two_lines(self, words: list[str]) -> int | None:
        """Same promise as render._two_lines, measured in this font: 0 = one line, k = break there, None = too long."""
        shown = [self.shown(w) for w in words]

        def fits(ws: list[str]) -> bool:
            return len(ws) == 1 or width(" ".join(ws), self.font, self.em) <= self.max_w
        if fits(shown):
            return 0
        if self.style in ONE_LINE:
            return None
        cut = min(range(1, len(shown)), key=lambda k: max(width(" ".join(p), self.font, self.em)
                                                          for p in (shown[:k], shown[k:])))
        return cut if fits(shown[:cut]) and fits(shown[cut:]) else None

    def _word(self, raw: str, state: str) -> str:
        """state: past | now | next. Colour (or an underline) only: the letters never move."""
        from src.render import POWER
        w = self.shown(raw)
        core = re.sub(r"[^\w']", "", w)
        colour = self.power if re.search(r"\d", core) or POWER.match(core) else self.text
        if state == "now":
            colour = self.spoken
        tags = f"\\1c{_c(colour)}"
        if self.style == "reveal":
            tags += r"\alpha&H00&" if state != "next" else r"\alpha&H88&"
        if self.style == "underline" and state == "now":
            return f"{{{tags}\\u1}}{w}{{\\u0}}"                    # off again before the space
        return f"{{{tags}}}{w}"

    def events(self, chunk: list[tuple], off: float, end: float) -> list[str]:
        """One caption: `chunk` = (start, end, word) relative to `off`; it stays until `end`."""
        cut = self.two_lines([c[2] for c in chunk]) or 0
        rows = [range(cut), range(cut, len(chunk))] if cut else [range(len(chunk))]
        out = []
        for j, (ws, _, _) in enumerate(chunk):
            until = off + chunk[j + 1][0] if j + 1 < len(chunk) else end
            for r, row in enumerate(rows):
                line = " ".join(self.shown(chunk[k][2]) for k in row)
                full = width(line, self.font, self.em)
                em = self.em * min(1.0, self.max_w / max(1.0, full))      # one endless word: smaller, never cut off
                text = " ".join(self._word(chunk[k][2], "now" if k == j else "past" if k < j else "next") for k in row)
                x = self.x - self.max_w / 2 if self.left else self.x
                out.append(_event(2, off + ws, until, self.pen.at(
                    text, x, self.top + r * self.step, em, self.text, 7 if self.left else 8, self.outline,
                    0 if not self.outline else 3 if self.left else 2)))
        return out

    def strip(self, first: float, last: float) -> list[str]:
        if self.style not in ONE_LINE:
            return []
        h = self.pen.caps(self.em) + 60
        return [_event(1, first, last, _rect(self.x - self.max_w / 2 - 30, self.top - 30, self.max_w + 60, h, self.panel,
                                             r"\1a&H14&"))]


PAPER = "#FBF8F1"


def write_text(look: dict, lines: list, offsets: list[float], out: Path, hook_text: str = "",
               tag: tuple[str, str] | None = None, next_up: str = "") -> None:
    """Everything that is written on the Short, as one ASS file."""
    from src.render import timed_captions
    caps = Captions(look)
    total = offsets[-1] + lines[-1].dur
    events = label_events(look, tag, next_up, total, hook_text) + (
        [] if look.get("title") == "off" else opening_events(look, hook_text))
    groups = timed_captions(lines, offsets, caps.two_lines)
    if groups:
        off, chunk, _ = groups[0]
        events += caps.strip(off + chunk[0][0], groups[-1][2])
    for off, chunk, end in groups:
        events += caps.events(chunk, off, end)
    out.write_text(head() + "\n".join(events) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- scene changes
def change_events(look: dict, cuts: list[float], win: tuple[int, int, int, int] | None = None) -> list[str]:
    """What happens at a cut to the next line. Everything stays inside the picture and hides the cut at its middle."""
    kind, pal = look["change"], PALETTES[look["palette"]]
    x, y, w, h = win or LAYOUTS[look["layout"]]["win"]
    clip, out = f"\\clip({x},{y},{x + w},{y + h})", []
    colour = min(pal["ground"], pal["ink"], key=luminance)          # the dark one: a bright full screen would glare
    for n, t in enumerate(cuts):
        if kind == "cut" or t < 0.4:
            continue
        if kind in ("flash", "dip"):
            white = kind == "flash"
            out.append(_event(0, t - 0.10, t + 0.16, _rect(
                x, y, w, h, "#FFFFFF" if white else "#000000", clip + (r"\1a&H60&" if white else r"\1a&H10&") + r"\fad(100,150)")))
            continue
        a, b, ms = t - 0.17, t + 0.17, 340
        if kind in ("sweep", "slant"):
            lean = 260 if kind == "slant" else 0
            wide = w * 1.5 + lean
            go = (x - wide - lean, x + w + lean) if n % 2 == 0 else (x + w + lean, x - wide - lean)
            shape = f"m {lean} 0 l {wide + lean:.0f} 0 {wide:.0f} {h} 0 {h}"
            for extra, c in ((0, pal["accent"]), (1, colour)):
                shrink = 0 if not extra else 60                    # an accent edge on both sides of the wipe
                out.append(_event(extra, a, b, f"{{\\an7\\move({go[0]:.0f},{y},{go[1]:.0f},{y},0,{ms})\\bord0\\shad0"
                                  f"\\1c{_c(c)}{clip}\\p1}}" + (shape if not extra else
                                  f"m {lean + shrink} 0 l {wide + lean - shrink:.0f} 0 {wide - shrink:.0f} {h} {shrink} {h}")))
        else:
            count = 2 if kind == "shutter" else 6
            part = h / count
            for i in range(count):
                top, size = y + i * part, part + 2
                if kind == "shutter":                              # two halves meet in the middle and open again
                    away = y - part if i == 0 else y + h
                    steps = ((a, t, away, top), (t, b, top, away))
                    out += [_event(0, p, q, _rect(x, top, w, size, colour, f"\\move({x},{u:.0f},{x},{v:.0f},0,170){clip}"))
                            for p, q, u, v in steps]
                else:                                              # slats run in from alternating sides and out again
                    side = -w if (i + n) % 2 else w
                    out += [_event(0, p, q, _rect(x, top, w, size, colour,
                                                  f"\\move({x + u},{top:.0f},{x + v},{top:.0f},0,170){clip}"))
                            for p, q, u, v in ((a, t, side, 0), (t, b, 0, -side))]
    return out


def write_changes(look: dict, cuts: list[float], out: Path) -> bool:
    events = change_events(look, cuts)
    if events:
        out.write_text(head() + "\n".join(events) + "\n", encoding="utf-8")
    return bool(events)


# ---------------------------------------------------------------- the frame around the picture
def _mix(a: str, b: str, k: float) -> tuple[int, int, int]:
    return tuple(round(p + (q - p) * k) for p, q in zip(rgb(a), rgb(b)))  # type: ignore[return-value]


def _paw(d, x: float, y: float, s: float, fill) -> None:
    d.ellipse((x - s * .5, y - s * .1, x + s * .5, y + s * .7), fill=fill)
    for dx, dy in ((-.62, -.18), (-.24, -.52), (.24, -.52), (.62, -.18)):
        d.ellipse((x + s * (dx - .17), y + s * (dy - .22), x + s * (dx + .17), y + s * (dy + .22)), fill=fill)


def _ground(d, pal: dict, pattern: str, w: int = W, h: int = H) -> None:
    import math
    fill = _mix(pal["ground"], pal["ink"], 0.10)
    d.rectangle((0, 0, w, h), fill=rgb(pal["ground"]))
    if pattern == "dots":
        for j, y in enumerate(range(20, h, 54)):
            for x in range(20 + 27 * (j % 2), w, 54):
                d.ellipse((x - 8, y - 8, x + 8, y + 8), fill=fill)
    elif pattern == "stripes":
        for x in range(-h, w, 92):
            d.polygon([(x, h), (x + 38, h), (x + 38 + h, 0), (x + h, 0)], fill=fill)
    elif pattern == "grid":
        for x in range(0, w, 72):
            d.line((x, 0, x, h), fill=fill, width=3)
        for y in range(0, h, 72):
            d.line((0, y, w, y), fill=fill, width=3)
    elif pattern == "paws":
        for j, y in enumerate(range(50, h, 130)):
            for x in range(60 + 85 * (j % 2), w + 60, 170):
                _paw(d, x, y, 44, fill)
    elif pattern == "waves":
        for y in range(0, h + 60, 60):
            d.line([(x, y + 14 * math.sin(x / 48)) for x in range(-10, w + 20, 10)], fill=fill, width=7)
    elif pattern == "rings":
        for r in range(80, 2300, 80):
            d.ellipse((w - r, h * .72 - r, w + r, h * .72 + r), outline=fill, width=7)


def frame(look: dict, out: Path) -> Path | None:
    """The still part of the layout as a transparent PNG laid over the picture (None = nothing to lay over it)."""
    name, pal = look["layout"], PALETTES[look["palette"]]
    if name == "full":
        return None
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(img)
    x, y, w, h = LAYOUTS[name]["win"]
    accent = rgb(pal["accent"])
    if name in ("viewfinder", "line"):
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        if name == "line":
            d.rounded_rectangle((44, 44, W - 45, H - 45), 46, outline=(*accent, 255), width=10)
        else:
            for px, sx in ((60, 1), (W - 61, -1)):
                for py, sy in ((110, 1), (1560, -1)):
                    for box in ((px, py, px + sx * 120, py + sy * 11), (px, py, px + sx * 11, py + sy * 120)):
                        d.rectangle((min(box[0], box[2]), min(box[1], box[3]), max(box[0], box[2]), max(box[1], box[3])),
                                    fill=(*accent, 255))
        img.save(out)
        return out
    _ground(d, pal, look["pattern"])
    hole = Image.new("L", (W * 2, H * 2), 255)                 # drawn twice as large: smooth round corners
    m = ImageDraw.Draw(hole)
    box = (x * 2, y * 2, (x + w) * 2 - 1, (y + h) * 2 - 1)
    if name == "card":
        d.rounded_rectangle((x + 20, y + 20, x + w + 20, y + h + 20), 44, fill=rgb(pal["mark"]))
        m.rounded_rectangle(box, 88, fill=0)
    elif name == "arch":
        r = w                                                  # half the width, at double size
        d.rounded_rectangle((x - 14, y - 14, x + w + 13, y + h + 13), w // 2 + 14, fill=rgb(pal["mark"]),
                            corners=(True, True, False, False))
        m.rounded_rectangle(box, r, fill=0, corners=(True, True, False, False))
    elif name == "polaroid":
        d.rectangle((x - 40 + 14, y - 40 + 18, x + w + 40 + 14, 1500 + 18), fill=_mix(pal["ground"], "#000000", 0.35))
        d.rectangle((x - 40, y - 40, x + w + 40, 1500), fill=rgb(PAPER))
        m.rectangle(box, fill=0)
    elif name == "film":
        for py in range(18, H, 96):
            for px in (24, W - 24 - 42):
                d.rounded_rectangle((px, py, px + 42, py + 56), 10, fill=_mix(pal["ground"], pal["ink"], 0.82))
        m.rectangle(box, fill=0)
    else:                                                      # header, footer, bands: a coloured edge on the picture
        edge = rgb(pal["mark"])
        if y:
            d.rectangle((0, y - 12, W, y), fill=edge)
        if y + h < H:
            d.rectangle((0, y + h, W, y + h + 12), fill=edge)
        m.rectangle(box, fill=0)
    img.putalpha(hole.resize((W, H), Image.LANCZOS))
    img.save(out)
    return out
