"""The fonts a metafile names, found among the system's TrueType fonts the way Windows finds them: the Fonts
registry key (face, Bold, Italic), FontSubstitutes, and for characters the font lacks, its FontLink\\SystemLink list
and then fonts that cover the script. On other systems the font folders are read for their family names. Text is
embedded as a TrueType subset (CIDFontType2, Identity-H, CID = glyph id) with a ToUnicode map, so it stays text."""

from __future__ import annotations

import hashlib
import os
import struct
from pathlib import Path

from ..errors import BookportError
from ..pdf import textlayer, ttf
from ..pdf.objects import Name, Ref

WINDIR = Path(os.environ.get("WINDIR", "C:/Windows"))
FONT_DIRS = [WINDIR / "Fonts", Path(os.environ.get("LOCALAPPDATA", "~")).expanduser() / "Microsoft/Windows/Fonts",
             Path("/usr/share/fonts"), Path("/usr/local/share/fonts"), Path("~/.fonts").expanduser(),
             Path("/Library/Fonts"), Path("/System/Library/Fonts"), Path("/System/Library/Fonts/Supplemental")]
SUBSTITUTES = {"helvetica": "Arial", "helv": "Arial", "ms sans serif": "Microsoft Sans Serif",
               "ms shell dlg": "Microsoft Sans Serif", "ms shell dlg 2": "Tahoma", "times": "Times New Roman",
               "tms rmn": "Times New Roman", "ms serif": "Times New Roman", "courier": "Courier New",
               "system": "Arial", "": "Arial", "arial unicode ms": "Arial",
               "liberation sans": "Arial", "liberation serif": "Times New Roman", "liberation mono": "Courier New",
               "dejavu sans": "Verdana", "opensymbol": "Segoe UI Symbol", "symbolmt": "Symbol"}
# a script's characters when the font and its links lack them (Windows' own fallback fonts for the script)
SCRIPT_FALLBACKS = {
    "cjk": ["Microsoft YaHei", "SimSun", "MS Gothic", "Malgun Gothic", "PMingLiU", "Noto Sans CJK SC", "Droid Sans Fallback"],
    "arabic": ["Arial", "Tahoma", "Times New Roman", "Segoe UI", "Noto Naskh Arabic", "DejaVu Sans"],
    "hebrew": ["Arial", "Tahoma", "Times New Roman", "Segoe UI", "DejaVu Sans"],
    "other": ["Segoe UI", "Arial", "Segoe UI Symbol", "Segoe UI Emoji", "Tahoma", "DejaVu Sans", "Noto Sans"],
}
STYLE_SUFFIXES = [(" bold italic", (True, True)), (" bold oblique", (True, True)), (" bold", (True, False)),
                  (" italic", (False, True)), (" oblique", (False, True)), (" regular", (False, False))]


def script_of(ch: str) -> str:
    o = ord(ch)
    if 0x0600 <= o <= 0x06FF or 0x0750 <= o <= 0x077F or 0xFB50 <= o <= 0xFDFF or 0xFE70 <= o <= 0xFEFF:
        return "arabic"
    if 0x0590 <= o <= 0x05FF:
        return "hebrew"
    if 0x2E80 <= o <= 0x9FFF or 0xAC00 <= o <= 0xD7AF or 0xF900 <= o <= 0xFAFF or 0xFF00 <= o <= 0xFFEF \
            or 0x20000 <= o <= 0x2FFFF:
        return "cjk"
    return "other"


