"""Windows metafiles ([MS-WMF]): the placeable header (the picture's box and its units an inch) when there is one,
then each record played on the GDI state (gdi.Player). The window the records set maps onto the page, as Windows
plays a placeable WMF into its box; device space is the page in points."""

from __future__ import annotations

import codecs
import struct

from ..errors import BookportError
from .canvas import Canvas
from .dib import decode, header_size
from .gdi import CODEPAGES, MM_ANISOTROPIC, MM_ISOTROPIC, Brush, LogFont, Pen, Player

NAMES = {
    0x0000: "EOF", 0x001E: "SAVEDC", 0x0035: "REALIZEPALETTE", 0x0037: "SETPALENTRIES", 0x00F7: "CREATEPALETTE",
    0x0102: "SETBKMODE", 0x0103: "SETMAPMODE", 0x0104: "SETROP2", 0x0105: "SETRELABS", 0x0106: "SETPOLYFILLMODE",
    0x0107: "SETSTRETCHBLTMODE", 0x0108: "SETTEXTCHAREXTRA", 0x0127: "RESTOREDC", 0x012A: "INVERTREGION",
    0x012B: "PAINTREGION", 0x012C: "SELECTCLIPREGION", 0x012D: "SELECTOBJECT", 0x012E: "SETTEXTALIGN",
    0x0139: "RESIZEPALETTE", 0x0142: "DIBCREATEPATTERNBRUSH", 0x01F0: "DELETEOBJECT", 0x01F9: "CREATEPATTERNBRUSH",
    0x0201: "SETBKCOLOR", 0x0209: "SETTEXTCOLOR", 0x020A: "SETTEXTJUSTIFICATION", 0x020B: "SETWINDOWORG",
    0x020C: "SETWINDOWEXT", 0x020D: "SETVIEWPORTORG", 0x020E: "SETVIEWPORTEXT", 0x020F: "OFFSETWINDOWORG",
    0x0211: "OFFSETVIEWPORTORG", 0x0213: "LINETO", 0x0214: "MOVETO", 0x0220: "OFFSETCLIPRGN", 0x0228: "FILLREGION",
    0x0231: "SETMAPPERFLAGS", 0x0234: "SELECTPALETTE", 0x02FA: "CREATEPENINDIRECT", 0x02FB: "CREATEFONTINDIRECT",
    0x02FC: "CREATEBRUSHINDIRECT", 0x0324: "POLYGON", 0x0325: "POLYLINE", 0x0410: "SCALEWINDOWEXT",
    0x0412: "SCALEVIEWPORTEXT", 0x0415: "EXCLUDECLIPRECT", 0x0416: "INTERSECTCLIPRECT", 0x0418: "ELLIPSE",
    0x0419: "FLOODFILL", 0x041B: "RECTANGLE", 0x041F: "SETPIXEL", 0x0429: "FRAMEREGION", 0x0436: "ANIMATEPALETTE",
    0x0521: "TEXTOUT", 0x0538: "POLYPOLYGON", 0x0548: "EXTFLOODFILL", 0x061C: "ROUNDRECT", 0x061D: "PATBLT",
    0x0626: "ESCAPE", 0x06FF: "CREATEREGION", 0x0817: "ARC", 0x081A: "PIE", 0x0830: "CHORD", 0x0922: "BITBLT",
    0x0940: "DIBBITBLT", 0x0A32: "EXTTEXTOUT", 0x0B23: "STRETCHBLT", 0x0B41: "DIBSTRETCHBLT", 0x0D33: "SETDIBTODEV",
    0x0F43: "STRETCHDIB"}
# records that change nothing a picture shows (palettes, mapper flags, escapes such as comments and Office's
# embedded EMF, which Windows doesn't draw when it plays a WMF)
NO_EFFECT = {0x0035, 0x0037, 0x00F7, 0x0105, 0x0107, 0x0139, 0x0231, 0x0234, 0x0436, 0x0626, 0x020A}
PLACEABLE = b"\xd7\xcd\xc6\x9a"


def color(v: int) -> tuple:
    return (v & 255, (v >> 8) & 255, (v >> 16) & 255)


