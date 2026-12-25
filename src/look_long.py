"""A template of its own for every long video (16:9), like src/look.py does for the Shorts.

Layout, colours, font, captions, chapter titles, change between chapters, picture grade, frame pattern, sounds, lead
instrument, shot length and thumbnail. What the last long videos used rests, and no combination comes twice. The looks
are remembered in data/used_topics.json, apart from those of the Shorts.
"""
from __future__ import annotations

import random
from pathlib import Path

from src.look import (GRADES, LEADS, PALETTES, PAPER, PATTERNS, SERIOUS, SOUNDS, Pen, _event, _ground, _mix, _rect,
                      change_events, contrast, em_for_caps, fit, head, history, least_recent, on, plain, rgb, width)

W, H = 1920, 1080

# win = where the picture is (x, y, w, h; always wider than tall) / cap = captions: centre x, top y, widest line
# ground = they stand on the frame / card = left edge, top and width of the chapter titles
LAYOUTS = {
    "full": dict(win=(0, 0, 1920, 1080), cap=(960, 960, 1500), ground=False, card=(110, 200, 1100)),
    "corners": dict(win=(0, 0, 1920, 1080), cap=(960, 930, 1500), ground=False, card=(150, 220, 1100)),
    "line": dict(win=(0, 0, 1920, 1080), cap=(960, 930, 1500), ground=False, card=(150, 220, 1100)),
    "film": dict(win=(0, 84, 1920, 912), cap=(960, 890, 1500), ground=False, card=(110, 230, 1100)),
    "header": dict(win=(0, 130, 1920, 950), cap=(960, 960, 1500), ground=False, card=(110, 280, 1100)),
    "inset": dict(win=(60, 40, 1800, 900), cap=(960, 984, 1700), ground=True, card=(150, 200, 1100)),
    "lower": dict(win=(0, 0, 1920, 930), cap=(960, 984, 1700), ground=True, card=(110, 200, 1100)),
    "print": dict(win=(200, 64, 1520, 844), cap=(960, 972, 1560), ground=True, card=(270, 200, 1000)),
    "side": dict(win=(480, 0, 1440, 1080), cap=(1200, 960, 1260), ground=False, card=(560, 220, 1000)),
}
CAPTIONS = ("outline", "strip", "tile", "capitals", "soft")
CARDS = ("plate", "centre", "ribbon", "numeral", "sticker", "rule")
CHANGES = ("flash", "dip", "sweep", "slant", "shutter", "blinds")
PACES = (1.0, 1.1, 1.2)                                   # never shorter: the plan has clips for 5-second shots
THUMBS = ("bottom", "ribbon", "sticker", "left", "frame")
AXES: dict[str, tuple] = {
    "layout": tuple(LAYOUTS), "palette": tuple(PALETTES), "font": SERIOUS, "captions": CAPTIONS, "card": CARDS,
    "change": CHANGES, "grade": tuple(GRADES), "pattern": PATTERNS, "sound": SOUNDS, "lead": LEADS, "pace": PACES,
    "thumb": THUMBS,
}
CARD_SECONDS = 3.2


def pick(script: dict, past: list[dict] | None = None) -> dict:
    """The look of this long video; the same script with the same history always gets the same one."""
    if isinstance(script.get("look"), dict):
        return script["look"]
    past = history("long") if past is None else past
    rnd = random.Random(f"{script.get('slug')}|long|{len(past)}")
    used = {tuple(p.get(a) for a in AXES) for p in past}
    faces = {(p.get("layout"), p.get("palette"), p.get("card")) for p in past}
    look: dict = {}
    for attempt in range(400):
        look = {a: least_recent(v, [p.get(a) for p in past] if attempt < 200 else [], rnd) for a, v in AXES.items()}
        if tuple(look[a] for a in AXES) not in used and (look["layout"], look["palette"], look["card"]) not in faces:
            break
    return look


