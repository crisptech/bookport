"""Windows metafiles (bookport.metafile): EMF, EMF+ and WMF records built here byte by byte from Microsoft's
specifications ([MS-EMF], [MS-EMFPLUS], [MS-WMF]), drawn to PDF and looked at with PyMuPDF.

The test pictures are 100 x 100 device pixels of 1 mm each, so a point (x, y) of the picture is the pixel
(2x, 2y) of a 200 x 200 rendering. Each family of records has its test: header and mapping modes, world transforms,
pens, brushes, shapes and paths, text, bitmaps, clipping with SaveDC/RestoreDC, EMF+ (and its EMF fallback drawn
once), WMF, records not drawn being named, and damaged files failing cleanly."""

from __future__ import annotations

import struct
import sys

import pytest

from bookport import metafile
from bookport.errors import BookportError
from bookport.metafile import shape

from .test_pdf import needs_pymupdf, pymupdf

RED, GREEN, BLUE, WHITE, BLACK = (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255), (0, 0, 0)
STOCK = 0x80000000
on_windows = pytest.mark.skipif(sys.platform != "win32", reason="the text tests use Windows' own fonts")


def colorref(c) -> int:
    return c[0] | c[1] << 8 | c[2] << 16


# ---- EMF records

def rec(kind: int, payload: bytes = b"") -> bytes:
    payload += b"\0" * (-len(payload) % 4)
    return struct.pack("<II", kind, 8 + len(payload)) + payload


def emf(*records: bytes, size=(100, 100)) -> bytes:
    """A whole EMF: header (device 100 x 100 pixels over 100 x 100 mm, frame the same), the records, EOF."""
    body = b"".join(records) + rec(14, struct.pack("<III", 0, 16, 20))
    w, h = size
    head = struct.pack("<II4i4iIIIIHHIII2i2i", 1, 88, 0, 0, w - 1, h - 1, 0, 0, w * 100, h * 100, 0x464D4520,
                       0x10000, 0, 0, 16, 0, 0, 0, 0, 100, 100, 100, 100)
    data = bytearray(head + body)
    struct.pack_into("<II", data, 48, len(data), 2 + len(records))
    return bytes(data)


def rect(l, t, r, b) -> bytes:
    return struct.pack("<4i", l, t, r, b)


def brush(index: int, color, style: int = 0, hatch: int = 0) -> bytes:
    return rec(39, struct.pack("<IIII", index, style, colorref(color), hatch))


def pen(index: int, color, width: int = 0, style: int = 0) -> bytes:
    return rec(38, struct.pack("<II2iI", index, style, width, 0, colorref(color)))


def select(index: int) -> bytes:
    return rec(37, struct.pack("<I", index))


NO_PEN = select(STOCK | 8)
NO_BRUSH = select(STOCK | 5)


def rectangle(l, t, r, b) -> bytes:
    return rec(43, rect(l, t, r, b))


def solid_rect(color, l, t, r, b, index: int = 1) -> bytes:
    return brush(index, color) + select(index) + NO_PEN + rectangle(l, t, r, b)


def font(index: int, height: int, face: str = "Arial", escapement: int = 0, weight: int = 400) -> bytes:
    name = face.encode("utf-16-le")[:62].ljust(64, b"\0")
    return rec(82, struct.pack("<I5i8B", index, height, 0, escapement, escapement, weight, 0, 0, 0, 0, 0, 0, 0, 0)
               + name)


def text(x: int, y: int, s: str) -> bytes:
    chars = s.encode("utf-16-le")
    chars += b"\0" * (-len(chars) % 4)
    off_string = 76
    off_dx = off_string + len(chars)
    dx = b""  # no spacing given: the font's own advances
    return rec(84, rect(0, 0, -1, -1) + struct.pack("<Iff", 1, 0, 0)
               + struct.pack("<2iIII4iI", x, y, len(s), off_string, 0, 0, 0, -1, -1, 0 if not dx else off_dx)
               + chars + dx)


# ---- looking at the result

