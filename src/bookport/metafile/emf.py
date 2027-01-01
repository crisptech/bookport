"""Enhanced metafiles ([MS-EMF]): the header (bounds, frame, reference device), then each record played on the GDI
state (gdi.Player). EMF+ records in comments ([MS-EMFPLUS]) are drawn by emfplus.Plus; while EMF+ draws, the EMF
records beside them (the fallback for readers without EMF+) are skipped, except those after an EmfPlusGetDC."""

from __future__ import annotations

import math
import struct

from ..errors import BookportError
from . import region as R
from .canvas import Canvas, make_base
from .dib import Picture, decode
from .gdi import ETO_GLYPH_INDEX, Brush, LogFont, Pen, Player, crop, decode_text

NAMES = {
    1: "HEADER", 2: "POLYBEZIER", 3: "POLYGON", 4: "POLYLINE", 5: "POLYBEZIERTO", 6: "POLYLINETO", 7: "POLYPOLYLINE",
    8: "POLYPOLYGON", 9: "SETWINDOWEXTEX", 10: "SETWINDOWORGEX", 11: "SETVIEWPORTEXTEX", 12: "SETVIEWPORTORGEX",
    13: "SETBRUSHORGEX", 14: "EOF", 15: "SETPIXELV", 16: "SETMAPPERFLAGS", 17: "SETMAPMODE", 18: "SETBKMODE",
    19: "SETPOLYFILLMODE", 20: "SETROP2", 21: "SETSTRETCHBLTMODE", 22: "SETTEXTALIGN", 23: "SETCOLORADJUSTMENT",
    24: "SETTEXTCOLOR", 25: "SETBKCOLOR", 26: "OFFSETCLIPRGN", 27: "MOVETOEX", 28: "SETMETARGN", 29: "EXCLUDECLIPRECT",
    30: "INTERSECTCLIPRECT", 31: "SCALEVIEWPORTEXTEX", 32: "SCALEWINDOWEXTEX", 33: "SAVEDC", 34: "RESTOREDC",
    35: "SETWORLDTRANSFORM", 36: "MODIFYWORLDTRANSFORM", 37: "SELECTOBJECT", 38: "CREATEPEN",
    39: "CREATEBRUSHINDIRECT", 40: "DELETEOBJECT", 41: "ANGLEARC", 42: "ELLIPSE", 43: "RECTANGLE", 44: "ROUNDRECT",
    45: "ARC", 46: "CHORD", 47: "PIE", 48: "SELECTPALETTE", 49: "CREATEPALETTE", 50: "SETPALETTEENTRIES",
    51: "RESIZEPALETTE", 52: "REALIZEPALETTE", 53: "EXTFLOODFILL", 54: "LINETO", 55: "ARCTO", 56: "POLYDRAW",
    57: "SETARCDIRECTION", 58: "SETMITERLIMIT", 59: "BEGINPATH", 60: "ENDPATH", 61: "CLOSEFIGURE", 62: "FILLPATH",
    63: "STROKEANDFILLPATH", 64: "STROKEPATH", 65: "FLATTENPATH", 66: "WIDENPATH", 67: "SELECTCLIPPATH",
    68: "ABORTPATH", 70: "GDICOMMENT", 71: "FILLRGN", 72: "FRAMERGN", 73: "INVERTRGN", 74: "PAINTRGN",
    75: "EXTSELECTCLIPRGN", 76: "BITBLT", 77: "STRETCHBLT", 78: "MASKBLT", 79: "PLGBLT", 80: "SETDIBITSTODEVICE",
    81: "STRETCHDIBITS", 82: "EXTCREATEFONTINDIRECTW", 83: "EXTTEXTOUTA", 84: "EXTTEXTOUTW", 85: "POLYBEZIER16",
    86: "POLYGON16", 87: "POLYLINE16", 88: "POLYBEZIERTO16", 89: "POLYLINETO16", 90: "POLYPOLYLINE16",
    91: "POLYPOLYGON16", 92: "POLYDRAW16", 93: "CREATEMONOBRUSH", 94: "CREATEDIBPATTERNBRUSHPT", 95: "EXTCREATEPEN",
    96: "POLYTEXTOUTA", 97: "POLYTEXTOUTW", 98: "SETICMMODE", 99: "CREATECOLORSPACE", 100: "SETCOLORSPACE",
    101: "DELETECOLORSPACE", 102: "GLSRECORD", 103: "GLSBOUNDEDRECORD", 104: "PIXELFORMAT", 105: "DRAWESCAPE",
    106: "EXTESCAPE", 108: "SMALLTEXTOUT", 109: "FORCEUFIMAPPING", 110: "NAMEDESCAPE", 111: "COLORCORRECTPALETTE",
    112: "SETICMPROFILEA", 113: "SETICMPROFILEW", 114: "ALPHABLEND", 115: "SETLAYOUT", 116: "TRANSPARENTBLT",
    118: "GRADIENTFILL", 119: "SETLINKEDUFIS", 120: "SETTEXTJUSTIFICATION", 121: "COLORMATCHTOTARGETW",
    122: "CREATECOLORSPACEW"}
