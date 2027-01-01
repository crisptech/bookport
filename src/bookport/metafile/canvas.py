"""Where a metafile is drawn: one page of the PostScript reader's PDF device (ps.device), in the picture's device
space (the reference device's pixels, y down) mapped to the page (points, y up) by ``base``. Fills, strokes, hatch
and bitmap brushes (tiling patterns), gradients (axial shadings), pictures, text in embedded TrueType fonts (with
the words as ActualText), transparency and blend modes (ExtGState)."""

from __future__ import annotations

import math

from ..pdf.objects import Name
from ..ps.device import Content, Document, num, nums, path_bytes
from ..ps.gstate import IDENTITY, mul, transform_path
from .dib import Picture
from .fonts import FontSet
from .shape import char_kind

PX = 0.75  # a 96-dpi pixel in points: hatch cells and cosmetic dashes are sized in these, as Windows draws them
# GDI's 8 x 8 hatch patterns (HS_HORIZONTAL ... HS_DIAGCROSS): the pixels drawn, x then y from the top left
_HATCH = {
    0: [(x, 7) for x in range(8)],
    1: [(7, y) for y in range(8)],
    2: [(i, i) for i in range(8)],
    3: [(7 - i, i) for i in range(8)],
    4: [(x, 7) for x in range(8)] + [(7, y) for y in range(7)],
    5: [(i, i) for i in range(8)] + [(7 - i, i) for i in range(8) if 7 - i != i],
}


def scale_of(m) -> float:
    return math.sqrt(abs(m[0] * m[3] - m[1] * m[2]))


def rgb_key(c) -> tuple:
    return ("rgb", (c[0] / 255, c[1] / 255, c[2] / 255))