def describe(look: dict) -> str:
    return ", ".join(f"{a} {look[a]}" for a in AXES)


# ---------------------------------------------------------------- text
class Captions:
    """One line at a time, always at the same height and the same size."""

    def __init__(self, look: dict):
        lay, pal = LAYOUTS[look["layout"]], PALETTES[look["palette"]]
        self.style, self.font, self.pen = look["captions"], look["font"], Pen(look["font"])
        self.x, self.top, self.max_w = lay["cap"]
        self.em = em_for_caps(self.font, 40 if self.style == "capitals" else 44)
        self.text, self.panel, self.outline = "#FFFFFF", "", 5
        if self.style == "strip":
            self.panel, self.outline = "#111111", 0
        elif self.style == "tile":
            self.panel, self.outline = pal["accent"], 0
            self.text = on(self.panel)
        elif lay["ground"]:
            self.text, self.outline = pal["ink"], 0
        elif self.style == "soft":
            self.outline = 3

    def shown(self, word: str) -> str:
        w = plain(word)
        return w.upper() if self.style == "capitals" else w

    def two_lines(self, words: list[str]) -> int | None:
        """For render.timed_captions: 0 = fits on the one line, None = too long. About nine words at most."""
        line = " ".join(self.shown(w) for w in words)
        return 0 if len(words) == 1 or (len(words) <= 9 and width(line, self.font, self.em) <= self.max_w) else None

    def events(self, chunk: list[tuple], off: float, end: float) -> list[str]:
        line, start = " ".join(self.shown(c[2]) for c in chunk), off + chunk[0][0]
        wide = width(line, self.font, self.em)
        em = self.em * min(1.0, self.max_w / max(1.0, wide))
        out = []
        if self.panel:
            w = min(wide, self.max_w) + 60
            out.append(_event(1, start, end, _rect(self.x - w / 2, self.top - 24, w, self.pen.caps(self.em) + 48, self.panel,
                                                   r"\1a&H14&")))
        return out + [_event(2, start, end, self.pen.at(line, self.x, self.top, em, self.text, 8, self.outline,
                                                        2 if self.outline else 0))]