# records that change nothing a picture shows (palettes, colour management, mapper flags, the meta region...)
NO_EFFECT = {13, 16, 21, 23, 28, 48, 49, 50, 51, 52, 65, 98, 99, 100, 101, 104, 109, 111, 112, 113, 119, 120, 121,
             122, 14, 1}
STOCK_BRUSH = {0: (255, 255, 255), 1: (192, 192, 192), 2: (128, 128, 128), 3: (64, 64, 64), 4: (0, 0, 0), 18: (255, 255, 255)}


def color(v: int) -> tuple:
    return (v & 255, (v >> 8) & 255, (v >> 16) & 255)


def header(data: bytes) -> dict:
    if len(data) < 88 or data[40:44] != b" EMF" or struct.unpack_from("<I", data, 0)[0] != 1:
        raise BookportError("This isn't an enhanced metafile (EMF)")
    size = struct.unpack_from("<I", data, 4)[0]
    bounds = struct.unpack_from("<4i", data, 8)
    frame = struct.unpack_from("<4i", data, 24)
    dev = struct.unpack_from("<2i", data, 72)
    mm = struct.unpack_from("<2i", data, 80)
    if dev[0] <= 0 or dev[1] <= 0 or mm[0] <= 0 or mm[1] <= 0:
        dev, mm = (96, 96), (25, 25)  # a damaged reference device: 96 dpi
    # device pixels to millimetres by szlMillimeters, as Windows plays it, not the finer szlMicrometers: LibreOffice's
    # exports (exact micrometres, rounded millimetres) land where Windows draws them only this way (SSIM 0.80 -> 0.95)
    mmx, mmy = mm[0] / dev[0], mm[1] / dev[1]
    fl, ft, fr, fb = frame
    if fr - fl <= 0 or fb - ft <= 0:  # no frame: the bounds, in device pixels
        bl, bt, br, bb = bounds
        if br - bl <= 0 or bb - bt <= 0:
            raise BookportError("This metafile has no size (empty frame and bounds)")
        fl, ft, fr, fb = bl * mmx * 100, bt * mmy * 100, (br + 1) * mmx * 100, (bb + 1) * mmy * 100
    return {"frame_mm": (fl / 100, ft / 100, fr / 100, fb / 100), "mm_per_px": (mmx, mmy), "size": size}