class Canvas:
    def __init__(self, doc: Document, size: tuple[float, float], base):
        self.doc = doc
        self.svg = hasattr(doc, "svg_pages")  # SVG text is read in reading order; PDF readers differ
        self.size = size
        self.base = base
        self.page = Content(doc)
        self.fonts = FontSet(doc)
        self.clip: tuple = ()
        self._gstates: dict = {}
        self.blended = False
        self._patterns: dict = {}
        self._images: dict = {}

    # ---- geometry
    def to_page(self, path: list) -> list:
        return transform_path(path, self.base)

    def page_scale(self) -> float:
        return scale_of(self.base)

    def set_clip(self, entries: tuple) -> None:
        self.clip = entries

    # ---- transparency and blend modes
    def _gs(self, fill_alpha: float = 1.0, stroke_alpha: float = 1.0, blend: str | None = None) -> bool:
        if fill_alpha >= 0.999 and stroke_alpha >= 0.999 and not blend:
            return False
        key = (round(fill_alpha, 3), round(stroke_alpha, 3), blend)
        ref = self._gstates.get(key)
        if ref is None:
            d = {"Type": Name("ExtGState"), "ca": key[0], "CA": key[1]}
            if blend:
                d["BM"] = Name(blend)
                self.blended = True
            ref = self._gstates[key] = self.doc.w.add(d)
        self.page.sync(self.clip)
        n = self.page.name("ExtGState", ref, "GS")
        self.page.ops.append(b"q /" + n.encode() + b" gs")
        return True

    def _end(self, opened: bool) -> None:
        if opened:
            self.page.ops.append(b"Q")
            self.page.fill_key = self.page.stroke_key = None

    # ---- painting
    def fill(self, path: list, evenodd: bool, paint, alpha: float = 1.0, blend: str | None = None) -> None:
        """paint: ("rgb", (r, g, b) 0-255), ("hatch", style, colour, background or None), ("bitmap", Picture,
        foreground, background), ("linear", (x0, y0), (x1, y1), colour0, colour1, alpha0, alpha1) in device space."""
        if not path or paint is None:
            return
        page_path = self.to_page(path)
        if paint[0] == "hatch" and paint[3] is not None:  # an opaque hatch: its background, then its lines
            self.fill(path, evenodd, ("rgb", paint[3]), alpha, blend)
            paint = ("hatch", paint[1], paint[2], None)
        key, extra_alpha = self._paint(paint)
        opened = self._gs(alpha * extra_alpha, 1.0, blend)
        self.page.fill(page_path, evenodd, self.clip, key)
        self._end(opened)

    def stroke(self, path: list, color, width: float, cap: int = 1, join: int = 1, miter: float = 10.0,
               dashes: list | None = None, alpha: float = 1.0, blend: str | None = None) -> None:
        """width and dashes in device units; width 0 is the thinnest line the reader draws."""
        if not path:
            return
        s = self.page_scale()
        lw = width * s
        style = b"%s w %d J %d j %s M" % (num(lw), cap, join, num(max(1.0, miter)))
        if dashes:
            ds = [max(d * s, 0.01) for d in dashes]
            if len(ds) % 2:
                ds = ds * 2
            style += b" [" + nums(*ds) + b"] 0 d"
        opened = self._gs(1.0, alpha, blend)
        self.page.stroke(self.to_page(path), IDENTITY, style, self.clip, rgb_key(color))
        self._end(opened)

    def _paint(self, paint):
        kind = paint[0]
        if kind == "rgb":
            return rgb_key(paint[1]), 1.0
        if kind == "hatch":
            return ("pattern", self._hatch(paint[1], paint[2]), None), 1.0
        if kind == "bitmap":
            return ("pattern", self._bitmap_pattern(paint[1], paint[2], paint[3], paint[4] if len(paint) > 4 else None),
                    None), 1.0
        if kind == "linear":
            return ("pattern", self._axial(*paint[1:]), None), 1.0
        return rgb_key((0, 0, 0)), 1.0

    def _pattern_matrix(self, unit: float = PX):
        h = self.size[1]
        return [unit, 0, 0, -unit, 0, h]

    def _hatch(self, style: int, color):
        key = ("hatch", style, tuple(color))
        ref = self._patterns.get(key)
        if ref is None:
            ops = [b"%s %s %s rg" % tuple(num(c / 255) for c in color)]
            for x, y in _HATCH.get(style, _HATCH[0]):
                ops.append(b"%d %d 1 1 re" % (x, y))
            ops.append(b"f")
            ref = self._patterns[key] = self.doc.w.stream(b"\n".join(ops), {
                "Type": Name("Pattern"), "PatternType": 1, "PaintType": 1, "TilingType": 1, "BBox": [0, 0, 8, 8],
                "XStep": 8, "YStep": 8, "Matrix": self._pattern_matrix(), "Resources": {}})
        return ref

    def image_ref(self, pic: Picture, fg=None, bg=None):
        """The picture as an image XObject (a monochrome picture in fg/bg when given)."""
        key = (id(pic), tuple(fg) if fg else None, tuple(bg) if bg else None)
        got = self._images.get(key)
        if got is not None:
            return got[0]
        if pic.jpeg is not None:
            ref = self.doc.image(pic.jpeg, {"Width": pic.width, "Height": pic.height, "ColorSpace": Name("DeviceRGB"),
                                            "BitsPerComponent": 8, "Filter": Name("DCTDecode")}, compress=False)
        else:
            rgb = pic.rgb
            if pic.mono and pic.bits is not None and fg is not None and bg is not None:
                tr = bytes([fg[0], bg[0]] + [0] * 254)
                tg = bytes([fg[1], bg[1]] + [0] * 254)
                tb = bytes([fg[2], bg[2]] + [0] * 254)
                out = bytearray(3 * len(pic.bits))
                out[0::3], out[1::3], out[2::3] = pic.bits.translate(tr), pic.bits.translate(tg), pic.bits.translate(tb)
                rgb = bytes(out)
            d = {"Width": pic.width, "Height": pic.height, "ColorSpace": Name("DeviceRGB"), "BitsPerComponent": 8}
            if pic.alpha is not None:
                d["SMask"] = self.doc.image(pic.alpha, {"Width": pic.width, "Height": pic.height,
                                                        "ColorSpace": Name("DeviceGray"), "BitsPerComponent": 8})
            ref = self.doc.image(rgb, d)
        self._images[key] = (ref, pic)  # the picture kept, so its id isn't reused while cached
        return ref

    def _bitmap_pattern(self, pic: Picture, fg, bg, unit=None):
        key = ("bitmap", id(pic), tuple(fg) if fg else None, tuple(bg) if bg else None, unit)
        got = self._patterns.get(key)
        if got is None:
            w, h = pic.width, pic.height
            d = {"Type": Name("Pattern"), "PatternType": 1, "PaintType": 1, "TilingType": 1, "BBox": [0, 0, w, h],
                 "XStep": w, "YStep": h, "Matrix": self._pattern_matrix(unit or PX)}
            if pic.rgb is not None and w * h <= 4096:  # a small brush: its pixels as squares, sharp at any size
                content = _cells(pic, fg, bg)
                d["Resources"] = {}
            else:
                img = self.image_ref(pic, fg, bg)
                content = b"q %d 0 0 -%d 0 %d cm /Im1 Do Q" % (w, h, h)
                d["Resources"] = {"XObject": {"Im1": img}}
            got = self._patterns[key] = (self.doc.w.stream(content, d), pic)
        return got[0]

    def _axial(self, p0, p1, c0, c1, *_alphas):
        a = self.to_page([("m", *p0), ("l", *p1)])
        coords = [a[0][1], a[0][2], a[1][1], a[1][2]]
        fn = {"FunctionType": 2, "Domain": [0, 1], "C0": [c / 255 for c in c0], "C1": [c / 255 for c in c1], "N": 1}
        sh = {"ShadingType": 2, "ColorSpace": Name("DeviceRGB"), "Coords": coords, "Function": fn,
              "Extend": [True, True]}
        return self.doc.w.add({"Type": Name("Pattern"), "PatternType": 2, "Shading": sh})

    def image(self, pic: Picture, corners, fg=None, bg=None, blend: str | None = None, alpha: float = 1.0) -> None:
        """corners: the picture's top-left, top-right and bottom-left in device space."""
        tl, tr, bl = (self.to_page([("m", *p)])[0][1:] for p in corners)
        m = (tr[0] - tl[0], tr[1] - tl[1], tl[0] - bl[0], tl[1] - bl[1], bl[0], bl[1])
        ref = self.image_ref(pic, fg, bg)
        opened = self._gs(alpha, 1.0, blend)
        self.page.image(ref, m, self.clip)
        self._end(opened)

    def text(self, font, runs: list, color, actual: str | None, bold: bool = False, stroke_w: float = 0.0,
             alpha: float = 1.0) -> None:
        """runs: [(text matrix in page space, [glyph bytes or adjustments])]; ``actual``: the words they show."""
        page = self.page
        opened = self._gs(alpha, alpha, None)
        page.sync(self.clip)
        key = rgb_key(color)
        page.set_fill(key)
        if bold:
            page.set_stroke(key)
        if actual:
            page.ops.append(b"/Span <</ActualText <FEFF" + actual.encode("utf-16-be").hex().upper().encode()
                            + b">>> BDC")
        page.text(font.ref, runs, self.clip, key, 2 if bold else 0, b"%s w" % num(stroke_w) if bold else b"")
        if actual:
            page.ops.append(b"EMC")
        self._end(opened)

    def finish(self) -> Content:
        """The page; with a white background under it when a blend mode was used (inverting or multiplying needs
        something under it: Windows draws on white)."""
        if self.blended:
            w, h = self.size
            self.page.ops.insert(0, b"q 1 g 0 0 %s %s re f Q" % (num(w), num(h)))
        return self.page

    def raw_rect_fill(self, x0, y0, x1, y1, color, blend=None) -> None:
        self.fill([("m", x0, y0), ("l", x1, y0), ("l", x1, y1), ("l", x0, y1), ("h",)], False, ("rgb", color),
                  blend=blend)