class Library:
    """Every TrueType family the system has: name -> {(bold, italic): (path, index)}; and the font link lists."""

    def __init__(self):
        self.families: dict[str, dict[tuple[bool, bool], tuple[Path, int]]] = {}
        self.links: dict[str, list[str]] = {}
        self.subst: dict[str, str] = dict(SUBSTITUTES)
        self._loaded: dict[tuple[str, int], ttf.Font | None] = {}
        if os.name == "nt":
            self._registry()
        if not self.families:
            self._scan()

    def _add(self, family: str, style: tuple[bool, bool], path: Path, index: int) -> None:
        fam = self.families.setdefault(family.strip().lower(), {})
        fam.setdefault(style, (path, index))

    def _registry(self) -> None:
        import winreg
        base = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"
        for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                key = winreg.OpenKey(root, base + r"\Fonts")
            except OSError:
                continue
            i = 0
            while True:
                try:
                    name, value, _t = winreg.EnumValue(key, i)
                except OSError:
                    break
                i += 1
                if not isinstance(value, str) or not value.lower().endswith((".ttf", ".ttc", ".otf")):
                    continue
                path = Path(value) if os.path.isabs(value) else WINDIR / "Fonts" / value
                label = name.replace("(TrueType)", "").replace("(OpenType)", "").strip()
                for index, face in enumerate(label.split(" & ")):
                    face = face.strip()
                    low = face.lower()
                    style = (False, False)
                    for suffix, st in STYLE_SUFFIXES:
                        if low.endswith(suffix):
                            face, style = face[:-len(suffix)], st
                            break
                    self._add(face, style, path, index)
        try:
            key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base + r"\FontSubstitutes")
            i = 0
            while True:
                try:
                    name, value, _t = winreg.EnumValue(key, i)
                except OSError:
                    break
                i += 1
                if isinstance(value, str):
                    self.subst.setdefault(name.split(",")[0].strip().lower(), value.split(",")[0].strip())
        except OSError:
            pass
        try:
            key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base + r"\FontLink\SystemLink")
            i = 0
            while True:
                try:
                    name, value, _t = winreg.EnumValue(key, i)
                except OSError:
                    break
                i += 1
                if isinstance(value, list):
                    self.links[name.lower()] = [v.split(",")[1].strip() for v in value if "," in v]
        except OSError:
            pass

    def _scan(self) -> None:
        for d in FONT_DIRS:
            if not d.is_dir():
                continue
            for path in d.rglob("*"):
                if path.suffix.lower() not in (".ttf", ".ttc"):
                    continue
                try:
                    data = path.read_bytes()
                except OSError:
                    continue
                count = struct.unpack(">I", data[8:12])[0] if data[:4] == b"ttcf" else 1
                for index in range(min(count, 8)):
                    try:
                        fam, sub = _family_names(data, index)
                    except (struct.error, IndexError, ValueError):
                        continue
                    if fam:
                        low = sub.lower()
                        self._add(fam, ("bold" in low, "italic" in low or "oblique" in low), path, index)

    def font(self, path: Path, index: int) -> ttf.Font | None:
        key = (str(path), index)
        if key not in self._loaded:
            try:
                f = ttf.load(path.read_bytes(), index)
                self._loaded[key] = f if f.embeddable else None
            except (BookportError, OSError, struct.error, IndexError, ValueError, KeyError):
                self._loaded[key] = None
        return self._loaded[key]

    def find(self, face: str, bold: bool, italic: bool) -> tuple[ttf.Font | None, bool, bool]:
        """(font, bold made by drawing, italic made by slanting) for a face; None when the system lacks it."""
        name = face.strip().lower()
        seen = set()
        while name not in self.families and name in self.subst and name not in seen:
            seen.add(name)
            name = self.subst[name].lower()
        fam = self.families.get(name)
        if not fam:
            return None, False, False
        for want, fake_b, fake_i in (((bold, italic), False, False), ((bold, False), False, italic),
                                     ((False, italic), bold, False), ((False, False), bold, italic)):
            hit = fam.get(want)
            if hit:
                f = self.font(*hit)
                if f is not None:
                    return f, fake_b, fake_i
        for hit in fam.values():
            f = self.font(*hit)
            if f is not None:
                return f, bold, italic
        return None, False, False