class Emf:
    def __init__(self, data: bytes, doc, notes: list[str] | None = None, skip_transforms: bool = False):
        self.data = data
        self.doc = doc
        hd = header(data)
        fl, ft, fr, fb = hd["frame_mm"]
        w, h = (fr - fl) * 72 / 25.4, (fb - ft) * 72 / 25.4
        if w > 14400 or h > 14400:  # PDF's largest page (200 inches): scale down
            k = 14400 / max(w, h)
            w, h = w * k, h * k
            mmx, mmy = hd["mm_per_px"][0] * k, hd["mm_per_px"][1] * k
            fl, ft = fl * k, ft * k
        else:
            mmx, mmy = hd["mm_per_px"]
        self.size = (w, h)
        self.canvas = Canvas(doc, (w, h), make_base(mmx, mmy, (fl, ft), h))
        self.counts: dict[str, int] = {}
        self.unhandled: dict[str, int] = {}
        self.player = Player(self.canvas, hd["mm_per_px"], self.counts)
        self.player.skip_transforms = skip_transforms
        self.objects: dict[int, object] = {}
        self.plus = None
        self.plus_draws = False  # EMF+ records draw: the EMF records beside them are skipped
        self.get_dc = False

    # ---- objects
    def select(self, h: int) -> None:
        p = self.player
        if h & 0x80000000:
            i = h & 0x7FFFFFFF
            if i in STOCK_BRUSH:
                p.s.brush = Brush("solid", STOCK_BRUSH[i])
            elif i == 5:
                p.s.brush = Brush("null")
            elif i in (6, 7, 19):
                p.s.pen = Pen(0, 0, (255, 255, 255) if i == 6 else (0, 0, 0))
            elif i == 8:
                p.s.pen = Pen(5)
            elif i in (10, 11, 16):
                p.s.font = LogFont(height=16, face="Courier New", pitch=1)
            elif i in (12, 13, 14, 17):
                p.s.font = LogFont(height=16 if i != 17 else -11, face="Arial" if i != 17 else "Segoe UI")
            return
        o = self.objects.get(h)
        if isinstance(o, Pen):
            p.s.pen = o
        elif isinstance(o, Brush):
            p.s.brush = o
        elif isinstance(o, LogFont):
            p.s.font = o

    def _dib(self, rec: bytes, off_bmi: int, cb_bmi: int, off_bits: int, cb_bits: int, usage: int = 0,
             keep_alpha: bool = False) -> Picture | None:
        if not cb_bmi or off_bmi + cb_bmi > len(rec):
            return None
        info = rec[off_bmi:off_bmi + cb_bmi]
        bits = rec[off_bits:off_bits + cb_bits]
        try:
            return decode(info, bits, usage, keep_alpha)
        except (ValueError, struct.error, IndexError, KeyError, ZeroDivisionError):
            self.player.count("damaged bitmap left out")
            return None

    # ---- playing
    def play(self) -> None:
        data = self.data
        off = 0
        n = len(data)
        while off + 8 <= n:
            typ, size = struct.unpack_from("<II", data, off)
            if size < 8 or off + size > n:
                if size < 8:
                    break
                size = n - off
            rec = data[off:off + size]
            off += size
            if typ == 14:
                break
            if typ == 70 and size >= 16 and rec[12:16] == b"EMF+":
                self._plus(rec)
                continue
            if self.plus_draws and not self.get_dc and typ != 1:
                continue
            try:
                self.record(typ, rec)
            except (struct.error, IndexError, ValueError, ZeroDivisionError, OverflowError) as e:
                self.player.count(f"damaged {NAMES.get(typ, typ)} record left out ({type(e).__name__})")

    def _plus(self, rec: bytes) -> None:
        from .emfplus import Plus
        if self.plus is None:
            self.plus = Plus(self)
        self.get_dc = False
        self.plus.records(rec[16:8 + 4 + struct.unpack_from("<I", rec, 8)[0]])

    def record(self, typ: int, r: bytes) -> None:
        p = self.player
        s = p.s
        u32 = lambda o: struct.unpack_from("<I", r, o)[0]
        i32 = lambda o: struct.unpack_from("<i", r, o)[0]
        if typ in (2, 3, 4, 5, 6, 85, 86, 87, 88, 89):
            count = u32(24)
            small = typ >= 85
            pts = _points(r, 28, count, small)
            kind = typ - 83 if small else typ
            if kind == 2:
                p.polybezier(pts)
            elif kind == 3:
                p.polygon([pts])
            elif kind == 4:
                p.polyline(pts)
            elif kind == 5:
                p.polybezier(pts, to=True)
            else:
                p.polyline(pts, to=True)
        elif typ in (7, 8, 90, 91):
            npolys, total = u32(24), u32(28)
            counts = struct.unpack_from(f"<{npolys}I", r, 32)
            pts = _points(r, 32 + 4 * npolys, total, typ >= 90)
            polys, k = [], 0
            for c in counts:
                polys.append(pts[k:k + c])
                k += c
            if typ in (8, 91):
                p.polygon(polys)
            else:
                p.polypolyline(polys)
        elif typ in (56, 92):
            count = u32(24)
            small = typ == 92
            pts = _points(r, 28, count, small)
            types = r[28 + count * (4 if small else 8):][:count]
            p.polydraw(pts, types)
        elif typ == 9:
            s.win_ext = (i32(8), i32(12))
        elif typ == 10:
            s.win_org = (i32(8), i32(12))
        elif typ == 11:
            s.vp_ext = (i32(8), i32(12))
        elif typ == 12:
            s.vp_org = (i32(8), i32(12))
        elif typ in (31, 32):
            xn, xd, yn, yd = i32(8), i32(12), i32(16), i32(20)
            if xd and yd:
                if typ == 31:
                    s.vp_ext = (s.vp_ext[0] * xn / xd, s.vp_ext[1] * yn / yd)
                else:
                    s.win_ext = (s.win_ext[0] * xn / xd, s.win_ext[1] * yn / yd)
        elif typ == 15:
            p.set_pixel(i32(8), i32(12), color(u32(16)))
        elif typ == 17:
            p.set_map_mode(u32(8))
        elif typ == 18:
            s.bk_mode = u32(8)
        elif typ == 19:
            s.fill_mode = u32(8)
        elif typ == 20:
            s.rop2 = u32(8)
        elif typ == 22:
            s.text_align = u32(8)
        elif typ == 24:
            s.text_color = color(u32(8))
        elif typ == 25:
            s.bk_color = color(u32(8))
        elif typ == 26:
            p.offset_clip(i32(8), i32(12))
        elif typ == 27:
            p.move_to(i32(8), i32(12))
        elif typ in (29, 30):
            p.clip_rect(i32(8), i32(12), i32(16), i32(20), exclude=typ == 29)
        elif typ == 33:
            p.save()
        elif typ == 34:
            p.restore(i32(8))
        elif typ == 35:
            p.set_world(struct.unpack_from("<6f", r, 8))
        elif typ == 36:
            p.modify_world(struct.unpack_from("<6f", r, 8), u32(32))
        elif typ == 37:
            self.select(u32(8))
        elif typ == 38:
            style, width, c = u32(12), i32(16), u32(24)
            if style & 15 in (1, 2, 3, 4) and width > 1:
                style = style & ~15  # CreatePen: a styled pen wider than one unit is solid
            self.objects[u32(8)] = Pen(style & 0xFFFF0F, float(width), color(c), None, False)
        elif typ == 95:
            style, width, bstyle, c = u32(28), u32(32), u32(36), u32(40)
            nstyle = u32(48)
            dashes = list(struct.unpack_from(f"<{nstyle}I", r, 52)) if nstyle else None
            geometric = bool(style & 0x10000)
            if bstyle == 1:
                style = (style & ~15) | 5
            self.objects[u32(8)] = Pen(style, float(width), color(c), dashes, geometric)
        elif typ == 39:
            st, c, hatch = u32(12), u32(16), u32(20)
            if st == 1:
                b = Brush("null")
            elif st == 2:
                b = Brush("hatch", color(c), hatch)
            else:
                b = Brush("solid", color(c))
            self.objects[u32(8)] = b
        elif typ in (93, 94):
            usage = u32(12)
            pic = self._dib(r, u32(16), u32(20), u32(24), u32(28), usage)
            if pic is not None and typ == 94:
                pic.mono = False
            self.objects[u32(8)] = Brush("bitmap", (0, 0, 0), 0, pic) if pic else Brush("solid", (0, 0, 0))
        elif typ == 40:
            self.objects.pop(u32(8), None)
        elif typ == 82:
            self.objects[u32(8)] = _logfont(r, 12)
        elif typ == 41:
            p.angle_arc(i32(8), i32(12), u32(16), *struct.unpack_from("<2f", r, 20))
        elif typ == 42:
            p.ellipse(i32(8), i32(12), i32(16), i32(20))
        elif typ == 43:
            p.rectangle(i32(8), i32(12), i32(16), i32(20))
        elif typ == 44:
            p.round_rect(i32(8), i32(12), i32(16), i32(20), i32(24), i32(28))
        elif typ in (45, 46, 47, 55):
            kind = {45: "arc", 46: "chord", 47: "pie", 55: "arcto"}[typ]
            p.arc(kind, *struct.unpack_from("<8i", r, 8))
        elif typ == 54:
            p.line_to(i32(8), i32(12))
        elif typ == 57:
            s.arc_ccw = u32(8) != 2
        elif typ == 58:
            v = struct.unpack_from("<f", r, 8)[0]
            s.miter = v if math.isfinite(v) and 1 <= v < 1e6 else float(u32(8)) or 10.0
        elif typ == 59:
            p.begin_path()
        elif typ == 60:
            p.end_path()
        elif typ == 61:
            p.close_figure()
        elif typ == 62:
            p.fill_path(False, True)
        elif typ == 63:
            p.fill_path(True, True)
        elif typ == 64:
            p.fill_path(True, False)
        elif typ == 66:
            self._widen()
        elif typ == 67:
            p.select_clip_path(u32(8))
        elif typ == 68:
            p.abort_path()
        elif typ == 70:
            pass  # a comment (public GDIC comments group records; nothing to draw)
        elif typ in (71, 72, 73, 74):
            cb = u32(24)
            start = {71: 32, 72: 40, 73: 28, 74: 28}[typ]
            rects = self._region(r, start, cb, logical=True)
            if typ == 71:
                p.paint_region(rects, self._brush(u32(28)))
            elif typ == 72:
                p.frame_region(rects, self._brush(u32(28)), i32(32), i32(36))
            elif typ == 73:
                p.invert_region(rects)
            else:
                p.paint_region(rects, None)
        elif typ == 75:
            cb, mode = u32(8), u32(12)
            rects = self._region(r, 16, cb, logical=False) if cb else None
            p.clip_region(rects, mode)
        elif typ in (76, 77, 78):
            self._bitblt(typ, r)
        elif typ == 79:
            self._plgblt(r)
        elif typ == 80:
            self._setdibits(r)
        elif typ == 81:
            self._stretchdibits(r)
        elif typ in (114, 116):
            self._alphablend(typ, r)
        elif typ == 118:
            self._gradient(r)
        elif typ in (83, 84):
            self._ext_text(r, 36, typ == 84, u32(24))
        elif typ in (96, 97):
            n = u32(36)
            for k in range(n):
                self._ext_text(r, 40 + 40 * k, typ == 97, u32(24))
        elif typ == 108:
            self._small_text(r)
        elif typ == 115:
            if u32(8) & 1:
                p.count("right-to-left layout (SETLAYOUT) drawn left to right")
        elif typ in NO_EFFECT:
            pass
        else:
            name = NAMES.get(typ, f"record {typ}")
            self.unhandled[name] = self.unhandled.get(name, 0) + 1

    def _brush(self, h: int) -> Brush | None:
        if h & 0x80000000:
            i = h & 0x7FFFFFFF
            return Brush("null") if i == 5 else Brush("solid", STOCK_BRUSH.get(i, (0, 0, 0)))
        o = self.objects.get(h)
        return o if isinstance(o, Brush) else None

    def _region(self, r: bytes, start: int, cb: int, logical: bool) -> list:
        if cb < 32:
            return []
        n = struct.unpack_from("<I", r, start + 8)[0]
        n = min(n, (len(r) - start - 32) // 16)
        rects = [struct.unpack_from("<4i", r, start + 32 + 16 * k) for k in range(n)]
        if not logical:
            return [tuple(float(v) for v in q) for q in rects]
        out = []
        for l, t, rr, b in rects:
            rect, _outline = self.player._rect_device(l, t, rr, b)
            if rect is not None:
                out.append(rect)
        return out

    def _widen(self) -> None:
        """WidenPath: the path becomes what stroking it with the pen covers; FillPath then paints that with the
        brush. Kept as the path with a note that it is stroked in the brush's colour."""
        p = self.player
        if p.done_path:
            self.player.count("WIDENPATH drawn as a stroke")
            p.done_path = ("widened", p.done_path)

    def _bitblt(self, typ: int, r: bytes) -> None:
        x, y, cx, cy, rop, xs, ys = struct.unpack_from("<4iI2i", r, 24)
        xform = struct.unpack_from("<6f", r, 52)
        usage, off_bmi, cb_bmi, off_bits, cb_bits = struct.unpack_from("<5I", r, 80)
        if typ == 77:
            sw, sh = struct.unpack_from("<2i", r, 100)
        else:
            sw, sh = cx, cy
        if typ == 78:
            self.player.count("MASKBLT drawn without its mask")
        pic = self._dib(r, off_bmi, cb_bmi, off_bits, cb_bits, usage)
        sx0 = xform[0] * xs + xform[2] * ys + xform[4]
        sy0 = xform[1] * xs + xform[3] * ys + xform[5]
        src = (sx0, sy0, sw * xform[0] if xform[0] else sw, sh * xform[3] if xform[3] else sh) if pic else None
        self.player.blt(pic, (x, y, cx, cy), src, rop)

    def _plgblt(self, r: bytes) -> None:
        pts = struct.unpack_from("<6i", r, 24)
        xs, ys, cx, cy = struct.unpack_from("<4i", r, 48)
        usage, off_bmi, cb_bmi, off_bits, cb_bits = struct.unpack_from("<5I", r, 92)
        pic = self._dib(r, off_bmi, cb_bmi, off_bits, cb_bits, usage)
        if pic is not None:
            pic = crop(pic, xs, ys, cx, cy)
        if pic is None:
            return
        if struct.unpack_from("<I", r, 136)[0]:  # cbBitsMask: the mask is not applied
            self.player.count("PLGBLT drawn without its mask")
        p = self.player
        m = p.matrix()
        corners = (p.pt(pts[0], pts[1], m), p.pt(pts[2], pts[3], m), p.pt(pts[4], pts[5], m))
        p.apply_clip()
        self.canvas.image(pic, corners)

    def _setdibits(self, r: bytes) -> None:
        x, y, xs, ys, cx, cy, off_bmi, cb_bmi, off_bits, cb_bits, usage, _start, _scans = struct.unpack_from("<6i7I", r, 24)
        pic = self._dib(r, off_bmi, cb_bmi, off_bits, cb_bits, usage)
        if pic is None:
            return
        m = self.player.mapping()
        sx, sy = abs(m[0]) or 1.0, abs(m[3]) or 1.0
        top = pic.height - ys - cy if _bottom_up(r, off_bmi) else ys
        self.player.blt(pic, (x, y, cx / sx, cy / sy), (xs, top, cx, cy), 0x00CC0020)

    def _stretchdibits(self, r: bytes) -> None:
        x, y, xs, ys, sw, sh = struct.unpack_from("<6i", r, 24)
        off_bmi, cb_bmi, off_bits, cb_bits, usage, rop = struct.unpack_from("<6I", r, 48)
        cx, cy = struct.unpack_from("<2i", r, 72)
        pic = self._dib(r, off_bmi, cb_bmi, off_bits, cb_bits, usage)
        if pic is None and (rop >> 16) & 0xFF in (0xCC, 0x33, 0x88, 0xEE, 0x66):
            return
        src = None
        if pic is not None:
            top = pic.height - ys - sh if _bottom_up(r, off_bmi) else ys
            src = (xs, top, sw, sh)
        self.player.blt(pic, (x, y, cx, cy), src, rop)

    def _alphablend(self, typ: int, r: bytes) -> None:
        x, y, cx, cy = struct.unpack_from("<4i", r, 24)
        fn = struct.unpack_from("<I", r, 40)[0]
        xs, ys = struct.unpack_from("<2i", r, 44)
        xform = struct.unpack_from("<6f", r, 52)
        usage, off_bmi, cb_bmi, off_bits, cb_bits = struct.unpack_from("<5I", r, 80)
        sw, sh = struct.unpack_from("<2i", r, 100)
        p = self.player
        if typ == 114:
            const = ((fn >> 16) & 255) / 255
            per_pixel = bool((fn >> 24) & 1)
            pic = self._dib(r, off_bmi, cb_bmi, off_bits, cb_bits, usage, keep_alpha=per_pixel)
            if pic is None:
                return
            if per_pixel and pic.alpha is not None and pic.rgb is not None:
                pic = _unpremultiply(pic)
            p.blt(pic, (x, y, cx, cy), (xs + xform[4], ys + xform[5], sw, sh), 0x00CC0020, alpha=const)
        else:
            pic = self._dib(r, off_bmi, cb_bmi, off_bits, cb_bits, usage)
            if pic is None or pic.rgb is None:
                return
            key = bytes(color(fn))
            rgb = pic.rgb
            alpha = bytes(0 if rgb[3 * i:3 * i + 3] == key else 255 for i in range(pic.width * pic.height))
            pic = Picture(pic.width, pic.height, rgb, alpha)
            p.blt(pic, (x, y, cx, cy), (xs, ys, sw, sh), 0x00CC0020)

    def _gradient(self, r: bytes) -> None:
        nv, nt, mode = struct.unpack_from("<3I", r, 24)
        verts = [struct.unpack_from("<2i4H", r, 36 + 16 * k) for k in range(nv)]
        off = 36 + 16 * nv
        p = self.player
        m = p.matrix()
        for k in range(nt):
            if mode in (0, 1):
                a, b = struct.unpack_from("<2I", r, off + 8 * k)
                if a >= nv or b >= nv:
                    continue
                va, vb = verts[a], verts[b]
                quad = p.pts([(va[0], va[1]), (vb[0], va[1]), (vb[0], vb[1]), (va[0], vb[1])], m)
                path = [("m", *quad[0]), ("l", *quad[1]), ("l", *quad[2]), ("l", *quad[3]), ("h",)]
                c0 = tuple(v >> 8 for v in va[2:5])
                c1 = tuple(v >> 8 for v in vb[2:5])
                p0 = quad[0]
                p1 = quad[1] if mode == 0 else quad[3]
                p.apply_clip()
                self.canvas.fill(path, False, ("linear", p0, p1, c0, c1))
            else:
                a, b, c = struct.unpack_from("<3I", r, off + 12 * k)
                if max(a, b, c) >= nv:
                    continue
                vs = [verts[a], verts[b], verts[c]]
                tri = p.pts([(v[0], v[1]) for v in vs], m)
                avg = tuple(sum(v[2 + j] >> 8 for v in vs) // 3 for j in range(3))
                p.apply_clip()
                self.canvas.fill([("m", *tri[0]), ("l", *tri[1]), ("l", *tri[2]), ("h",)], False, ("rgb", avg))
                p.count("gradient triangle drawn in its average colour")

    def _ext_text(self, r: bytes, at: int, wide: bool, gm: int) -> None:
        x, y, n, off_s, opts = struct.unpack_from("<2i3I", r, at)
        if opts & 0x100:  # ETO_NO_RECT: no rectangle
            rect = None
            off_dx = struct.unpack_from("<I", r, at + 20)[0]
        else:
            rect = struct.unpack_from("<4i", r, at + 20)
            off_dx = struct.unpack_from("<I", r, at + 36)[0]
        p = self.player
        if n > 100000:
            return
        dxn = n * (2 if opts & 0x2000 else 1)
        dx = list(struct.unpack_from(f"<{dxn}i", r, off_dx)) if off_dx and off_dx + 4 * dxn <= len(r) else None
        glyphs = None
        if wide:
            raw = r[off_s:off_s + 2 * n]
            if opts & ETO_GLYPH_INDEX:
                glyphs = list(struct.unpack_from(f"<{len(raw) // 2}H", raw))
                text = ""
            else:
                text = raw.decode("utf-16-le", "replace")
        else:
            text = decode_text(r[off_s:off_s + n], p.s.font.charset)
        if rect is not None and rect[2] <= rect[0] and rect[3] <= rect[1]:
            rect = None
        p.text_out(x, y, text, opts, rect, dx, glyphs, gm)

    def _small_text(self, r: bytes) -> None:
        x, y, n, opts, gm = struct.unpack_from("<2i3I", r, 8)
        at = 36
        rect = None
        if not opts & 0x100:
            rect = struct.unpack_from("<4i", r, at)
            at += 16
        if opts & 0x200:
            text = decode_text(r[at:at + n], self.player.s.font.charset)
        else:
            text = r[at:at + 2 * n].decode("utf-16-le", "replace")
        self.player.text_out(x, y, text, opts & ~0x300, rect, None, None, gm)


def _bottom_up(r: bytes, off_bmi: int) -> bool:
    size = struct.unpack_from("<I", r, off_bmi)[0]
    if size == 12:
        return True
    return struct.unpack_from("<i", r, off_bmi + 8)[0] > 0


def _unpremultiply(pic: Picture) -> Picture:
    rgb = bytearray(pic.rgb)
    a = pic.alpha
    for i, av in enumerate(a):
        if 0 < av < 255:
            for j in range(3):
                rgb[3 * i + j] = min(255, rgb[3 * i + j] * 255 // av)
    return Picture(pic.width, pic.height, bytes(rgb), a)


def _points(r: bytes, at: int, count: int, small: bool) -> list:
    count = min(count, (len(r) - at) // (4 if small else 8))
    if small:
        v = struct.unpack_from(f"<{2 * count}h", r, at)
    else:
        v = struct.unpack_from(f"<{2 * count}i", r, at)
    return [(v[2 * k], v[2 * k + 1]) for k in range(count)]


def _logfont(r: bytes, at: int) -> LogFont:
    h, w, esc, _orient, weight = struct.unpack_from("<5i", r, at)
    italic, underline, strike, charset, _o, _c, _q, pitch = struct.unpack_from("<8B", r, at + 20)
    face = r[at + 28:at + 28 + 64].decode("utf-16-le", "replace").split("\0")[0]
    return LogFont(float(h), float(w), float(esc), weight, bool(italic), bool(underline), bool(strike), charset, pitch,
                   face)


def convert(data: bytes, doc, notes: list[str], skip_transforms: bool = False) -> tuple[float, float]:
    e = Emf(data, doc, notes, skip_transforms)
    e.play()
    doc.add_page(e.canvas.finish(), e.size)
    report(e, notes)
    return e.size


def report(e, notes: list[str]) -> None:
    for kind, k in sorted(e.counts.items()):
        notes.append(f"{kind}: {k}")
    if e.unhandled:
        notes.append("Records not drawn: " + ", ".join(f"{name} x{k}" for name, k in sorted(e.unhandled.items())))
    plus = getattr(e, "plus", None)
    if plus is not None and plus.unhandled:
        notes.append("EMF+ records not drawn: " + ", ".join(f"{name} x{k}" for name, k in sorted(plus.unhandled.items())))
    if e.canvas.fonts.missing:
        notes.append("Fonts not on this system, drawn with a similar one: " + ", ".join(sorted(e.canvas.fonts.missing)))


__all__ = ["Emf", "R", "convert", "header"]
