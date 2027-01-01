"""Text that is more than one glyph after the other: Arabic letters joined, right-to-left words from right to left, and,
where typeport is installed (it asks the system's own engine: DirectWrite, or HarfBuzz on Linux), the scripts whose letters
join, stack and change places: Hindi, Bengali, Tamil, Thai, Khmer, Burmese and others."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from functools import cache
from types import ModuleType

from ..metafile.shape import MIRRORED, display_order, levels
from ..metafile.shape import shape as join
from .ttf import Font

RTL = re.compile("[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufefc]")
# whatever may need this module; other text never pays for it
NEEDS = re.compile("[\u0590-\u109f\u1780-\u17ff\u1900-\u1cff\u200c-\u200f\ua800-\uabff\ufb1d-\ufdff\ufe70-\ufefc]")
JOINERS = "\u200c\u200d"  # keep letters apart, or join them; drawn as nothing
_WINDOWS = "C:/Windows/Fonts/"
# the fonts of Windows that have a script the bundled fonts lack
_FONTS = [
    (0x0590, 0x06FF, ("segoeui.ttf", "arial.ttf")), (0x0750, 0x077F, ("segoeui.ttf", "arial.ttf")),
    (0x08A0, 0x08FF, ("segoeui.ttf", "arial.ttf")), (0xFB1D, 0xFEFC, ("segoeui.ttf", "arial.ttf")),
    (0x07C0, 0x07FF, ("ebrima.ttf",)), (0x0900, 0x0DFF, ("Nirmala.ttc", "Nirmala.ttf")), (0x1C50, 0x1C7F, ("Nirmala.ttc", "Nirmala.ttf")),
    (0x0E00, 0x0EFF, ("LeelawUI.ttf",)), (0x1780, 0x17FF, ("LeelawUI.ttf",)), (0x19E0, 0x19FF, ("LeelawUI.ttf",)),
    (0x0F00, 0x0FFF, ("himalaya.ttf",)), (0x1000, 0x109F, ("mmrtext.ttf",)), (0xAA60, 0xAA7F, ("mmrtext.ttf",)),
    (0x1200, 0x139F, ("ebrima.ttf",)), (0x13A0, 0x167F, ("gadugi.ttf",)), (0x1800, 0x18AF, ("monbaiti.ttf",)),
]
_NOTO = ("/usr/share/fonts/truetype/noto/", "/usr/share/fonts/noto/", "/usr/share/fonts/google-noto/")


@cache
def _typeport() -> ModuleType | None:
    try:
        import typeport
    except (ImportError, OSError):
        return None
    return typeport if hasattr(typeport, "line_breaks") else None


def fonts_for(ch: str) -> list[str]:
    """The files of the system's fonts most likely to have a character of a script of its own."""
    o = ord(ch)
    if o < 0x0590 or not (NEEDS.match(ch) or ch.isalpha()):
        return []
    found = [_WINDOWS + name for lo, hi, names in _FONTS if lo <= o <= hi for name in names]
    script = unicodedata.name(ch, "").partition(" ")[0].title()
    return found + [f"{folder}NotoSans{script}-Regular.ttf" for folder in _NOTO] if script else found


@dataclass
class Word:
    """A word's glyphs from left to right, in the font's units."""

    glyphs: list[int]
    chars: list[str]  # what each glyph stands for by itself, for a reader that goes glyph by glyph
    width: int
    places: list[tuple[int, int, int]] | None = None  # (advance, right, up) of each, when the glyphs have places of their own
    syllables: list[str] | None = None  # the text it can be cut between


def rtl(texts, declared: str = "") -> bool:
    """Whether a paragraph reads from the right: as it says, else as its first letter does."""
    if declared:
        return declared == "rtl"
    texts = list(texts)
    if not any(map(RTL.search, texts)):
        return False
    for text in texts:
        for ch in text:
            kind = unicodedata.bidirectional(ch)
            if kind in ("L", "R", "AL"):
                return kind != "L"
    return False


def letters(text: str) -> list[str]:
    """The characters of a word that a line may end between: a mark stays with the letter before it."""
    if text.isascii():
        return list(text)
    out: list[str] = []
    for ch in text:
        if out and (ch in JOINERS or unicodedata.category(ch)[0] == "M"):
            out[-1] += ch
        else:
            out.append(ch)
    return out