def box(data: bytes) -> tuple[tuple[float, float, float, float], int, int]:
    """((left, top, right, bottom) in logical units, units an inch (0: not given), offset of the META_HEADER)."""
    if data[:4] == PLACEABLE:
        if len(data) < 40:
            raise BookportError("This WMF file is cut short")
        l, t, r, b, inch = struct.unpack_from("<4hH", data, 6)
        if r != l and b != t:
            return (l, t, r, b), inch, 22
        start = 22
    else:
        start = 0
    org, ext = (0, 0), None
    off = start + 18
    while off + 6 <= len(data):
        size, fn = struct.unpack_from("<IH", data, off)
        if size < 3:
            break
        if fn == 0x020B:
            y, x = struct.unpack_from("<hh", data, off + 6)
            org = (x, y)
        elif fn == 0x020C and ext is None:
            y, x = struct.unpack_from("<hh", data, off + 6)
            ext = (x, y)
        off += 2 * size
    if not ext or not ext[0] or not ext[1]:
        raise BookportError("This WMF file has no size (no placeable header and no window extent)")
    return (org[0], org[1], org[0] + ext[0], org[1] + ext[1]), 0, start


class Wmf:
    def __init__(self, data: bytes, doc, notes: list[str] | None = None, skip_transforms: bool = False):
        self.data = data
        bbox, inch, self.start = box(data)
        l, t, r, b = bbox
        lw, lh = abs(r - l), abs(b - t)
        if inch:
            w, h = lw / inch * 72, lh / inch * 72
        else:  # no units: the long side 6 inches or its pixels at 96 dpi, whichever is smaller
            k = min(432 / max(lw, lh), 0.75)
            w, h = lw * k, lh * k
        if w > 14400 or h > 14400:
            k = 14400 / max(w, h)
            w, h = w * k, h * k
        self.size = (w, h)
        self.canvas = Canvas(doc, (w, h), (1.0, 0.0, 0.0, -1.0, 0.0, h))
        self.counts: dict[str, int] = {}
        self.unhandled: dict[str, int] = {}
        p = self.player = Player(self.canvas, (25.4 / 72, 25.4 / 72), self.counts)
        p.skip_transforms = skip_transforms
        s = p.s
        s.map_mode = MM_ANISOTROPIC
        s.win_org, s.win_ext = (l, t), (r - l, b - t)
        s.vp_org, s.vp_ext = (0.0, 0.0), (w, h)
        if skip_transforms:  # the control: logical units drawn as points
            s.win_ext, s.vp_ext = (1.0, 1.0), (1.0, 1.0)
        self.objects: list = []

    def add(self, o) -> None:
        for i, v in enumerate(self.objects):
            if v is None:
                self.objects[i] = o
                return
        self.objects.append(o)

    def obj(self, i: int):
        return self.objects[i] if 0 <= i < len(self.objects) else None

    def play(self) -> None:
        data = self.data
        off = self.start
        if off + 18 > len(data):
            raise BookportError("This WMF file is cut short")
        typ, hsize = struct.unpack_from("<HH", data, off)
        if typ not in (1, 2) or hsize != 9:
            raise BookportError("This isn't a Windows metafile (bad WMF header)")
        off += 18
        n = len(data)
        while off + 6 <= n:
            size, fn = struct.unpack_from("<IH", data, off)
            if size < 3:
                break
            end = min(n, off + 2 * size)
            rec = data[off + 6:end]
            off = end
            if fn == 0:
                break
            try:
                self.record(fn, rec, size)
            except (struct.error, IndexError, ValueError, ZeroDivisionError, OverflowError) as e:
                self.player.count(f"damaged {NAMES.get(fn, hex(fn))} record left out ({type(e).__name__})")

    def record(self, fn: int, r: bytes, size: int) -> None:
        p = self.player
        s = p.s
        h = lambda k: struct.unpack_from("<h", r, 2 * k)[0]
        if fn == 0x020B:
            s.win_org = (h(1), h(0))
        elif fn == 0x020C:
            s.win_ext = (h(1), h(0))
        elif fn == 0x020D:
            s.vp_org = (h(1), h(0))
        elif fn == 0x020E:
            s.vp_ext = (h(1), h(0))
        elif fn == 0x020F:
            s.win_org = (s.win_org[0] + h(1), s.win_org[1] + h(0))
        elif fn == 0x0211:
            s.vp_org = (s.vp_org[0] + h(1), s.vp_org[1] + h(0))
        elif fn in (0x0410, 0x0412):
            yd, yn, xd, xn = h(0), h(1), h(2), h(3)
            if xd and yd:
                if fn == 0x0410:
                    s.win_ext = (s.win_ext[0] * xn / xd, s.win_ext[1] * yn / yd)
                else:
                    s.vp_ext = (s.vp_ext[0] * xn / xd, s.vp_ext[1] * yn / yd)
        elif fn == 0x0103:
            mode = h(0)
            if mode in (MM_ISOTROPIC, MM_ANISOTROPIC):
                s.map_mode = mode
            elif mode != MM_ANISOTROPIC:
                p.count("WMF mapping mode other than the window's (kept as the window)")
        elif fn == 0x0102:
            s.bk_mode = h(0)
        elif fn == 0x0104:
            s.rop2 = h(0)
        elif fn == 0x0106:
            s.fill_mode = h(0)
        elif fn == 0x0108:
            s.text_extra = h(0)
        elif fn == 0x012E:
            s.text_align = struct.unpack_from("<H", r, 0)[0]
        elif fn == 0x0201:
            s.bk_color = color(struct.unpack_from("<I", r, 0)[0])
        elif fn == 0x0209:
            s.text_color = color(struct.unpack_from("<I", r, 0)[0])
        elif fn == 0x001E:
            p.save()
        elif fn == 0x0127:
            p.restore(h(0))
        elif fn == 0x0214:
            p.move_to(h(1), h(0))
        elif fn == 0x0213:
            p.line_to(h(1), h(0))
        elif fn == 0x041B:
            p.rectangle(h(3), h(2), h(1), h(0))
        elif fn == 0x0418:
            p.ellipse(h(3), h(2), h(1), h(0))
        elif fn == 0x061C:
            p.round_rect(h(5), h(4), h(3), h(2), h(1), h(0))
        elif fn in (0x0817, 0x081A, 0x0830):
            kind = {0x0817: "arc", 0x081A: "pie", 0x0830: "chord"}[fn]
            p.arc(kind, h(7), h(6), h(5), h(4), h(3), h(2), h(1), h(0))
        elif fn in (0x0324, 0x0325):
            n = h(0)
            pts = [(h(1 + 2 * k), h(2 + 2 * k)) for k in range(min(n, (len(r) - 2) // 4))]
            if fn == 0x0324:
                p.polygon([pts])
            else:
                p.polyline(pts)
        elif fn == 0x0538:
            npoly = h(0)
            counts = [h(1 + k) for k in range(npoly)]
            k = 1 + npoly
            polys = []
            for c in counts:
                polys.append([(h(k + 2 * j), h(k + 2 * j + 1)) for j in range(c)])
                k += 2 * c
            p.polygon(polys)
        elif fn == 0x041F:
            p.set_pixel(h(3), h(2), color(struct.unpack_from("<I", r, 0)[0]))
        elif fn == 0x02FA:
            style = struct.unpack_from("<H", r, 0)[0]
            width = h(1)
            if style & 15 in (1, 2, 3, 4) and width > 1:
                style &= ~15
            self.add(Pen(style, float(width), color(struct.unpack_from("<I", r, 6)[0]), None, False))
        elif fn == 0x02FC:
            st = struct.unpack_from("<H", r, 0)[0]
            c = color(struct.unpack_from("<I", r, 2)[0])
            hatch = struct.unpack_from("<H", r, 6)[0]
            self.add(Brush("null") if st == 1 else Brush("hatch", c, hatch) if st == 2 else Brush("solid", c))
        elif fn == 0x0142:
            st, usage = struct.unpack_from("<HH", r, 0)
            pic = self._packed(r[4:], usage)
            if pic is not None:
                pic.mono = pic.mono and st == 3
            self.add(Brush("bitmap", (0, 0, 0), 0, pic) if pic else Brush("solid", (0, 0, 0)))
        elif fn == 0x01F9:
            p.count("old-style pattern brush drawn grey")
            self.add(Brush("solid", (128, 128, 128)))
        elif fn == 0x02FB:
            self.add(self._font(r))
        elif fn == 0x06FF:
            self.add(("region", self._region(r)))
        elif fn == 0x00F7:
            self.add(("palette",))
        elif fn == 0x012D:
            o = self.obj(struct.unpack_from("<H", r, 0)[0])
            if isinstance(o, Pen):
                s.pen = o
            elif isinstance(o, Brush):
                s.brush = o
            elif isinstance(o, LogFont):
                s.font = o
            elif isinstance(o, tuple) and o[0] == "region":
                p.clip_region(self._device(o[1]), 5)
        elif fn == 0x012C:
            o = self.obj(struct.unpack_from("<H", r, 0)[0])
            p.clip_region(self._device(o[1]) if isinstance(o, tuple) and o[0] == "region" else None, 5)
        elif fn == 0x01F0:
            i = struct.unpack_from("<H", r, 0)[0]
            if 0 <= i < len(self.objects):
                self.objects[i] = None
        elif fn in (0x0415, 0x0416):
            p.clip_rect(h(3), h(2), h(1), h(0), exclude=fn == 0x0415)
        elif fn == 0x0220:
            p.offset_clip(h(1), h(0))
        elif fn in (0x0228, 0x0429, 0x012B, 0x012A):
            o = self.obj(struct.unpack_from("<H", r, 0)[0])
            rects = self._device(o[1]) if isinstance(o, tuple) and o[0] == "region" else []
            if fn == 0x0228:
                b = self.obj(struct.unpack_from("<H", r, 2)[0])
                p.paint_region(rects, b if isinstance(b, Brush) else None)
            elif fn == 0x0429:
                b = self.obj(struct.unpack_from("<H", r, 2)[0])
                if isinstance(b, Brush):
                    p.frame_region(rects, b, h(3), h(2))
            elif fn == 0x012B:
                p.paint_region(rects, None)
            else:
                p.invert_region(rects)
        elif fn == 0x0521:
            n = h(0)
            raw = r[2:2 + n]
            k = 1 + (n + 1) // 2
            p.text_out(h(k + 1), h(k), self._decode(raw, None)[0])
        elif fn == 0x0A32:
            self._ext_text(r)
        elif fn == 0x061D:
            rop = struct.unpack_from("<I", r, 0)[0]
            ht, wd, y, x = h(2), h(3), h(4), h(5)
            p.blt(None, (x, y, wd, ht), None, rop)
        elif fn == 0x0F43:
            rop = struct.unpack_from("<I", r, 0)[0]
            usage = h(2)
            sh, sw, ys, xs, dh, dw, yd, xd = (h(3 + k) for k in range(8))
            pic = self._packed(r[22:], usage)
            if pic is not None:
                src = (xs, pic.height - ys - sh if self._bottom_up(r[22:]) else ys, sw, sh)
                p.blt(pic, (xd, yd, dw, dh), src, rop)
            else:
                p.blt(None, (xd, yd, dw, dh), None, rop)
        elif fn == 0x0B41:
            rop = struct.unpack_from("<I", r, 0)[0]
            if size == (fn >> 8) + 3:
                sh, sw, ys, xs, _res, dh, dw, yd, xd = (h(2 + k) for k in range(9))
                p.blt(None, (xd, yd, dw, dh), None, rop)
            else:
                sh, sw, ys, xs, dh, dw, yd, xd = (h(2 + k) for k in range(8))
                pic = self._packed(r[20:], 0)
                p.blt(pic, (xd, yd, dw, dh), (xs, ys, sw, sh) if pic else None, rop)
        elif fn == 0x0940:
            rop = struct.unpack_from("<I", r, 0)[0]
            if size == (fn >> 8) + 3:
                ys, xs, _res, ht, wd, yd, xd = (h(2 + k) for k in range(7))
                p.blt(None, (xd, yd, wd, ht), None, rop)
            else:
                ys, xs, ht, wd, yd, xd = (h(2 + k) for k in range(6))
                pic = self._packed(r[16:], 0)
                p.blt(pic, (xd, yd, wd, ht), (xs, ys, wd, ht) if pic else None, rop)
        elif fn == 0x0D33:
            usage, _scans, _start, yb, xb, ht, wd, yd, xd = (h(k) for k in range(9))
            pic = self._packed(r[18:], usage)
            if pic is not None:
                m = p.mapping()
                src = (xb, pic.height - yb - ht if self._bottom_up(r[18:]) else yb, wd, ht)
                p.blt(pic, (xd, yd, wd / (abs(m[0]) or 1), ht / (abs(m[3]) or 1)), src, 0x00CC0020)
        elif fn in NO_EFFECT:
            pass
        else:
            name = NAMES.get(fn, f"record {fn:#06x}")
            self.unhandled[name] = self.unhandled.get(name, 0) + 1

    @staticmethod
    def _bottom_up(dib: bytes) -> bool:
        size = struct.unpack_from("<I", dib, 0)[0]
        return size == 12 or struct.unpack_from("<i", dib, 8)[0] > 0

    def _packed(self, dib: bytes, usage: int):
        try:
            hs = header_size(dib)
            return decode(dib[:hs], dib[hs:], usage)
        except (ValueError, struct.error, IndexError, KeyError, ZeroDivisionError):
            self.player.count("damaged bitmap left out")
            return None

    @staticmethod
    def _font(r: bytes) -> LogFont:
        h, w, esc, _orient, weight = struct.unpack_from("<5h", r, 0)
        italic, underline, strike, charset, _o, _c, _q, pitch = struct.unpack_from("<8B", r, 10)
        raw = r[18:18 + 32].split(b"\0")[0]
        face = raw.decode(CODEPAGES.get(charset, "cp1252") if charset not in (2, 255) else "cp1252", "replace")
        return LogFont(float(h), float(w), float(esc), weight, bool(italic), bool(underline), bool(strike), charset,
                       pitch, face)

    def _region(self, r: bytes) -> list:
        """A WMF Region object: scans, each a band from top to bottom with left/right pairs (logical units)."""
        scans = struct.unpack_from("<H", r, 12)[0]
        off = 22
        rects = []
        for _ in range(scans):
            if off + 6 > len(r):
                break
            count, top, bottom = struct.unpack_from("<Hhh", r, off)
            off += 6
            for k in range(count // 2):
                left, right = struct.unpack_from("<hh", r, off + 4 * k)
                rects.append((left, top, right, bottom))
            off += 2 * count + 2
        return rects

    def _device(self, rects: list) -> list:
        out = []
        for l, t, r, b in rects:
            rect, _outline = self.player._rect_device(l, t, r, b)
            if rect is not None:
                out.append(rect)
        return out

    def _decode(self, raw: bytes, dx: list | None) -> tuple[str, list | None]:
        """8-bit text in the font's code page, with each character's advance (a double-byte character takes both
        bytes' advances)."""
        cs = self.player.s.font.charset
        enc = CODEPAGES.get(cs, "cp1252")
        if cs == 2:  # SYMBOL_CHARSET: the codes are the symbol font's own
            return "".join(chr(b) for b in raw), dx
        try:
            dec = codecs.getincrementaldecoder(enc)("replace")
        except LookupError:
            dec = codecs.getincrementaldecoder("cp1252")("replace")
        text, adv = [], []
        acc = 0
        for i, b in enumerate(raw):
            acc += dx[i] if dx and i < len(dx) else 0
            ch = dec.decode(bytes([b]))
            if ch:
                text.append(ch)
                adv.append(acc)
                acc = 0
        return "".join(text), (adv if dx else None)

    def _ext_text(self, r: bytes) -> None:
        y, x, n, opts = struct.unpack_from("<hhhH", r, 0)
        off = 8
        rect = None
        if opts & 6:
            l, t, rr, b = struct.unpack_from("<4h", r, off)
            rect = (l, t, rr, b)
            off += 8
        raw = r[off:off + n]
        off += n + (n & 1)
        dx = None
        if off + 2 * n <= len(r):
            dx = list(struct.unpack_from(f"<{n}h", r, off))
        text, adv = self._decode(raw, dx)
        self.player.text_out(x, y, text, opts, rect, adv)


def convert(data: bytes, doc, notes: list[str], skip_transforms: bool = False) -> tuple[float, float]:
    from .emf import report
    w = Wmf(data, doc, notes, skip_transforms)
    w.play()
    doc.add_page(w.canvas.finish(), w.size)
    report(w, notes)
    return w.size