def _family_names(data: bytes, index: int) -> tuple[str, str]:
    off = struct.unpack(">I", data[12 + 4 * index:16 + 4 * index])[0] if data[:4] == b"ttcf" else 0
    num = struct.unpack(">H", data[off + 4:off + 6])[0]
    for i in range(num):
        rec = data[off + 12 + 16 * i:off + 28 + 16 * i]
        if rec[:4] == b"name":
            t_off, t_len = struct.unpack(">II", rec[8:16])
            t = data[t_off:t_off + t_len]
            count, soff = struct.unpack(">HH", t[2:6])
            names: dict[int, str] = {}
            for k in range(count):
                pid, _eid, lang, nid, length, o = struct.unpack(">HHHHHH", t[6 + 12 * k:18 + 12 * k])
                if nid in (1, 2) and pid == 3 and lang in (0x409, 0):
                    names[nid] = t[soff + o:soff + o + length].decode("utf-16-be", "replace")
            return names.get(1, ""), names.get(2, "")
    return "", ""


_LIBRARY: Library | None = None


def library() -> Library:
    global _LIBRARY
    if _LIBRARY is None:
        _LIBRARY = Library()
    return _LIBRARY


class Metrics:
    """What GDI measures text with: the em, the cell (winAscent + winDescent), underline and strikeout."""

    def __init__(self, f: ttf.Font):
        self.units = f.units or 1000
        self.win_ascent, self.win_descent = f.ascent, -f.descent
        self.avg = self.units // 2
        self.strike_pos, self.strike_size = int(self.units * 0.26), max(1, self.units // 20)
        self.under_pos, self.under_size = -self.units // 10, max(1, self.units // 20)
        self.line_gap = 0
        hhea = f.table("hhea")
        self.hhea_ascent, self.hhea_descent, self.line_gap = struct.unpack(">hhh", hhea[4:10])
        if "OS/2" in f.tables:
            os2 = f.table("OS/2")
            self.avg = struct.unpack(">h", os2[2:4])[0] or self.avg
            self.strike_size, self.strike_pos = struct.unpack(">hh", os2[26:30])
            if len(os2) >= 78:
                wa, wd = struct.unpack(">HH", os2[74:78])
                if wa or wd:
                    self.win_ascent, self.win_descent = wa, wd
        if "post" in f.tables:
            post = f.table("post")
            self.under_pos, self.under_size = struct.unpack(">hh", post[8:12])
        if self.win_ascent + self.win_descent <= 0:
            self.win_ascent, self.win_descent = int(self.units * 0.9), int(self.units * 0.2)


class Embedded:
    """One TrueType font in the PDF: the glyphs used and the text each stands for. tosvg draws text in it as SVG
    text in ``family`` (system = True)."""

    system = True

    def __init__(self, doc, font: ttf.Font, family: str):
        self.doc = doc
        self.font = font
        self.family = family
        self.ref: Ref = doc.w.reserve()
        self.used: dict[int, str] = {}
        self.metrics = Metrics(font)
        self.bold = font.bold
        self.italic = bool(font.italic_angle)
        self._finished = False

    def use(self, gid: int, text: str) -> None:
        if gid not in self.used or (not self.used[gid] and text):
            self.used[gid] = text

    def advance(self, gid: int) -> float:
        return self.font.advance(gid) / self.font.units

    def finish(self, doc) -> None:
        if self._finished:
            return
        self._finished = True
        w = doc.w
        f = self.font
        gids = sorted(self.used)
        sub, mapping = ttf.subset(f, gids)
        file_ref = w.stream(sub, {"Length1": len(sub)})
        scale = 1000.0 / f.units
        max_cid = max(gids) if gids else 0
        c2g = bytearray(2 * (max_cid + 1))
        for old, new in mapping.items():
            if old <= max_cid:
                c2g[2 * old:2 * old + 2] = struct.pack(">H", new)
        widths: list = []
        start, run = None, []
        for g in gids:
            adv = round(f.advance(g) * scale)
            if start is not None and g == start + len(run):
                run.append(adv)
            else:
                if start is not None:
                    widths += [start, run]
                start, run = g, [adv]
        if start is not None:
            widths += [start, run]
        tag = "".join(chr(65 + b % 26) for b in hashlib.md5(f.name.encode() + str(gids).encode()).digest()[:6])
        base = f"{tag}+{f.name}"
        flags = 4 | (1 if f.fixed else 0) | (64 if f.italic_angle else 0) | (262144 if f.bold else 0)
        desc = w.add({"Type": Name("FontDescriptor"), "FontName": Name(base), "Flags": flags,
                      "FontBBox": [int(v * scale) for v in f.bbox], "ItalicAngle": round(f.italic_angle, 2),
                      "Ascent": int(f.ascent * scale), "Descent": int(f.descent * scale),
                      "CapHeight": int((f.cap_height or f.ascent) * scale), "StemV": 120 if f.bold else 80,
                      "FontFile2": file_ref})
        cid = w.add({"Type": Name("Font"), "Subtype": Name("CIDFontType2"), "BaseFont": Name(base),
                     "CIDSystemInfo": {"Registry": "Adobe", "Ordering": "Identity", "Supplement": 0},
                     "FontDescriptor": desc, "DW": int(f.advance(0) * scale), "W": widths,
                     "CIDToGIDMap": w.stream(bytes(c2g))})
        text = {g: (t or "\ufffd") for g, t in self.used.items()}
        w.put(self.ref, {"Type": Name("Font"), "Subtype": Name("Type0"), "BaseFont": Name(base),
                         "Encoding": Name("Identity-H"), "DescendantFonts": [cid],
                         "ToUnicode": w.stream(textlayer.to_unicode(text, 2))})


class FontSet:
    """The fonts of one picture: a face (with bold and italic) to an embedded font, and each character to the font
    that has it (the face, its links, the script's fallbacks, then any font that has it)."""

    def __init__(self, doc):
        self.doc = doc
        self.lib = library()
        self.embedded: dict[int, Embedded] = {}
        self.missing: set[str] = set()
        self._cover: dict[tuple[int, str], Embedded | None] = {}

    def embed(self, font: ttf.Font, family: str) -> Embedded:
        e = self.embedded.get(id(font))
        if e is None:
            e = self.embedded[id(font)] = Embedded(self.doc, font, family)
            self.doc.fonts.append(e)
        return e

    def face(self, name: str, bold: bool, italic: bool, pitch_family: int = 0) -> tuple[Embedded | None, bool, bool]:
        f, fb, fi = self.lib.find(name, bold, italic)
        family = name
        if f is None:
            if name.strip():
                self.missing.add(name)
            kind = pitch_family & 0xF0
            alt = "Courier New" if (pitch_family & 3) == 1 or kind == 0x30 else "Times New Roman" if kind == 0x10 \
                else "Arial"
            f, fb, fi = self.lib.find(alt, bold, italic)
            family = alt
            if f is None:
                for fam in ("arial", "dejavu sans", "liberation sans", "noto sans", "helvetica"):
                    f, fb, fi = self.lib.find(fam, bold, italic)
                    if f is not None:
                        family = fam
                        break
        if f is None:
            return None, False, False
        return self.embed(f, family), fb, fi

    def for_char(self, base: Embedded | None, face: str, ch: str, bold: bool, italic: bool) -> Embedded | None:
        o = ord(ch)
        if base is not None and (o in base.font.cmap or (o < 256 and 0xF000 + o in base.font.cmap)):
            return base
        if ch in "\t\r\n" or (0x200B <= o <= 0x200F) or o in (0xFEFF, 0x2028, 0x2029):
            return base
        key = (id(base), ch)
        if key in self._cover:
            return self._cover[key]
        found = None
        names = list(self.lib.links.get(face.strip().lower(), [])) + SCRIPT_FALLBACKS[script_of(ch)]
        for name in names:
            f, _fb, _fi = self.lib.find(name, bold, italic)
            if f is not None and o in f.cmap:
                found = self.embed(f, name)
                break
        self._cover[key] = found
        return found

    @staticmethod
    def glyph(e: Embedded, ch: str) -> int:
        cmap = e.font.cmap
        o = ord(ch)
        g = cmap.get(o, 0)
        if not g and o < 256:
            g = cmap.get(0xF000 + o, 0)  # a symbol font (Symbol, Wingdings): its characters live at F000-F0FF
        return g