def card_events(look: dict, start: float, title: str, number: int, count: int) -> list[str]:
    """The title of a chapter for its first seconds, one of six ways. It comes in once and then stands still."""
    pal, font, kind = PALETTES[look["palette"]], look["font"], look["card"]
    pen, end, accent = Pen(font), start + CARD_SECONDS, pal["accent"]
    left, top, room = LAYOUTS[look["layout"]]["card"]
    x0, _, pw, _ = LAYOUTS[look["layout"]]["win"]
    mid, dark, title = x0 + pw / 2, on(accent), plain(title).upper()
    small, step = em_for_caps(font, 34), f"{number} / {count}"
    fade, out = r"\fad(200,200)", []

    def rows(lines: list[str], em: float, y: float, gap: float = 34) -> list[tuple[str, float]]:
        return [(x, y + i * (pen.caps(em) + gap)) for i, x in enumerate(lines)]

    if kind == "plate":
        lines, em = fit(title, font, room - 100, 78, 2)
        placed = rows(lines, em, top + 110)
        w = max(width(x, font, em) for x in lines) + 100
        h = placed[-1][1] + pen.caps(em) - top + 50
        out.append(_event(3, start, end, _rect(left, top, w, h, accent, fade)))
        out.append(_event(4, start, end, pen.at(step, left + 50, top + 44, small, dark, 7, tags=fade)))
        return out + [_event(4, start, end, pen.at(x, left + 50, y, em, dark, 7, tags=fade)) for x, y in placed]
    if kind == "ribbon":
        lines, em = fit(title, font, pw - 300, 84, 1)
        h = pen.caps(em) + 170
        out.append(_event(3, start, end, _rect(x0, 400, pw, h, "#0B0B0B", r"\1a&H26&" + fade)))
        out += [_event(3, start, end, _rect(x0, y, pw, 8, accent, fade)) for y in (392, 400 + h)]
        out.append(_event(4, start, end, pen.at(step, mid, 436, small, accent, tags=fade)))
        return out + [_event(4, start, end, pen.at(lines[0], mid, 510, em, "#FFFFFF", tags=fade))]
    if kind == "numeral":                                  # a very large number, the title beside it
        big = em_for_caps(font, 260)
        shift = width(str(number), font, big) + 60
        lines, em = fit(title, font, max(420, room - shift), 80, 3)
        out.append(_event(3, start, end, pen.at(str(number), left, top, big, accent, 7, 9, 4, fade)))
        return out + [_event(4, start, end, pen.at(x, left + shift, y, em, "#FFFFFF", 7, 7, 3, fade))
                      for x, y in rows(lines, em, top + 8)]
    if kind == "sticker":
        lines, em = fit(title, font, min(1000, pw - 400), 84, 2)
        placed = rows(lines, em, 400)
        w, h = max(width(x, font, em) for x in lines) + 130, placed[-1][1] + pen.caps(em) - 400 + 110
        turn = f"\\org({mid:.0f},{400 + h / 2 - 55:.0f})\\frz{2 if number % 2 else -2}" + fade
        out.append(_event(3, start, end, _rect(mid - w / 2 + 14, 359, w, h, "#000000", r"\1a&H70&" + turn)))
        out.append(_event(3, start, end, _rect(mid - w / 2, 345, w, h, accent, turn)))
        return out + [_event(4, start, end, pen.at(x, mid, y, em, dark, tags=turn)) for x, y in placed]
    if kind == "rule":                                     # a bar on the left, the text beside it
        lines, em = fit(title, font, room - 60, 84, 2)
        placed = rows(lines, em, top + 80)
        out.append(_event(3, start, end, _rect(left, top - 10, 14, placed[-1][1] + pen.caps(em) - top + 20, accent, fade)))
        out.append(_event(4, start, end, pen.at(step, left + 50, top, small, accent, 7, 5, 2, fade)))
        return out + [_event(4, start, end, pen.at(x, left + 50, y, em, "#FFFFFF", 7, 7, 3, fade)) for x, y in placed]
    lines, em = fit(title, font, pw - 320, 96, 2)
    placed = rows(lines, em, 440)
    out.append(_event(4, start, end, pen.at(step, mid, 360, small, accent, 8, 5, 2, fade)))
    return out + [_event(4, start, end, pen.at(x, mid, y, em, accent if i else "#FFFFFF", 8, 8, 4, fade))
                  for i, (x, y) in enumerate(placed)]