def picture(data: bytes, notes: list | None = None):
    pdf = metafile.to_pdf(data, None, notes)
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    page = doc[0]
    zoom = 200 / page.rect.width
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
    return pix, page.get_text()


def at(pix, x: float, y: float):
    """The colour at the picture's point (x, y) in device pixels."""
    return tuple(pix.pixel(int(2 * x), int(2 * y))[:3])


def near(c, want, tol: int = 40) -> bool:
    return all(abs(a - b) <= tol for a, b in zip(c, want, strict=True))


# ---- header, bounds, mapping

@needs_pymupdf
def test_the_page_is_the_frame_and_a_rectangle_lands_where_it_was_drawn():
    pdf = metafile.to_pdf(emf(solid_rect(RED, 20, 30, 60, 80)))
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    w, h = doc[0].rect.width, doc[0].rect.height
    assert abs(w - 100 * 72 / 25.4) < 0.5 and abs(h - 100 * 72 / 25.4) < 0.5  # 100 mm
    pix, _ = picture(emf(solid_rect(RED, 20, 30, 60, 80)))
    assert near(at(pix, 40, 55), RED)
    assert near(at(pix, 10, 55), WHITE) and near(at(pix, 40, 90), WHITE)


@needs_pymupdf
def test_mapping_modes_window_and_viewport():
    # MM_ANISOTROPIC: logical 0..1000 over device 0..100 in x, 0..50 in y; viewport origin at (50, 50)
    recs = (rec(17, struct.pack("<I", 8)) + rec(9, struct.pack("<2i", 1000, 1000)) + rec(11, struct.pack("<2i", 100, 50))
            + rec(12, struct.pack("<2i", 0, 50)) + solid_rect(BLUE, 100, 100, 300, 500))
    pix, _ = picture(emf(recs))
    assert near(at(pix, 20, 62), BLUE)  # x 10..30, y 55..75
    assert near(at(pix, 20, 45), WHITE) and near(at(pix, 40, 62), WHITE) and near(at(pix, 20, 80), WHITE)
    # MM_LOMETRIC: 0.1 mm a unit, y up: (100, -200)..(300, -400) is x 10..30 mm, y 20..40 mm on a 1 mm device
    pix, _ = picture(emf(rec(17, struct.pack("<I", 2)) + solid_rect(GREEN, 100, -200, 300, -400)))
    assert near(at(pix, 20, 30), GREEN) and near(at(pix, 40, 30), WHITE)


@needs_pymupdf
def test_world_transforms():
    # SETWORLDTRANSFORM moves by (50, 0); MODIFYWORLDTRANSFORM (MWT_LEFTMULTIPLY) scales by 2 before it
    move = rec(35, struct.pack("<6f", 1, 0, 0, 1, 50, 0))
    scale = rec(36, struct.pack("<6fI", 2, 0, 0, 2, 0, 0, 2))
    pix, _ = picture(emf(move + scale + solid_rect(RED, 5, 5, 15, 15)))
    assert near(at(pix, 70, 20), RED)  # 2 * (5..15) + 50 = 60..80
    assert near(at(pix, 10, 10), WHITE)
    # MWT_IDENTITY (1) puts it back
    pix, _ = picture(emf(move + rec(36, struct.pack("<6fI", 1, 0, 0, 1, 0, 0, 1)) + solid_rect(RED, 5, 5, 15, 15)))
    assert near(at(pix, 10, 10), RED) and near(at(pix, 60, 10), WHITE)


# ---- pens

@needs_pymupdf
def test_pens_width_colour_and_dashes():
    line = rec(27, struct.pack("<2i", 10, 20)) + rec(54, struct.pack("<2i", 90, 20))
    pix, _ = picture(emf(pen(1, BLUE, width=6) + select(1) + line))
    assert near(at(pix, 50, 20), BLUE) and near(at(pix, 50, 22), BLUE)  # 6 wide: y 17..23
    assert near(at(pix, 50, 26), WHITE)
    # PS_DASH, cosmetic: gaps along the line
    pix, _ = picture(emf(pen(1, BLACK, width=1, style=1) + select(1) + line))
    row = [at(pix, x / 2, 20)[0] for x in range(30, 170)]
    assert min(row) < 100 and max(row) > 200
    # PS_NULL draws nothing
    pix, _ = picture(emf(pen(1, BLACK, width=4, style=5) + select(1) + line))
    assert near(at(pix, 50, 20), WHITE)


