"""The GDI drawing state both metafile kinds play into ([MS-EMF] 3.1 and [MS-WMF] 3.1): mapping modes, window and
viewport, the world transform, pens, brushes, fonts, the current position, paths, clipping and saved states; and
the drawing calls (lines, poly-Beziers, polygons, rectangles, ellipses, arcs, chords, pies, regions, text and
bitmaps) as GDI defines them, painted on a Canvas in device space."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from ..ps.gstate import IDENTITY, arc_segments, invert, mul
from . import region as R
from .canvas import PX, Canvas, glyph_runs, scale_of
from .dib import Picture
from .shape import displayed, has_rtl, shape

# mapping modes ([MS-WMF] 2.1.1.16)
MM_TEXT, MM_LOMETRIC, MM_HIMETRIC, MM_LOENGLISH, MM_HIENGLISH, MM_TWIPS, MM_ISOTROPIC, MM_ANISOTROPIC = range(1, 9)
UNIT_MM = {MM_LOMETRIC: 0.1, MM_HIMETRIC: 0.01, MM_LOENGLISH: 0.254, MM_HIENGLISH: 0.0254, MM_TWIPS: 25.4 / 1440}
# text alignment and ExtTextOut options
TA_UPDATECP, TA_RIGHT, TA_CENTER, TA_BOTTOM, TA_BASELINE, TA_RTLREADING = 1, 2, 6, 8, 24, 256
ETO_OPAQUE, ETO_CLIPPED, ETO_GLYPH_INDEX, ETO_RTLREADING, ETO_PDY = 2, 4, 0x10, 0x80, 0x2000
# GDI's cosmetic dash patterns, in pixels (PS_DASH, PS_DOT, PS_DASHDOT, PS_DASHDOTDOT)
COSMETIC_DASHES = {1: [18, 6], 2: [3, 3], 3: [9, 6, 3, 6], 4: [9, 3, 3, 3, 3, 3]}
THIN = PX / 2  # a pen thinner than this (points: half a pixel at 96 dpi) is drawn one pixel wide, as GDI draws it
GEOMETRIC_DASHES = {1: [3, 1], 2: [1, 1], 3: [3, 1, 1, 1], 4: [3, 1, 1, 1, 1, 1]}
CODEPAGES = {0: "cp1252", 1: "cp1252", 2: "latin-1", 77: "mac_roman", 128: "cp932", 129: "cp949", 130: "johab",
             134: "gbk", 136: "big5", 161: "cp1253", 162: "cp1254", 163: "cp1258", 177: "cp1255", 178: "cp1256",
             186: "cp1257", 204: "cp1251", 222: "cp874", 238: "cp1250", 255: "cp437"}
# ROP2 mix modes drawn with a PDF blend mode: (blend, colour override)
ROP2 = {1: (None, (0, 0, 0)), 16: (None, (255, 255, 255)), 6: ("Difference", (255, 255, 255)), 7: ("Difference", None),
        9: ("Multiply", None), 15: ("Lighten", None), 14: ("Lighten", None)}


@dataclass
class Pen:
    style: int = 0  # PS_SOLID ... (low 4 bits), with the end cap, join and geometric bits
    width: float = 0.0
    color: tuple = (0, 0, 0)
    dashes: list | None = None  # PS_USERSTYLE
    geometric: bool = False

    @property
    def null(self) -> bool:
        return self.style & 15 == 5


@dataclass
class Brush:
    kind: str = "solid"  # solid, null, hatch, bitmap
    color: tuple = (255, 255, 255)
    hatch: int = 0
    pic: Picture | None = None


@dataclass
class LogFont:
    height: float = -12.0
    width: float = 0.0
    escapement: float = 0.0
    weight: int = 400
    italic: bool = False
    underline: bool = False
    strike: bool = False
    charset: int = 1
    pitch: int = 0
    face: str = "Arial"
    cache: dict = field(default_factory=dict, repr=False, compare=False)


@dataclass(frozen=True)
class Clip:
    rects: tuple | None = None  # a region (device rectangles), None: no region
    paths: tuple = ()  # paths in device space it is also kept inside: (path, even-odd)


NO_CLIP = Clip()


class DCState:
    __slots__ = ("arc_ccw", "bk_color", "bk_mode", "brush", "clip", "cp", "fill_mode", "font", "gm", "map_mode",
                 "miter", "pen", "rop2", "stretch", "text_align", "text_color", "text_extra", "vp_ext", "vp_org",
                 "win_ext", "win_org", "world")

    def __init__(self):
        self.map_mode = MM_TEXT
        self.win_org, self.win_ext = (0.0, 0.0), (1.0, 1.0)
        self.vp_org, self.vp_ext = (0.0, 0.0), (1.0, 1.0)
        self.world = IDENTITY
        self.gm = 1
        self.pen = Pen()
        self.brush = Brush()
        self.font = LogFont()
        self.text_color = (0, 0, 0)
        self.bk_color = (255, 255, 255)
        self.bk_mode = 2
        self.text_align = 0
        self.fill_mode = 1
        self.rop2 = 13
        self.stretch = 1
        self.arc_ccw = True
        self.miter = 10.0
        self.cp = (0.0, 0.0)
        self.clip = NO_CLIP
        self.text_extra = 0.0

    def copy(self) -> DCState:
        s = DCState.__new__(DCState)
        for k in DCState.__slots__:
            setattr(s, k, getattr(self, k))
        return s


class Player:
    """Plays GDI calls onto a Canvas. ``mm_per_unit``: millimetres per device unit (x, y)."""

    def __init__(self, canvas: Canvas, mm_per_unit: tuple[float, float], counts):
        self.canvas = canvas
        self.mm = mm_per_unit
        self.s = DCState()
        self.stack: list[DCState] = []
        self.path: list | None = None  # the path being recorded between BeginPath and EndPath
        self.in_path = False
        self.done_path: list | None = None  # the path after EndPath, for FillPath, StrokePath and SelectClipPath
        self.counts = counts
        self._clip_cache: dict = {}
        self.skip_transforms = False  # the measuring control: draw as if no mapping or world transform were set

    def count(self, kind: str) -> None:
        self.counts[kind] = self.counts.get(kind, 0) + 1

    # ---- coordinates
    def mapping(self):
        s = self.s
        mm = s.map_mode
        if mm == MM_TEXT:
            sx = sy = 1.0
        elif mm in UNIT_MM:
            u = UNIT_MM[mm]
            sx, sy = u / self.mm[0], -u / self.mm[1]
        else:
            wx, wy = s.win_ext
            vx, vy = s.vp_ext
            sx = vx / wx if wx else 1.0
            sy = vy / wy if wy else 1.0
            if mm == MM_ISOTROPIC:
                m = min(abs(sx), abs(sy))
                sx, sy = math.copysign(m, sx), math.copysign(m, sy)
        return (sx, 0.0, 0.0, sy, s.vp_org[0] - s.win_org[0] * sx, s.vp_org[1] - s.win_org[1] * sy)

    def matrix(self):
        """Logical to device."""
        if self.skip_transforms:
            return IDENTITY
        return mul(self.s.world, self.mapping())

    def pt(self, x: float, y: float, m=None):
        m = m or self.matrix()
        return (m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5])

    def pts(self, points, m=None) -> list:
        m = m or self.matrix()
        return [(m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]) for x, y in points]

    # ---- state records
    def save(self) -> None:
        self.stack.append(self.s.copy())

    def restore(self, n: int) -> None:
        if n < 0:
            k = -n
        else:
            k = len(self.stack) - n + 1
        if not 1 <= k <= len(self.stack):
            return
        for _ in range(k - 1):
            self.stack.pop()
        self.s = self.stack.pop()

    def set_map_mode(self, mode: int) -> None:
        if 1 <= mode <= 8:
            s = self.s
            if mode in (MM_ISOTROPIC, MM_ANISOTROPIC) and s.map_mode not in (MM_ISOTROPIC, MM_ANISOTROPIC):
                m = self.mapping()  # GDI keeps the scale the old mode had until the extents are set
                s.win_ext, s.vp_ext = (1.0, 1.0), (m[0], m[3])
            s.map_mode = mode

    def set_world(self, m) -> None:
        self.s.world = tuple(m)

    def modify_world(self, m, mode: int) -> None:
        s = self.s
        if mode == 1:
            s.world = IDENTITY
        elif mode == 2:
            s.world = mul(tuple(m), s.world)
        elif mode == 3:
            s.world = mul(s.world, tuple(m))
        elif mode == 4:
            s.world = tuple(m)

    # ---- painting helpers
    def brush_paint(self, brush: Brush | None = None):
        b = brush or self.s.brush
        s = self.s
        if b.kind == "null":
            return None
        if b.kind == "hatch":
            return ("hatch", b.hatch, b.color, s.bk_color if s.bk_mode == 2 else None)
        if b.kind == "bitmap" and b.pic is not None:
            if b.pic.mono:
                return ("bitmap", b.pic, s.text_color, s.bk_color)
            return ("bitmap", b.pic, None, None)
        return ("rgb", b.color)

    def _rop2(self, color):
        r = ROP2.get(self.s.rop2)
        if self.s.rop2 == 11:  # R2_NOP
            return None, None, True
        if r is None:
            if self.s.rop2 != 13:
                self.count("ROP2 mix mode drawn as copy")
            return None, color, False
        if r[0]:
            self.count("ROP2 mix mode as a blend mode")
        return r[0], r[1] or color, False

    def fill(self, path: list, evenodd: bool | None = None, brush: Brush | None = None) -> None:
        paint = self.brush_paint(brush)
        if paint is None or not path:
            return
        if evenodd is None:
            evenodd = self.s.fill_mode == 1
        blend, color, nop = self._rop2(paint[1] if paint[0] == "rgb" else None)
        if nop:
            return
        if paint[0] == "rgb" and color is not None:
            paint = ("rgb", color)
        self.apply_clip()
        self.canvas.fill(path, evenodd, paint, blend=blend)

    def pen_width(self, pen: Pen | None = None, m=None) -> float:
        """The pen's width in device units, 0 for one pixel."""
        p = pen or self.s.pen
        if p.width <= 0 or self.skip_transforms and not p.geometric:
            return 0.0
        w = p.width * scale_of(m or self.matrix())
        if not p.geometric and w * self.canvas.page_scale() < THIN:
            return 0.0  # a pen of one logical unit drawing less than a pixel or so: GDI draws one pixel
        return w

    def stroke(self, path: list, pen: Pen | None = None, m=None) -> None:
        p = pen or self.s.pen
        if p.null or not path:
            return
        blend, color, nop = self._rop2(p.color)
        if nop:
            return
        w = self.pen_width(p, m)
        st = p.style & 15
        cap = {0x000: 1, 0x100: 2, 0x200: 0}.get(p.style & 0xF00, 1)
        join = {0x0000: 1, 0x1000: 2, 0x2000: 0}.get(p.style & 0xF000, 1)
        dashes = None
        if st == 7 and p.dashes:  # PS_USERSTYLE
            unit = (w or 1.0) if not p.geometric else scale_of(m or self.matrix())
            dashes = [d * unit for d in p.dashes]
        elif st in COSMETIC_DASHES:
            if p.geometric:
                ww = max(w, 1e-6)
                dashes = [d * ww for d in GEOMETRIC_DASHES[st]]
            elif w <= 1.5:  # a cosmetic pen of one device pixel: dashes in pixels (wider pens draw solid)
                k = PX / max(self.canvas.page_scale(), 1e-9)  # a pixel of the screen it is shown on (96 dpi)
                dashes = [d * k for d in COSMETIC_DASHES[st]]
                cap = 0
        elif st == 6 and p.width > 1:  # PS_INSIDEFRAME: the shape helpers shrink by half the width
            pass
        if w == 0:
            cap, join = (0 if dashes else 1), 1
        self.apply_clip()
        self.canvas.stroke(path, color, w, cap, join, self.s.miter, dashes, blend=blend)

    def shape(self, path: list, closed: bool = True, fill: bool = True) -> None:
        """A figure: into the path being recorded, or filled with the brush and outlined with the pen."""
        if self.in_path:
            self.path.extend(path)
            return
        if closed and fill:
            self.fill(path)
        self.stroke(path)

    # ---- clipping
    def apply_clip(self) -> None:
        c = self.s.clip
        entries = self._clip_cache.get(id(c))
        if entries is None or entries[0] is not c:
            out = []
            if c.rects is not None:
                path = []
                for x0, y0, x1, y1 in c.rects:
                    path += [("m", x0, y0), ("l", x1, y0), ("l", x1, y1), ("l", x0, y1), ("h",)]
                out.append((self.canvas.to_page(path), False))
            for p, eo in c.paths:
                out.append((self.canvas.to_page(p), eo))
            entries = (c, tuple(out))
            self._clip_cache[id(c)] = entries
            if len(self._clip_cache) > 256:
                self._clip_cache.clear()
                self._clip_cache[id(c)] = entries
        self.canvas.set_clip(entries[1])

    def _rect_device(self, l, t, r, b):
        """A logical rectangle in device space: (x0, y0, x1, y1) when it stays a rectangle, else its outline."""
        m = self.matrix()
        p = self.pts([(l, t), (r, t), (r, b), (l, b)], m)
        if abs(m[1]) < 1e-9 and abs(m[2]) < 1e-9:
            xs, ys = [q[0] for q in p], [q[1] for q in p]
            return (min(xs), min(ys), max(xs), max(ys)), None
        return None, [("m", *p[0]), ("l", *p[1]), ("l", *p[2]), ("l", *p[3]), ("h",)]

    def clip_rect(self, l, t, r, b, exclude: bool) -> None:
        rect, outline = self._rect_device(min(l, r), min(t, b), max(l, r), max(t, b))
        c = self.s.clip
        if rect is not None:
            if exclude:
                base = list(c.rects) if c.rects is not None else [(-1e7, -1e7, 1e7, 1e7)]
                self.s.clip = Clip(tuple(R.combine(base, [rect], R.DIFF)), c.paths)
            else:
                base = list(c.rects) if c.rects is not None else None
                rects = [rect] if base is None else R.combine(base, [rect], R.AND)
                self.s.clip = Clip(tuple(rects), c.paths)
            return
        if exclude:
            big = [("m", -1e7, -1e7), ("l", 1e7, -1e7), ("l", 1e7, 1e7), ("l", -1e7, 1e7), ("h",)]
            self.s.clip = Clip(c.rects, c.paths + ((big + outline, True),))
        else:
            self.s.clip = Clip(c.rects, c.paths + ((outline, False),))

    def clip_region(self, rects: list | None, mode: int) -> None:
        """A region in device space combined with the clip (None: the whole picture, for RGN_COPY a reset)."""
        c = self.s.clip
        if mode == R.COPY:
            self.s.clip = NO_CLIP if rects is None else Clip(tuple(rects), ())
            return
        if rects is None:
            return
        if c.paths:
            self.count("clip region combined with a clip path (kept as the region)")
        base = list(c.rects) if c.rects is not None else None
        if base is None:
            if mode == R.AND:
                out = rects
            elif mode == R.DIFF:
                out = R.combine([(-1e7, -1e7, 1e7, 1e7)], rects, R.DIFF)
            else:  # OR / XOR with everything: everything (XOR: all but the region)
                out = None if mode == R.OR else R.combine([(-1e7, -1e7, 1e7, 1e7)], rects, R.DIFF)
        else:
            out = R.combine(base, rects, mode)
        self.s.clip = Clip(tuple(out) if out is not None else None, c.paths if mode in (R.AND, R.DIFF) else ())

    def clip_path(self, path: list, mode: int, evenodd: bool) -> None:
        c = self.s.clip
        if mode == R.COPY:
            self.s.clip = Clip(None, ((path, evenodd),))
        elif mode == R.AND:
            self.s.clip = Clip(c.rects, c.paths + ((path, evenodd),))
        elif mode == R.DIFF:
            big = [("m", -1e7, -1e7), ("l", 1e7, -1e7), ("l", 1e7, 1e7), ("l", -1e7, 1e7), ("h",)]
            self.s.clip = Clip(c.rects, c.paths + ((big + path, True),))
        else:
            self.count("clip path combined by OR/XOR (drawn as the path alone)")
            self.s.clip = Clip(None, ((path, evenodd),))

    def offset_clip(self, dx: float, dy: float) -> None:
        m = self.matrix()
        ddx, ddy = m[0] * dx + m[2] * dy, m[1] * dx + m[3] * dy
        c = self.s.clip
        paths = tuple(([(s[0], *[v + (ddx if i % 2 == 0 else ddy) for i, v in enumerate(s[1:])])
                        for s in p], eo) for p, eo in c.paths)
        self.s.clip = Clip(tuple(R.offset(list(c.rects), ddx, ddy)) if c.rects is not None else None, paths)

    # ---- figures
    def move_to(self, x, y) -> None:
        self.s.cp = (x, y)
        if self.in_path:
            self.path.append(("m", *self.pt(x, y)))

    def _path_start(self) -> None:
        """In a path bracket: start a figure at the current position if none is open."""
        if not self.path or self.path[-1][0] == "h":
            self.path.append(("m", *self.pt(*self.s.cp)))

    def line_to(self, x, y) -> None:
        if self.in_path:
            self._path_start()
            self.path.append(("l", *self.pt(x, y)))
        else:
            self.stroke([("m", *self.pt(*self.s.cp)), ("l", *self.pt(x, y))])
        self.s.cp = (x, y)

    def polyline(self, points, to: bool = False) -> None:
        if not points:
            return
        pts = self.pts(points)
        if to:
            start = self.pt(*self.s.cp)
            if self.in_path:
                self._path_start()
                self.path += [("l", *p) for p in pts]
            else:
                self.stroke([("m", *start)] + [("l", *p) for p in pts])
            self.s.cp = points[-1]
            return
        path = [("m", *pts[0])] + [("l", *p) for p in pts[1:]]
        if self.in_path:
            self.path += path
        else:
            self.stroke(path)

    def polybezier(self, points, to: bool = False) -> None:
        pts = self.pts(points)
        if to:
            segs = [("c", *pts[i], *pts[i + 1], *pts[i + 2]) for i in range(0, len(pts) - 2, 3)]
            if self.in_path:
                self._path_start()
                self.path += segs
            else:
                self.stroke([("m", *self.pt(*self.s.cp))] + segs)
            if len(points) >= 3:
                self.s.cp = points[(len(points) // 3) * 3 - 1]
            return
        if len(pts) < 4:
            return
        path = [("m", *pts[0])] + [("c", *pts[i], *pts[i + 1], *pts[i + 2]) for i in range(1, len(pts) - 2, 3)]
        if self.in_path:
            self.path += path
        else:
            self.stroke(path)

    def polydraw(self, points, types) -> None:
        pts = self.pts(points)
        path = [("m", *self.pt(*self.s.cp))]
        i = 0
        while i < len(pts):
            t = types[i] & ~1
            if t == 6:  # PT_MOVETO
                path.append(("m", *pts[i]))
                i += 1
            elif t == 2:  # PT_LINETO
                path.append(("l", *pts[i]))
                i += 1
            elif t == 4 and i + 2 < len(pts):  # PT_BEZIERTO
                path.append(("c", *pts[i], *pts[i + 1], *pts[i + 2]))
                i += 2
                t = types[i] & ~1
                i += 1
            else:
                i += 1
                continue
            if types[i - 1] & 1:  # PT_CLOSEFIGURE
                path.append(("h",))
        if points:
            self.s.cp = points[-1]
        if self.in_path:
            if self.path and path[0][0] == "m" and len(path) > 1 and path[1][0] != "m":
                self._path_start()
                self.path += path[1:]
            else:
                self.path += path[1:]
        else:
            self.stroke(path)

    def polygon(self, polys: list) -> None:
        path = []
        for poly in polys:
            if len(poly) < 2:
                continue
            pts = self.pts(poly)
            path += [("m", *pts[0])] + [("l", *p) for p in pts[1:]] + [("h",)]
        self.shape(path)

    def polypolyline(self, lines: list) -> None:
        path = []
        for line in lines:
            if len(line) < 2:
                continue
            pts = self.pts(line)
            path += [("m", *pts[0])] + [("l", *p) for p in pts[1:]]
        if self.in_path:
            self.path += path
        else:
            self.stroke(path)

    def _inset(self, l, t, r, b):
        p = self.s.pen
        if p.style & 15 == 6 and p.width > 1 and not p.null:  # PS_INSIDEFRAME
            h = p.width / 2
            return l + h, t + h, r - h, b - h
        return l, t, r, b

    def rectangle(self, l, t, r, b) -> None:
        l, t, r, b = self._inset(l, t, r, b)
        p = self.pts([(l, t), (r, t), (r, b), (l, b)])
        self.shape([("m", *p[0]), ("l", *p[1]), ("l", *p[2]), ("l", *p[3]), ("h",)])

    def _ellipse_arc(self, l, t, r, b, a1, a2, ccw: bool, start: bool = True) -> list:
        """Bezier pieces of the ellipse in the box from parametric angle a1 to a2 (degrees), in device space."""
        cx, cy, rx, ry = (l + r) / 2, (t + b) / 2, abs(r - l) / 2, abs(b - t) / 2
        segs = arc_segments(0.0, 0.0, 1.0, a1, a2, not ccw)
        m = self.matrix()

        def P(u, v):
            return self.pt(cx + rx * u, cy - ry * v, m)

        out = [("m", *P(*segs[0]))] if start else [("l", *P(*segs[0]))]
        for s in segs[1:]:
            out.append(("c", *P(s[0], s[1]), *P(s[2], s[3]), *P(s[4], s[5])))
        return out

    def ellipse(self, l, t, r, b) -> None:
        l, t, r, b = self._inset(l, t, r, b)
        path = self._ellipse_arc(l, t, r, b, 0.0, 360.0, True) + [("h",)]
        self.shape(path)

    def round_rect(self, l, t, r, b, w, h) -> None:
        l, t, r, b = self._inset(l, t, r, b)
        l, r = min(l, r), max(l, r)
        t, b = min(t, b), max(t, b)
        w, h = min(abs(w), r - l), min(abs(h), b - t)
        if w <= 0 or h <= 0:
            self.rectangle(l, t, r, b)
            return
        path = self._ellipse_arc(r - w, t, r, t + h, 0, 90, True)
        path += self._ellipse_arc(l, t, l + w, t + h, 90, 180, True, start=False)
        path += self._ellipse_arc(l, b - h, l + w, b, 180, 270, True, start=False)
        path += self._ellipse_arc(r - w, b - h, r, b, 270, 360, True, start=False)
        self.shape(path + [("h",)])

    def _angles(self, l, t, r, b, xs, ys, xe, ye):
        cx, cy = (l + r) / 2, (t + b) / 2
        rx, ry = abs(r - l) / 2 or 1e-9, abs(b - t) / 2 or 1e-9
        a1 = math.degrees(math.atan2(-(ys - cy) / ry, (xs - cx) / rx))
        a2 = math.degrees(math.atan2(-(ye - cy) / ry, (xe - cx) / rx))
        ccw = self.s.arc_ccw
        if ccw:
            if a2 <= a1 + 1e-9:
                a2 += 360.0
        elif a2 >= a1 - 1e-9:
            a2 -= 360.0
        return a1, a2, ccw

    def arc(self, kind: str, l, t, r, b, xs, ys, xe, ye) -> None:
        """kind: arc, arcto, chord or pie."""
        l, t, r, b = self._inset(l, t, r, b) if kind in ("chord", "pie") else (l, t, r, b)
        a1, a2, ccw = self._angles(l, t, r, b, xs, ys, xe, ye)
        pieces = self._ellipse_arc(l, t, r, b, a1, a2, ccw)
        if kind == "arc":
            if self.in_path:
                self.path += pieces
            else:
                self.stroke(pieces)
            return
        if kind == "arcto":
            first = pieces[0]
            if self.in_path:
                self._path_start()
                self.path += [("l", *first[1:])] + pieces[1:]
            else:
                self.stroke([("m", *self.pt(*self.s.cp)), ("l", *first[1:])] + pieces[1:])
            end = pieces[-1][-2:]
            inv = invert(self.matrix())
            self.s.cp = (inv[0] * end[0] + inv[2] * end[1] + inv[4], inv[1] * end[0] + inv[3] * end[1] + inv[5])
            return
        if kind == "pie":
            c = self.pt((l + r) / 2, (t + b) / 2)
            path = [("m", *c), ("l", *pieces[0][1:])] + pieces[1:] + [("h",)]
        else:
            path = pieces + [("h",)]
        self.shape(path)

    def angle_arc(self, x, y, radius, start, sweep) -> None:
        m = self.matrix()
        segs = arc_segments(0.0, 0.0, 1.0, start, start + sweep, sweep < 0)

        def P(u, v):
            return self.pt(x + radius * u, y - radius * v, m)

        first = P(*segs[0])
        pieces = [("c", *P(s[0], s[1]), *P(s[2], s[3]), *P(s[4], s[5])) for s in segs[1:]]
        if self.in_path:
            self._path_start()
            self.path += [("l", *first)] + pieces
        else:
            self.stroke([("m", *self.pt(*self.s.cp)), ("l", *first)] + pieces)
        u, v = segs[-1][-2:] if len(segs) > 1 else segs[0]
        self.s.cp = (x + radius * u, y - radius * v)

    def set_pixel(self, x, y, color) -> None:
        cx, cy = self.pt(x, y)
        k = PX / max(self.canvas.page_scale(), 1e-9) / 2
        self.apply_clip()
        self.canvas.raw_rect_fill(cx - k, cy - k, cx + k, cy + k, color)

    # ---- paths
    def begin_path(self) -> None:
        self.path = []
        self.in_path = True
        self.done_path = None

    def end_path(self) -> None:
        if self.in_path:
            self.done_path = self.path or []
        self.in_path = False
        self.path = None

    def abort_path(self) -> None:
        self.in_path = False
        self.path = None
        self.done_path = None

    def close_figure(self) -> None:
        if self.in_path and self.path and self.path[-1][0] != "h":
            self.path.append(("h",))

    def _closed(self, path: list) -> list:
        out = []
        for s in path:
            if s[0] == "m" and out and out[-1][0] != "h":
                out.append(("h",))
            out.append(s)
        if out and out[-1][0] != "h":
            out.append(("h",))
        return out

    def fill_path(self, stroke: bool, fill: bool) -> None:
        path = self.done_path
        self.done_path = None
        if not path:
            return
        if isinstance(path, tuple):  # after WidenPath: the pen's outline, painted with the brush
            b = self.s.brush
            if fill and b.kind != "null":
                pen = self.s.pen
                self.stroke(path[1], Pen(pen.style & ~15, pen.width, b.color, None, pen.geometric))
            return
        if fill:
            self.fill(self._closed(path))
        if stroke:
            self.stroke(path)

    def select_clip_path(self, mode: int) -> None:
        path = self.done_path
        self.done_path = None
        if path is None:
            return
        if isinstance(path, tuple):
            path = path[1]
        self.clip_path(self._closed(path), mode, self.s.fill_mode == 1)

    # ---- regions
    def region_path(self, rects) -> list:
        path = []
        for x0, y0, x1, y1 in rects:
            path += [("m", x0, y0), ("l", x1, y0), ("l", x1, y1), ("l", x0, y1), ("h",)]
        return path

    def paint_region(self, rects, brush: Brush | None) -> None:
        if rects:
            self.fill(self.region_path(rects), False, brush)

    def frame_region(self, rects, brush: Brush, w: float, h: float) -> None:
        if not rects:
            return
        m = self.matrix()
        dw, dh = abs(w * m[0]) or 1, abs(h * m[3]) or 1
        inner = R.combine(rects, [], R.OR)
        shrunk = R.combine(inner, R.offset(inner, dw, 0), R.AND)
        shrunk = R.combine(shrunk, R.offset(inner, -dw, 0), R.AND)
        shrunk = R.combine(shrunk, R.offset(inner, 0, dh), R.AND)
        shrunk = R.combine(shrunk, R.offset(inner, 0, -dh), R.AND)
        ring = R.combine(inner, shrunk, R.DIFF)
        self.fill(self.region_path(ring), False, brush)

    def invert_region(self, rects) -> None:
        if rects:
            self.apply_clip()
            self.canvas.fill(self.region_path(rects), False, ("rgb", (255, 255, 255)), blend="Difference")

    # ---- bitmaps
    def blt(self, pic: Picture | None, dest, src, rop: int, alpha: float = 1.0, keep_alpha: bool = False) -> None:
        """dest: (x, y, w, h) logical; src: (x, y, w, h) in the picture's pixels from its top left, or None."""
        x, y, w, h = dest
        m = self.matrix()
        corners = (self.pt(x, y, m), self.pt(x + w, y, m), self.pt(x, y + h, m))
        code = (rop >> 16) & 0xFF
        quad = [("m", *corners[0]), ("l", *corners[1]),
                ("l", corners[1][0] + corners[2][0] - corners[0][0], corners[1][1] + corners[2][1] - corners[0][1]),
                ("l", *corners[2]), ("h",)]
        self.apply_clip()
        if code in (0x00, 0xFF):
            self.canvas.fill(quad, False, ("rgb", (0, 0, 0) if code == 0 else (255, 255, 255)))
            return
        if code == 0xAA:
            return
        if code == 0x55:
            self.canvas.fill(quad, False, ("rgb", (255, 255, 255)), blend="Difference")
            return
        if code in (0xF0, 0x5A, 0xFB):
            paint = self.brush_paint()
            if paint is not None:
                self.canvas.fill(quad, False, paint, blend="Difference" if code == 0x5A else None)
            return
        if pic is None:
            self.count(f"bitmap operation {code:#04x} without a bitmap")
            return
        if src is not None:
            pic = crop(pic, *src)
            if pic is None:
                return
        blend = None
        if code == 0x88:
            blend = "Multiply"
        elif code in (0xEE, 0xBB):
            blend = "Lighten"
        elif code == 0x66:
            blend = "Difference"
        elif code not in (0xCC, 0x33):
            self.count(f"raster operation {code:#04x} drawn as a copy")
        if code == 0x33:
            pic = inverted(pic)
        if blend:
            self.count("raster operation as a blend mode")
        self.canvas.image(pic, corners, blend=blend, alpha=alpha)

    # ---- text
    def text_out(self, x: float, y: float, text: str, options: int = 0, rect=None, dx: list | None = None,
                 glyphs: list[int] | None = None, gm: int | None = None) -> None:
        """ExtTextOut: ``text`` (or ``glyphs``, glyph indexes) at the reference point, ``dx`` the advance of each
        character in logical units (pairs with ETO_PDY), ``rect`` the logical rectangle of ETO_OPAQUE and
        ETO_CLIPPED."""
        s = self.s
        lf = s.font
        n = len(glyphs) if glyphs is not None else len(text)
        if n == 0 and not (options & ETO_OPAQUE and rect):
            return
        cv = self.canvas
        font, fake_bold, fake_italic = self._font(lf)
        m = self.matrix()
        L = (m[0], m[1], m[2], m[3])
        if options & ETO_OPAQUE and rect:
            l, t, r, b = rect
            p = self.pts([(l, t), (r, t), (r, b), (l, b)], m)
            self.apply_clip()
            cv.fill([("m", *p[0]), ("l", *p[1]), ("l", *p[2]), ("l", *p[3]), ("h",)], False, ("rgb", s.bk_color))
        if n == 0 or font is None:
            if font is None and n:
                self.count("text without a font to draw it")
            return
        met = font.metrics
        units = met.units
        h = abs(lf.height)
        if lf.height > 0:
            em = h * units / (met.win_ascent + met.win_descent)
        elif lf.height < 0:
            em = h
        else:
            em = 16 * units / (met.win_ascent + met.win_descent)  # height 0: the default size
        theta = math.radians(lf.escapement / 10.0)
        d0 = (math.cos(theta), -math.sin(theta))
        n0 = (-math.sin(theta), -math.cos(theta))
        advanced = (gm if gm is not None else s.gm) == 2
        ratio = 1.0  # the font's height scale over the x scale: in GM_COMPATIBLE the font is made at its height on the
        # device with its own widths, so under anisotropic mapping its letters keep their shape (as Windows draws them)
        if not (advanced or self.skip_transforms):
            sx, sy = math.hypot(L[0], L[1]), math.hypot(L[2], L[3])
            ratio = sy / sx if sx > 0 and sy > 0 else 1.0
        k = 1.0
        if lf.width:
            k = abs(lf.width) / max(em * ratio * met.avg / units, 1e-9)
        if advanced or self.skip_transforms:
            X = (L[0] * d0[0] + L[2] * d0[1], L[1] * d0[0] + L[3] * d0[1])
            Y = (L[0] * n0[0] + L[2] * n0[1], L[1] * n0[0] + L[3] * n0[1])
            X = (X[0] * em * k, X[1] * em * k)
            Y = (Y[0] * em, Y[1] * em)
        else:
            X = (d0[0] * em * k * sy, d0[1] * em * k * sy)
            Y = (n0[0] * em * sy, n0[1] * em * sy)
        unit = em * k * ratio  # logical units in one text-space unit along the baseline
        # each character's advance, in text-space units
        if dx:
            step = 2 if options & ETO_PDY else 1
            adv = [dx[i * step] / unit if i * step < len(dx) else 0.0 for i in range(n)]
        else:
            adv = None
        # the glyphs, joined and in display order
        if glyphs is not None:
            items = [(font, g, self._glyph_text(font, g)) for g in glyphs]
            if adv is None:
                adv = [font.advance(g) + s.text_extra / unit for g in glyphs]
            order = list(range(n))
            shaped_src = [it[2] for it in items]
        else:
            if adv is None:
                adv = []
                for ch in text:
                    f = cv.fonts.for_char(font, lf.face, ch, lf.weight >= 600, lf.italic) or font
                    adv.append(f.advance(cv.fonts.glyph(f, ch)) + s.text_extra / unit)
            shaped, adv, shaped_src = shape(text, adv)
            rtl = bool(options & ETO_RTLREADING or s.text_align & TA_RTLREADING)
            shaped, order = displayed(shaped, rtl) if (rtl or has_rtl(shaped)) else (shaped, list(range(len(shaped))))
            items = []
            for ch in shaped:
                f = cv.fonts.for_char(font, lf.face, ch, lf.weight >= 600, lf.italic) or font
                items.append((f, cv.fonts.glyph(f, ch), ch))
        total = sum(adv)
        # where the baseline starts
        if s.text_align & TA_UPDATECP:
            px, py = self.pt(*s.cp, m)
        else:
            px, py = self.pt(x, y, m)
        halign = s.text_align & 6
        shift = -total / 2 if halign == TA_CENTER else -total if halign == TA_RIGHT else 0.0
        valign = s.text_align & 24
        asc, desc = met.win_ascent / units, met.win_descent / units
        rise = 0.0 if valign == TA_BASELINE else desc if valign == TA_BOTTOM else -asc
        ox = px + X[0] * shift + Y[0] * rise
        oy = py + X[1] * shift + Y[1] * rise
        if s.bk_mode == 2 and not options & ETO_OPAQUE:  # an opaque background behind the text's cells
            q = [(ox - Y[0] * desc, oy - Y[1] * desc), (ox + X[0] * total - Y[0] * desc, oy + X[1] * total - Y[1] * desc),
                 (ox + X[0] * total + Y[0] * asc, oy + X[1] * total + Y[1] * asc), (ox + Y[0] * asc, oy + Y[1] * asc)]
            self.apply_clip()
            cv.fill([("m", *q[0]), ("l", *q[1]), ("l", *q[2]), ("l", *q[3]), ("h",)], False, ("rgb", s.bk_color))
        saved_clip = s.clip
        if options & ETO_CLIPPED and rect:
            self.clip_rect(*rect, exclude=False)
        self.apply_clip()
        # runs of glyphs in one font
        base = cv.base
        tm_dev = (X[0], X[1], Y[0], Y[1], ox, oy)
        if fake_italic:
            tm_dev = mul((1.0, 0.0, 0.2, 1.0, 0.0, 0.0), tm_dev)
        where = [0.0] * len(items)  # each glyph's place along the baseline, from the display order
        pos = 0.0
        for vi in order:
            where[vi] = pos
            pos += adv[vi]
        placed = []
        for i, (f, g, _ch) in enumerate(items):
            t = shaped_src[i] if glyphs is None else items[i][2]
            f.use(g, _ch if glyphs is None else t)  # presentation forms, which readers put in reading order
            placed.append((f, g, where[i], t))
        em_page = math.hypot(Y[0], Y[1]) * cv.page_scale()
        for f, start, merged, words in glyph_runs(placed, cv.svg):
            tm = mul((1.0, 0.0, 0.0, 1.0, start, 0.0), mul(tm_dev, base))
            cv.text(f, [(tm, merged)], s.text_color, words or None, bold=fake_bold, stroke_w=em_page * 0.03)
        # underline and strikeout
        for on, pos_u, size_u in ((lf.underline, met.under_pos, met.under_size), (lf.strike, met.strike_pos,
                                                                                    met.strike_size)):
            if not on:
                continue
            y0, y1 = (pos_u - size_u / 2) / units, (pos_u + size_u / 2) / units
            if lf.underline and pos_u == met.under_pos:
                y0, y1 = (pos_u - size_u) / units, pos_u / units
            q = [(ox + Y[0] * y0, oy + Y[1] * y0), (ox + X[0] * total + Y[0] * y0, oy + X[1] * total + Y[1] * y0),
                 (ox + X[0] * total + Y[0] * y1, oy + X[1] * total + Y[1] * y1), (ox + Y[0] * y1, oy + Y[1] * y1)]
            cv.fill([("m", *q[0]), ("l", *q[1]), ("l", *q[2]), ("l", *q[3]), ("h",)], False, ("rgb", s.text_color))
        s.clip = saved_clip
        if s.text_align & TA_UPDATECP:
            if halign == TA_RIGHT:
                end = (px - X[0] * total, py - X[1] * total)
            elif halign == TA_CENTER:
                end = (px, py)
            else:
                end = (px + X[0] * total, py + X[1] * total)
            inv = invert(m)
            s.cp = (inv[0] * end[0] + inv[2] * end[1] + inv[4], inv[1] * end[0] + inv[3] * end[1] + inv[5])

    def _font(self, lf: LogFont):
        got = lf.cache.get("font")
        if got is None:
            e, fb, fi = self.canvas.fonts.face(lf.face, lf.weight >= 600, lf.italic, lf.pitch)
            got = lf.cache["font"] = (e, fb, fi)
        return got

    @staticmethod
    def _glyph_text(font, gid: int) -> str:
        rev = getattr(font, "_reverse", None)
        if rev is None:
            rev = {}
            for cp, g in font.font.cmap.items():
                if g not in rev or cp < ord(rev[g]):
                    rev[g] = chr(cp)
            font._reverse = rev
        return rev.get(gid, "")


def crop(pic: Picture, x: float, y: float, w: float, h: float) -> Picture | None:
    """The part of a picture from (x, y) (pixels from its top left), w by h (negative: mirrored)."""
    x0, x1 = sorted((round(x), round(x + w)))
    y0, y1 = sorted((round(y), round(y + h)))
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(pic.width, x1), min(pic.height, y1)
    if x1 <= x0 or y1 <= y0:
        return None
    if (x0, y0, x1, y1) == (0, 0, pic.width, pic.height) and w > 0 and h > 0:
        return pic
    if pic.rgb is None:
        return pic  # a JPEG: drawn whole
    cw, ch = x1 - x0, y1 - y0
    rgb = bytearray()
    alpha = bytearray() if pic.alpha is not None else None
    bits = bytearray() if pic.bits is not None else None
    rows = range(y0, y1) if h >= 0 else range(y1 - 1, y0 - 1, -1)
    for yy in rows:
        row = pic.rgb[3 * (yy * pic.width + x0):3 * (yy * pic.width + x1)]
        if w < 0:
            row = b"".join(row[i:i + 3] for i in range(len(row) - 3, -1, -3))
        rgb += row
        if alpha is not None:
            a = pic.alpha[yy * pic.width + x0:yy * pic.width + x1]
            alpha += a[::-1] if w < 0 else a
        if bits is not None:
            bb = pic.bits[yy * pic.width + x0:yy * pic.width + x1]
            bits += bb[::-1] if w < 0 else bb
    return Picture(cw, ch, bytes(rgb), bytes(alpha) if alpha is not None else None, mono=pic.mono,
                   bits=bytes(bits) if bits is not None else None)


def inverted(pic: Picture) -> Picture:
    if pic.rgb is None:
        return pic
    t = bytes(255 - i for i in range(256))
    bits = pic.bits.translate(bytes([1, 0] + [0] * 254)) if pic.bits is not None else None
    return Picture(pic.width, pic.height, pic.rgb.translate(t), pic.alpha, mono=pic.mono, bits=bits)


def decode_text(raw: bytes, charset: int) -> str:
    return raw.decode(CODEPAGES.get(charset, "cp1252"), "replace")