def label_events(look: dict, tag: tuple[str, str] | None, chapters: list[tuple[float, str]], total: float) -> list[str]:
    """The honest label (first 6 s), the WILD PACT mark, and the running chapter title where the layout has room for it."""
    pal, name, pen, out = PALETTES[look["palette"]], look["layout"], Pen(look["font"]), []
    framed = name in ("header", "side")
    ink, mark, edge = (pal["ink"], pal["mark"], 0) if framed else ("#FFFFFF", pal["accent"], 4)
    left, top = {"side": (44, 60), "header": (60, 34), "film": (60, 116), "inset": (110, 84), "print": (246, 110),
                 "corners": (110, 96), "line": (100, 90)}.get(name, (60, 50))
    right, wtop = {"header": (W - 60, 52), "film": (W - 60, 116), "inset": (W - 110, 84), "print": (W - 246, 110),
                   "corners": (W - 110, 96), "line": (W - 100, 90)}.get(name, (W - 60, 50))
    tiny = em_for_caps("poppins", 18)
    where = dict(x=44, top=H - 70, align=7) if name == "side" else dict(x=right, top=wtop, align=9)
    out.append(_event(5, 0, total + 2, Pen("poppins").at("WILD PACT", where["x"], where["top"], tiny, ink, where["align"], edge // 2,
                                                         0, r"\fsp3\alpha&H30&")))
    if tag:
        big, note = (plain(x) for x in tag)
        out.append(_event(5, 0, 6, pen.at(big.upper(), left, top, em_for_caps(look["font"], 32), mark, 7, edge, 0, r"\fad(150,300)")))
        if note:
            out.append(_event(5, 0, 6, Pen("poppins").at(note, left, top + 50, tiny, ink, 7, edge * 3 // 4, 0,
                                                         r"\fad(150,300)")))
    ends = [t for t, _ in chapters[1:]] + [total + 2]
    for n, ((t, title), end) in enumerate(zip(chapters, ends), 1) if framed else ():
        t = max(t + CARD_SECONDS, 6.3 if tag else 0)      # after the large chapter title, not twice at once
        if t >= end:
            continue
        text = plain(title).upper()
        if name == "header":
            lines, em = fit(f"{n}. {text}", look["font"], 1500, 44, 1)
            out.append(_event(5, t, end, pen.at(lines[0], 60, 61 - pen.caps(em) / 2, em, ink, 7, tags=r"\fad(200,0)")))
        else:
            big = em_for_caps(look["font"], 150)
            out.append(_event(5, t, end, pen.at(str(n), 44, 330, big, mark, 7, tags=r"\fad(200,0)")))
            lines, em = fit(text, look["font"], 390, 50, 5)
            out += [_event(5, t, end, pen.at(x, 44, 540 + i * (pen.caps(em) + 28), em, ink, 7, tags=r"\fad(200,0)"))
                    for i, x in enumerate(lines)]
    return out


def write_text(look: dict, lines: list, offsets: list[float], out: Path, tag: tuple[str, str] | None = None,
               chapters: list[tuple[float, str]] | None = None) -> None:
    from src.render import timed_captions
    caps, chapters, total = Captions(look), chapters or [], offsets[-1] + lines[-1].dur
    events = label_events(look, tag, chapters, total)
    for n, (t, title) in enumerate(chapters, 1):
        events += card_events(look, t, title, n, len(chapters))
    for off, chunk, end in timed_captions(lines, offsets, caps.two_lines):
        events += caps.events(chunk, off, end)
    out.write_text(head(W, H) + "\n".join(events) + "\n", encoding="utf-8")


def write_changes(look: dict, cuts: list[float], out: Path) -> bool:
    events = change_events(look, cuts, LAYOUTS[look["layout"]]["win"])
    if events:
        out.write_text(head(W, H) + "\n".join(events) + "\n", encoding="utf-8")
    return bool(events)


# ---------------------------------------------------------------- frame and thumbnail
def frame(look: dict, out: Path) -> Path | None:
    """The still part of the layout as a transparent PNG (None = the picture fills the screen)."""
    name, pal = look["layout"], PALETTES[look["palette"]]
    if name == "full":
        return None
    from PIL import Image, ImageDraw
    x, y, w, h = LAYOUTS[name]["win"]
    if name in ("line", "corners"):
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d, c = ImageDraw.Draw(img), (*rgb(pal["accent"]), 255)
        if name == "line":
            d.rounded_rectangle((40, 40, W - 41, H - 41), 30, outline=c, width=7)
        else:
            for px, sx in ((56, 1), (W - 57, -1)):
                for py, sy in ((50, 1), (H - 51, -1)):
                    for qx, qy in ((px + sx * 130, py + sy * 9), (px + sx * 9, py + sy * 130)):
                        d.rectangle((min(px, qx), min(py, qy), max(px, qx), max(py, qy)), fill=c)
        img.save(out)
        return out
    img = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(img)
    _ground(d, pal, look["pattern"], W, H)
    hole = Image.new("L", (W * 2, H * 2), 255)
    m, box, edge = ImageDraw.Draw(hole), (x * 2, y * 2, (x + w) * 2 - 1, (y + h) * 2 - 1), rgb(pal["mark"])
    if name == "inset":
        d.rounded_rectangle((x - 8, y - 8, x + w + 7, y + h + 7), 40, fill=edge)
        m.rounded_rectangle(box, 64, fill=0)
    elif name == "print":
        d.rectangle((x - 34 + 12, y - 34 + 14, x + w + 34 + 12, y + h + 34 + 14), fill=_mix(pal["ground"], "#000000", 0.35))
        d.rectangle((x - 34, y - 34, x + w + 34, y + h + 34), fill=rgb(PAPER))
        m.rectangle(box, fill=0)
    else:
        if name == "film":
            for px in range(20, W, 80):
                for py in (22, H - 62):
                    d.rounded_rectangle((px, py, px + 46, py + 40), 8, fill=_mix(pal["ground"], pal["ink"], 0.82))
        elif name == "side":
            d.rectangle((x - 10, 0, x, H), fill=edge)
        elif name == "header":
            d.rectangle((0, y - 10, W, y), fill=edge)
        else:
            d.rectangle((0, y + h, W, y + h + 10), fill=edge)
        m.rectangle(box, fill=0)
    img.putalpha(hole.resize((W, H), Image.LANCZOS))
    img.save(out)
    return out