# ---- brushes

@needs_pymupdf
def test_brushes_solid_hatched_and_pattern():
    pix, _ = picture(emf(solid_rect(GREEN, 10, 10, 90, 90)))
    assert near(at(pix, 50, 50), GREEN)
    # BS_HATCHED, HS_CROSS: lines of the brush colour on the background (opaque, white)
    pix, _ = picture(emf(brush(1, RED, style=2, hatch=4) + select(1) + NO_PEN + rectangle(10, 10, 90, 90)))
    colours = {at(pix, x / 2, y / 2) for x in range(40, 160, 3) for y in range(40, 160, 3)}
    assert any(c[0] > 200 and c[1] < 120 for c in colours) and any(near(c, WHITE, 30) for c in colours)
    # BS_DIBPATTERNPT: an 8 x 8 picture, red left half, blue right half, tiled
    bmi = struct.pack("<IiiHHIIiiII", 40, 8, 8, 1, 24, 0, 0, 0, 0, 0, 0)
    row = bytes((0, 0, 255) * 4 + (255, 0, 0) * 4)  # BGR: red then blue
    bits = row * 8
    pattern = rec(94, struct.pack("<IIIIII", 1, 0, 32, len(bmi), 32 + len(bmi), len(bits)) + bmi + bits)
    pix, _ = picture(emf(pattern + select(1) + NO_PEN + rectangle(0, 0, 100, 100)))
    colours = {at(pix, x / 2, 50) for x in range(10, 190)}
    assert any(c[0] > 200 and c[2] < 80 for c in colours) and any(c[2] > 200 and c[0] < 80 for c in colours)


# ---- shapes and paths

@needs_pymupdf
def test_shapes_polygons_beziers_arcs_and_ellipses():
    tri = rec(86, rect(0, 0, 0, 0) + struct.pack("<I6h", 3, 10, 90, 50, 10, 90, 90))  # POLYGON16
    pix, _ = picture(emf(brush(1, RED) + select(1) + NO_PEN + tri))
    assert near(at(pix, 50, 70), RED) and near(at(pix, 15, 20), WHITE)
    ell = rec(42, rect(10, 10, 90, 90))  # ELLIPSE
    pix, _ = picture(emf(brush(1, BLUE) + select(1) + NO_PEN + ell))
    assert near(at(pix, 50, 50), BLUE) and near(at(pix, 13, 13), WHITE)
    # a path: MOVETO, POLYBEZIERTO16, LINETO, closed and filled
    path = (rec(59) + rec(27, struct.pack("<2i", 10, 90)) + rec(88, rect(0, 0, 0, 0) + struct.pack("<I6h", 3, 10, 10, 90, 10, 90, 90))
            + rec(61) + rec(60) + rec(62, rect(0, 0, 0, 0)))
    pix, _ = picture(emf(brush(1, GREEN) + select(1) + NO_PEN + path))
    assert near(at(pix, 45, 55), GREEN)
    # PIE: a quarter of the ellipse (counter-clockwise from (90, 50) to (50, 10)): the top right is filled
    pie = rec(47, rect(10, 10, 90, 90) + struct.pack("<4i", 90, 50, 50, 10))
    pix, _ = picture(emf(brush(1, RED) + select(1) + NO_PEN + pie))
    assert near(at(pix, 65, 35), RED) and near(at(pix, 35, 65), WHITE) and near(at(pix, 35, 35), WHITE)


# ---- text