def split(font: Font, text: str) -> list[tuple[str, Word | None, bool]]:
    """A word in one font as pieces: (text, its glyphs or None where each character is its glyph, whether a line may end
    after it)."""
    engine = _typeport()
    runs: list[list[str]] = []  # [kind, text]
    for ch in text:
        way = unicodedata.bidirectional(ch)
        kind = "rtl" if way in ("R", "AL") else "shaped" if engine is not None and engine.is_complex(ch) else ""
        if runs and runs[-1][0] and (ch in JOINERS or way == "NSM"):
            kind = runs[-1][0]
        if runs and runs[-1][0] == kind:
            runs[-1][1] += ch
        else:
            runs.append([kind, ch])
    out: list[tuple[str, Word | None, bool]] = []
    for kind, part in runs:
        if kind == "rtl":
            out.append((part, joined(font, part), False))
        elif kind == "shaped" and engine is not None:
            start = 0
            ends = engine.line_breaks(part, words=True) if any(map(engine.is_unspaced, part)) else b""
            for k in [*(i for i, end in enumerate(ends[:-1], 1) if end), len(part)]:
                out.append((part[start:k], shaped(font, part[start:k]), k < len(part)))
                start = k
        else:
            part = "".join(ch for ch in part if ch not in JOINERS and ch not in "\u200e\u200f") if not part.isascii() else part
            if part:
                out.append((part, None, False))
    return out


def joined(font: Font, text: str) -> Word:
    """A right-to-left word with its Arabic letters joined, each letter in the font's glyph for the form it takes there."""
    forms, _advances, said = join(text, [0.0] * len(text))
    glyphs, chars = [], []
    for form, letter in zip(reversed(forms), reversed(said), strict=True):
        if form in "\u200e\u200f" or unicodedata.bidirectional(form) == "BN":
            continue
        if font.has(form):
            if len(letter) == 2 and font.has(" "):  # lam-alef: the alef is its left half
                glyphs += font.halves(font.glyph(form), font.glyph(" "))
                chars += [letter[1], letter[0]]
            else:
                glyphs.append(font.glyph(form))
                chars.append(letter)
        else:  # a font without the joined forms: the letters by themselves
            for ch in reversed(letter or form):
                glyphs.append(font.glyph(ch))
                chars.append(ch)
    return Word(glyphs, chars, sum(map(font.advance, glyphs)))


def shaped(font: Font, text: str) -> Word | None:
    """A word as the system's shaping engine sets it; None when it can't."""
    if text in font.words:
        return font.words[text]
    engine = _typeport()
    word = None
    if engine is not None:
        try:
            if font.shaper is None:
                font.shaper = engine.Font(data=font.data)
            got = font.shaper.shape_script(text)
        except engine.TypeportError:
            got = None
        if got:
            starts = sorted({g[4] for g in got})
            syllables = [text[a:b] for a, b in zip(starts, [*starts[1:], len(text)], strict=True)]
            own = {font.glyph(ch): ch for ch in text}
            whole = dict(zip(starts, syllables, strict=True))
            clusters = [g[4] for g in got]
            chars = [own.get(g[0]) or (whole[g[4]] if clusters.count(g[4]) == 1 else "") for g in got]
            word = Word([g[0] for g in got], chars, sum(g[1] for g in got), [(g[1], g[2], g[3]) for g in got], syllables)
    if len(font.words) < 50_000:
        font.words[text] = word
    return word


def arrange(pieces: list[str | None], whole: list[bool], base: bool) -> list[tuple[int, str, bool]]:
    """A line's pieces from left to right: (which piece, the text of it that stands there, whether that is all of it as it
    was). Of a piece that isn't `whole` (a word drawn letter by letter) parts may come at different places, and what reads
    from the right is turned round, its brackets mirrored. None: a picture."""
    chars: list[str] = []
    owner: list[int] = []
    for k, text in enumerate(pieces):
        for ch in ["\ufffc" if text is None else text[:1]] if whole[k] or not text else text:
            chars.append(ch)
            owner.append(k)
    line = levels(chars, base)
    out: list[tuple[int, str, bool]] = []
    last = None
    for i in display_order(line):
        k = owner[i]
        if whole[k] or not pieces[k]:
            out.append((k, pieces[k] or "", True))
            last = None
            continue
        step = -1 if line[i] % 2 else 1
        ch = MIRRORED.get(chars[i], chars[i]) if step < 0 else chars[i]
        if last is not None and last[0] == k and last[1] + step == i:
            out[-1] = (k, out[-1][1] + ch, False)
        else:
            out.append((k, ch, False))
        last = (k, i)
    return [(k, text, all_ or text == pieces[k]) for k, text, all_ in out]