def thumbnail(look: dict, picture, text: str):
    """The thumbnail's words on `picture` (a 1280x720 PIL image), in this video's font and colours, one of five ways."""
    from PIL import Image, ImageDraw, ImageFont
    from src.look import FONTS
    w, h = picture.size
    pal, font, kind = PALETTES[look["palette"]], look["font"], look["thumb"]
    accent, words = pal["accent"], plain(text).upper()
    if not words:
        return picture
    pen = Pen(font)
    room, caps, most = {"left": (560, 120, 4), "ribbon": (w - 120, 120, 1), "sticker": (900, 120, 2)}.get(
        kind, (w - 140, 135, 2))
    lines, em = fit(words, font, room, caps, most)
    f, step = ImageFont.truetype(str(FONTS / f"{font}.ttf"), int(em)), pen.caps(em) + 34
    tall = step * len(lines) - 34

    def put(d, x: float, top: float, fill, stroke: int = 12, anchor: str = "m") -> None:
        for i, line in enumerate(lines):
            d.text((x, top + i * step + pen.caps(em)), line, font=f, fill=fill, anchor=f"{anchor}s", stroke_width=stroke,
                   stroke_fill="#000000")
    d = ImageDraw.Draw(picture)
    if kind == "left":
        shade = Image.linear_gradient("L").rotate(-90).resize((w * 6 // 10, h)).point(lambda v: v * 200 // 255)
        picture.paste("#000000", (0, 0), shade)
        put(d, 60, (h - tall) / 2, accent, 6, "l")
    elif kind == "ribbon":
        d.rectangle((0, h - tall - 150, w, h - 50), fill=accent)
        put(d, w / 2, h - tall - 100, on(accent), 0)
    elif kind == "sticker":
        wide = max(width(x, font, em) for x in lines) + 90
        layer = Image.new("RGBA", (int(wide) + 60, int(tall) + 150), (0, 0, 0, 0))
        ld = ImageDraw.Draw(layer)
        ld.rectangle((26, 40, 26 + wide, 40 + tall + 80), fill="#000000")
        ld.rectangle((12, 26, 12 + wide, 26 + tall + 80), fill=accent)
        put(ld, 12 + wide / 2, 66, on(accent), 0)
        layer = layer.rotate(3, expand=True, resample=Image.BICUBIC)
        picture.paste(layer, ((w - layer.width) // 2, h - layer.height - 24), layer)
    elif kind == "frame":
        d.rectangle((0, 0, w - 1, h - 1), outline=accent, width=22)
        put(d, w / 2, h - tall - 80, "#FFFFFF")
    else:
        put(d, w / 2, h - tall - 60, accent)
    return picture