@needs_pymupdf
@on_windows
def test_text_is_text_with_its_font_alignment_and_rotation():
    notes: list = []
    _pix, words = picture(emf(font(1, -12) + select(1) + rec(18, struct.pack("<I", 1)) + text(10, 20, "Hello metafile"),
                         size=(200, 100)), notes)
    assert "Hello metafile" in words
    # TA_CENTER (6): the text's middle at the reference point
    pdf = metafile.to_pdf(emf(font(1, -12) + select(1) + rec(22, struct.pack("<I", 6)) + text(100, 40, "Centred"),
                              size=(200, 100)))
    page = pymupdf.open(stream=pdf, filetype="pdf")[0]
    (x0, _y0, x1, _y1, word, *_), = page.get_text("words")
    mid = (x0 + x1) / 2 / page.rect.width * 200
    assert word == "Centred" and abs(mid - 100) < 3
    # escapement 900: the line runs upwards
    pdf = metafile.to_pdf(emf(font(1, -12, escapement=900) + select(1) + text(50, 90, "Up"), size=(100, 100)))
    page = pymupdf.open(stream=pdf, filetype="pdf")[0]
    line = page.get_text("dict")["blocks"][0]["lines"][0]
    assert line["dir"][1] < -0.9  # PDF space y down in PyMuPDF: up the page


@on_windows
def test_text_in_svg_is_svg_text_and_arabic_is_joined():
    svg = metafile.to_svg(emf(font(1, -12) + select(1) + text(10, 20, "Plain words"), size=(200, 100))).decode()
    assert "<text" in svg and "Plain words" in svg
    assert shape.shape("سلام", [1.0] * 4)[0] == "ﺳﻼﻡ"  # seen joined, lam-alef as one
    assert [i for i in shape.visual_order("abc اب")] == [0, 1, 2, 3, 5, 4]