def glyph_runs(placed: list, logical: bool = False) -> list:
    """Glyphs to show, in reading order: [(font, glyph id, x, text)], x their place along the baseline (text-space
    units, display order may differ). Returns [(font, x of the first, TJ items, words)]: runs of one font, each glyph
    moved to its place by TJ adjustments. A line of mixed directions keeps the reading order in the content stream; a
    line with no left-to-right letters goes in display order (as most PDF writers put right-to-left text, which PDF
    readers then turn back). Each run's words go in its ActualText: in the content's order, which PDFium (Chrome,
    Edge, Latheport's own PDF text) turns into reading order as it does for other right-to-left PDFs, or with
    ``logical`` in reading order (for SVG, whose text the browser orders itself)."""
    order = list(range(len(placed)))
    if not any(t and char_kind(t[0]) == "L" for _f, _g, _x, t in placed):
        order.sort(key=lambda i: placed[i][2])
    runs: list = []
    for i in order:
        f, g, x, _t = placed[i]
        if not runs or runs[-1][0] is not f:
            runs.append([f, x, [], [], x])
        run = runs[-1]
        adj = (run[4] - x) * 1000  # from where the last glyph left the pen to this glyph (positive: to the left)
        if abs(adj) > 0.01 and run[2]:
            run[2].append(adj)
        code = g.to_bytes(2, "big")
        if run[2] and isinstance(run[2][-1], bytes):
            run[2][-1] += code
        else:
            run[2].append(code)
        run[3].append(i)
        run[4] = x + f.advance(g)
    return [(f, x0, items, "".join(placed[i][3] for i in (sorted(idx) if logical else idx)))
            for f, x0, items, idx, _end in runs]


def _cells(pic: Picture, fg, bg) -> bytes:
    """A small picture as filled squares, one run of same-coloured pixels a rectangle."""
    w = pic.width
    rgb = pic.rgb
    if pic.mono and pic.bits is not None and fg is not None and bg is not None:
        rgb = b"".join(bytes(fg if b == 0 else bg) for b in pic.bits)
    by_colour: dict[bytes, list[bytes]] = {}
    for y in range(pic.height):
        x = 0
        while x < w:
            c = rgb[3 * (y * w + x):3 * (y * w + x) + 3]
            x1 = x + 1
            while x1 < w and rgb[3 * (y * w + x1):3 * (y * w + x1) + 3] == c:
                x1 += 1
            by_colour.setdefault(c, []).append(b"%d %d %d 1 re" % (x, y, x1 - x))
            x = x1
    out = []
    for c, rects in by_colour.items():
        out.append(b"%s %s %s rg" % tuple(num(v / 255) for v in c))
        out += rects
        out.append(b"f")
    return b"\n".join(out)


def make_base(dev_to_mm_x: float, dev_to_mm_y: float, frame_mm, page_h: float):
    """Device pixels to page points: through millimetres, the frame's top left at the page's top left, y flipped."""
    k = 72 / 25.4
    return (dev_to_mm_x * k, 0.0, 0.0, -dev_to_mm_y * k, -frame_mm[0] * k, page_h + frame_mm[1] * k)


__all__ = ["PX", "Canvas", "make_base", "mul", "path_bytes", "scale_of"]