@needs_pymupdf
@on_windows
def test_brackets_in_a_right_to_left_line_are_turned_round():
    def drawn(what: str, flags: int) -> bytes:
        pix, _ = picture(emf(font(1, -12) + select(1) + rec(22, struct.pack("<I", flags)) + text(10, 20, what), size=(200, 100)))
        return bytes(v for y in range(pix.height) for x in range(pix.width * 36 // 200) for v in pix.pixel(x, y)[:1])
    both, alone = drawn("שלום (abc)", 256), drawn("(abc)", 0)  # what stands left of the Hebrew word is the same text by itself
    assert min(alone) < 128 and both == alone != drawn(")abc(", 0)


# ---- bitmaps

def dib_2x2() -> tuple[bytes, bytes]:
    """A 2 x 2 24-bit DIB, bottom-up: top row red, green; bottom row blue, white."""
    bmi = struct.pack("<IiiHHIIiiII", 40, 2, 2, 1, 24, 0, 0, 0, 0, 0, 0)
    bottom = bytes((255, 0, 0, 255, 255, 255)) + b"\0\0"  # BGR blue, white; rows padded to 4 bytes
    top = bytes((0, 0, 255, 0, 255, 0)) + b"\0\0"
    return bmi, bottom + top


@needs_pymupdf
def test_stretchdibits_and_bitblt_draw_the_picture():
    bmi, bits = dib_2x2()
    off = 80
    stretch = rec(81, rect(0, 0, 0, 0) + struct.pack("<6i", 10, 10, 0, 0, 2, 2)
                  + struct.pack("<IIIIII2i", off, len(bmi), off + len(bmi), len(bits), 0, 0xCC0020, 80, 80) + bmi + bits)
    pix, _ = picture(emf(stretch))
    assert near(at(pix, 30, 30), RED) and near(at(pix, 70, 30), GREEN)
    assert near(at(pix, 30, 70), BLUE) and near(at(pix, 70, 70), WHITE, 10)
    # BITBLT with a DIB source: the whole picture at 1:1 (2 x 2 device pixels) at (40, 40), stretched by the world
    blt = rec(76, rect(0, 0, 0, 0) + struct.pack("<4iI", 0, 0, 2, 2, 0xCC0020) + struct.pack("<2i6fII", 0, 0, 1, 0, 0, 1, 0, 0, 0, 0)
              + struct.pack("<IIII", 100, len(bmi), 100 + len(bmi), len(bits)) + bmi + bits)
    world = rec(35, struct.pack("<6f", 20, 0, 0, 20, 30, 30))
    pix, _ = picture(emf(world + blt))
    assert near(at(pix, 40, 40), RED) and near(at(pix, 60, 60), WHITE, 10) and near(at(pix, 40, 60), BLUE)


# ---- clipping, SaveDC/RestoreDC

@needs_pymupdf
def test_clipping_and_savedc_restoredc():
    clip = rec(30, rect(20, 20, 50, 50))  # INTERSECTCLIPRECT
    recs = rec(33) + clip + solid_rect(RED, 0, 0, 100, 100) + rec(34, struct.pack("<i", -1)) + solid_rect(BLUE, 60, 60, 90, 90, 2)
    pix, _ = picture(emf(recs))
    assert near(at(pix, 35, 35), RED) and near(at(pix, 10, 10), WHITE) and near(at(pix, 55, 35), WHITE)
    assert near(at(pix, 75, 75), BLUE)  # after RestoreDC the clip is gone
    # EXCLUDECLIPRECT: a hole
    pix, _ = picture(emf(rec(29, rect(40, 40, 60, 60)) + solid_rect(GREEN, 0, 0, 100, 100)))
    assert near(at(pix, 50, 50), WHITE) and near(at(pix, 20, 20), GREEN)


# ---- EMF+

def plus(*records: bytes) -> bytes:
    return rec(70, struct.pack("<I", 4 + sum(map(len, records))) + b"EMF+" + b"".join(records))


def plus_rec(kind: int, flags: int, data: bytes) -> bytes:
    return struct.pack("<HHII", kind, flags, 12 + len(data), len(data)) + data


PLUS_HEADER = plus_rec(0x4001, 0, struct.pack("<IIII", 0xDBC01002, 0, 96, 96))
PLUS_EOF = plus_rec(0x4002, 0, b"")


def argb(c, a: int = 255) -> int:
    return a << 24 | c[0] << 16 | c[1] << 8 | c[2]


@needs_pymupdf
def test_emfplus_draws_and_its_emf_fallback_is_not_drawn_twice():
    # FillRects with a colour in the record (flag S), page unit pixel; then the EMF fallback in another colour
    fill = plus_rec(0x400A, 0x8000, struct.pack("<II4f", argb(GREEN), 1, 10, 10, 40, 40))
    page = plus_rec(0x4030, 2, struct.pack("<f", 1.0))  # SetPageTransform: UnitPixel, scale 1
    data = emf(plus(PLUS_HEADER, page, fill), solid_rect(RED, 60, 60, 90, 90), plus(PLUS_EOF))
    pix, _ = picture(data)
    assert near(at(pix, 30, 30), GREEN)
    assert near(at(pix, 75, 75), WHITE)  # the fallback is skipped
    # after GetDC, EMF records draw (GDI calls made inside a GDI+ drawing)
    data = emf(plus(PLUS_HEADER, page, fill, plus_rec(0x4004, 0, b"")), solid_rect(RED, 60, 60, 90, 90), plus(PLUS_EOF))
    pix, _ = picture(data)
    assert near(at(pix, 30, 30), GREEN) and near(at(pix, 75, 75), RED)
    # alpha in the colour: half-transparent green over white
    fill = plus_rec(0x400A, 0x8000, struct.pack("<II4f", argb(GREEN, 128), 1, 10, 10, 40, 40))
    pix, _ = picture(emf(plus(PLUS_HEADER, page, fill)))
    c = at(pix, 30, 30)
    assert 100 < c[0] < 160 and c[1] > 240


def arrow_cap(width: float, height: float, filled: bool = True, inset: float = 0.0) -> bytes:
    """EmfPlusCustomLineCap ([MS-EMFPLUS] 2.2.1.2) holding an adjustable arrow (2.2.2.12), sizes in pen widths."""
    data = struct.pack("<fffIIIIff4f", width, height, inset, int(filled), 0, 0, 0, 10.0, 1.0, 0, 0, 0, 0)
    return struct.pack("<Ii", 0xDBC01002, 1) + data


def path_cap(points: list) -> bytes:
    """EmfPlusCustomLineCap with a filled path (2.2.2.11): y points out of the line, x across it."""
    pts = b"".join(struct.pack("<ff", *p) for p in points)
    types = bytes([0] + [1] * (len(points) - 2) + [0x81])
    path = struct.pack("<III", 0xDBC01002, len(points), 0) + pts + types
    data = struct.pack("<IIfIIIff4f", 0x1, 0, 0.0, 0, 0, 0, 10.0, 1.0, 0, 0, 0, 0) + struct.pack("<i", len(path)) + path
    return struct.pack("<Ii", 0xDBC01002, 0) + data


def capped_line(cap: bytes | None, color=BLUE, width: float = 4.0) -> bytes:
    """A pen (object 0) whose end cap is LineCapCustom (0xFF) with ``cap``, drawing (10, 50) to (70, 50)."""
    flags = 0x4 | (0x1000 if cap is not None else 0)
    body = struct.pack("<IIIIf", 0xDBC01002, 0, flags, 0, width) + struct.pack("<i", 0xFF)
    if cap is not None:
        body += struct.pack("<I", len(cap)) + cap
    body += struct.pack("<III", 0xDBC01002, 0, argb(color))  # the pen's brush: solid
    pen = plus_rec(0x4008, 0x0200, body)  # Object, kind 2 (pen), id 0
    page = plus_rec(0x4030, 2, struct.pack("<f", 1.0))
    line = plus_rec(0x400D, 0, struct.pack("<I4f", 2, 10, 50, 70, 50))  # DrawLines with pen 0
    return emf(plus(PLUS_HEADER, page, pen, line, PLUS_EOF))


@needs_pymupdf
def test_custom_line_caps_draw_arrowheads():
    # a filled adjustable arrow 4 x 4 pen widths: 16 wide and 16 long, its tip on the line's end at x 70
    pix, _ = picture(capped_line(arrow_cap(4, 4)))
    assert near(at(pix, 40, 50), BLUE)  # the line itself
    assert near(at(pix, 58, 55), BLUE)  # inside the head, past the line's half width of 2
    assert near(at(pix, 58, 45), BLUE)
    assert near(at(pix, 40, 55), WHITE) and near(at(pix, 75, 50), WHITE)  # beside the line, past the tip
    # an open arrow 6 wide and 4 long is two strokes: (54, 38) to the tip, the tip to (54, 62); its middle stays white
    pix, _ = picture(capped_line(arrow_cap(6, 4, filled=False)))
    assert near(at(pix, 56, 60.5), BLUE) and near(at(pix, 56, 39.5), BLUE)
    assert near(at(pix, 56, 56), WHITE)
    # a cap drawn from a path: a triangle 2 pen widths back and 2 across each way, from (62, 42) and (62, 58) to the tip
    pix, _ = picture(capped_line(path_cap([(0, 0), (-2, -2), (2, -2)])))
    assert near(at(pix, 64, 55), BLUE) and near(at(pix, 64, 45), BLUE)
    assert near(at(pix, 50, 55), WHITE)


def test_a_custom_cap_that_cannot_be_read_is_counted_and_the_line_still_draws():
    notes: list = []
    metafile.to_pdf(capped_line(b"\x01\x02\x03"), None, notes)
    assert any("EMF+ custom line cap not drawn" in n for n in notes), notes
    metafile.to_pdf(capped_line(None), None, notes)  # 0xFF without its cap data: the plain line


# ---- WMF

def wmf_rec(fn: int, *words: int) -> bytes:
    return struct.pack("<IH", 3 + len(words), fn) + struct.pack(f"<{len(words)}h", *words)


def wmf(*records: bytes, box=(0, 0, 1000, 1000), inch: int = 254) -> bytes:
    """A placeable WMF: the box in logical units, ``inch`` units an inch (254: 0.1 mm a unit)."""
    body = b"".join(records) + struct.pack("<IH", 3, 0)
    head = struct.pack("<HHHIHIH", 1, 9, 0x300, (18 + len(body)) // 2, 4, 20, 0)
    place = struct.pack("<IHhhhhHI", 0x9AC6CDD7, 0, *box, inch, 0)
    chk = 0
    for k in range(10):
        chk ^= struct.unpack_from("<H", place, 2 * k)[0]
    return place + struct.pack("<H", chk) + head + body


@needs_pymupdf
def test_wmf_box_brushes_shapes_and_mapping():
    brush_rec = struct.pack("<IHHIH", 7, 0x02FC, 0, colorref(RED), 0)  # CREATEBRUSHINDIRECT
    null_pen = struct.pack("<IHHhhI", 8, 0x02FA, 5, 0, 0, 0)  # CREATEPENINDIRECT, PS_NULL
    recs = (brush_rec + wmf_rec(0x012D, 0) + null_pen + wmf_rec(0x012D, 1)
            + wmf_rec(0x041B, 800, 600, 200, 100))  # RECTANGLE: bottom, right, top, left
    data = wmf(recs)
    assert metafile.kind(data) == "wmf"
    pdf = metafile.to_pdf(data)
    page = pymupdf.open(stream=pdf, filetype="pdf")[0]
    assert abs(page.rect.width - 100 * 72 / 25.4) < 0.5  # 1000 units of 0.1 mm
    pix, _ = picture(data)
    assert near(at(pix, 35, 50), RED) and near(at(pix, 5, 50), WHITE) and near(at(pix, 35, 90), WHITE)


@needs_pymupdf
@on_windows
def test_wmf_text_is_text():
    face = b"Arial".ljust(32, b"\0")
    font_rec = struct.pack("<IH5h8B", 3 + (18 + 32) // 2, 0x02FB, -60, 0, 0, 0, 400, 0, 0, 0, 0, 0, 0, 0, 0) + face
    s = b"WMF words"
    text_rec = struct.pack("<IHh", 3 + 1 + (len(s) + 1) // 2 + 2, 0x0521, len(s)) + s.ljust(len(s) + len(s) % 2, b"\0") \
        + struct.pack("<hh", 300, 100)
    _pix, words = picture(wmf(font_rec + wmf_rec(0x012D, 0) + wmf_rec(0x0102, 1) + text_rec))
    assert "WMF words" in words


# ---- what isn't drawn is named; damage fails cleanly

def test_records_not_drawn_are_counted_by_name():
    notes: list = []
    metafile.to_pdf(emf(rec(102, b"\0" * 8), rec(102, b"\0" * 8), solid_rect(RED, 0, 0, 10, 10)), None, notes)
    assert any(n.startswith("Records not drawn:") and "GLSRECORD x2" in n for n in notes), notes
    notes = []
    metafile.to_pdf(emf(plus(PLUS_HEADER, plus_rec(0x403A, 0, b"\0" * 4))), None, notes)  # EmfPlusSetTSClip
    assert "EMF+ records not drawn: SetTSClip x1" in notes, notes


def test_svg_output_and_compressed_files(tmp_path):
    import gzip
    data = emf(solid_rect(RED, 20, 30, 60, 80))
    svg = metafile.to_svg(data).decode()
    assert svg.startswith(("<svg", "<?xml"))
    assert metafile.to_pdf(gzip.compress(data))[:5] == b"%PDF-"
    out = metafile.to_svg(data, tmp_path / "a.svg")
    assert out.read_bytes() == svg.encode()


@pytest.mark.parametrize("cut", [10, 60, 100, 130, 200])
def test_damaged_files_fail_cleanly(cut):
    data = emf(solid_rect(RED, 20, 30, 60, 80), font(2, -12) + select(2) + text(10, 20, "cut"))
    try:
        metafile.to_pdf(data[:cut])
    except BookportError:
        pass
    with pytest.raises(BookportError):
        metafile.to_pdf(b"not a metafile at all, just words")
    with pytest.raises(BookportError):
        metafile.to_pdf(gzip_bad())


def gzip_bad() -> bytes:
    return b"\x1f\x8b\x08\x00" + b"\xff" * 20


def test_a_bitmap_bigger_than_its_pixels_is_left_out_quickly():
    """A DIB header claiming 100 million rows over 8 bytes of pixels (a damaged file took 43 s before this check)."""
    import time
    bmi = struct.pack("<IiiHHIIiiII", 40, 2, 100_000_000, 1, 24, 0, 0, 0, 0, 0, 0)
    bits = b"\0" * 8
    stretch = rec(81, rect(0, 0, 0, 0) + struct.pack("<6i", 10, 10, 0, 0, 2, 2)
                  + struct.pack("<IIIIII2i", 80, len(bmi), 80 + len(bmi), len(bits), 0, 0xCC0020, 80, 80) + bmi + bits)
    notes: list = []
    t = time.perf_counter()
    metafile.to_pdf(emf(stretch), None, notes)
    assert time.perf_counter() - t < 2
    assert "damaged bitmap left out: 1" in notes, notes


def test_mutated_files_give_only_bookport_errors():
    import random
    import time
    rng = random.Random(16)
    bmi, bits = dib_2x2()
    stretch = rec(81, rect(0, 0, 0, 0) + struct.pack("<6i", 10, 10, 0, 0, 2, 2)
                  + struct.pack("<IIIIII2i", 80, len(bmi), 80 + len(bmi), len(bits), 0, 0xCC0020, 80, 80) + bmi + bits)
    fill = plus_rec(0x400A, 0x8000, struct.pack("<II4f", argb(GREEN), 1, 10, 10, 40, 40))
    samples = [emf(solid_rect(RED, 20, 30, 60, 80), pen(2, BLUE, 3, 1) + select(2) + rec(42, rect(5, 5, 50, 50)), stretch,
                   font(3, -12) + select(3) + text(10, 20, "Words")),
               emf(plus(PLUS_HEADER, fill), solid_rect(RED, 60, 60, 90, 90), plus(PLUS_EOF)),
               wmf(struct.pack("<IHHIH", 7, 0x02FC, 0, colorref(RED), 0) + wmf_rec(0x012D, 0)
                   + wmf_rec(0x041B, 800, 600, 200, 100))]
    for data in samples:
        for k in range(60):
            b = bytearray(data)
            if k % 3 == 0:
                for _ in range(rng.randint(1, 8)):
                    b[rng.randrange(len(b))] = rng.randrange(256)
            elif k % 3 == 1:
                b = b[:rng.randrange(len(b))]
            else:
                i = rng.randrange(len(b) - 4) & ~3
                b[i:i + 4] = rng.choice([b"\xff\xff\xff\x7f", b"\x00\x00\x00\x80", b"\xff\xff\xff\xff"])
            for fn in (metafile.to_pdf, metafile.to_svg):
                t = time.perf_counter()
                try:
                    fn(bytes(b))
                except BookportError:
                    pass
                assert time.perf_counter() - t < 5


@needs_pymupdf
def test_a_palette_count_past_the_bits_is_capped():
    """biClrUsed of 60 million on an 8 x 8 one-bit pattern (a damaged file took 40 s before the cap); it still
    draws."""
    import time
    bmi = struct.pack("<IiiHHIIiiII", 40, 8, 8, 1, 1, 0, 0, 0, 0, 60_000_000, 0) + struct.pack("<II", 0x0000FF, 0xFF0000)
    bits = b"\x0f\0\0\0" * 8  # left half index 0 (red), right half index 1 (blue)
    pattern = rec(94, struct.pack("<IIIIII", 1, 0, 32, len(bmi), 32 + len(bmi), len(bits)) + bmi + bits)
    t = time.perf_counter()
    pix, _ = picture(emf(pattern + select(1) + NO_PEN + rectangle(0, 0, 100, 100)))
    assert time.perf_counter() - t < 2
    colours = {at(pix, x / 2, 50) for x in range(10, 190)}
    assert any(c[0] > 200 and c[2] < 80 for c in colours) and any(c[2] > 200 and c[0] < 80 for c in colours)
