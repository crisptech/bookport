"""EMF+ records ([MS-EMFPLUS]), the GDI+ drawing Office and .NET write inside an EMF's comments: objects (brushes,
pens, paths, regions, images, fonts, string formats), fills and outlines of rectangles, polygons, ellipses, pies,
arcs, curves, Beziers and paths, pictures, strings (laid out in their rectangle: wrapping, alignment), world and
page transforms, clipping, saved states and containers. Drawn on the EMF's canvas, in the reference device's
pixels."""

from __future__ import annotations

import math
import struct

from ..images import decode_bmp, decode_gif, decode_png
from ..ps.gstate import IDENTITY, arc_segments, invert, mul
from .canvas import PX, glyph_runs
from .dib import Picture, _split
from .shape import displayed, has_rtl, shape

NAMES = {
    0x4001: "Header", 0x4002: "EndOfFile", 0x4003: "Comment", 0x4004: "GetDC", 0x4005: "MultiFormatStart",
    0x4006: "MultiFormatSection", 0x4007: "MultiFormatEnd", 0x4008: "Object", 0x4009: "Clear", 0x400A: "FillRects",
    0x400B: "DrawRects", 0x400C: "FillPolygon", 0x400D: "DrawLines", 0x400E: "FillEllipse", 0x400F: "DrawEllipse",
    0x4010: "FillPie", 0x4011: "DrawPie", 0x4012: "DrawArc", 0x4013: "FillRegion", 0x4014: "FillPath",
    0x4015: "DrawPath", 0x4016: "FillClosedCurve", 0x4017: "DrawClosedCurve", 0x4018: "DrawCurve",
    0x4019: "DrawBeziers", 0x401A: "DrawImage", 0x401B: "DrawImagePoints", 0x401C: "DrawString",
    0x401D: "SetRenderingOrigin", 0x401E: "SetAntiAliasMode", 0x401F: "SetTextRenderingHint",
    0x4020: "SetTextContrast", 0x4021: "SetInterpolationMode", 0x4022: "SetPixelOffsetMode",
    0x4023: "SetCompositingMode", 0x4024: "SetCompositingQuality", 0x4025: "Save", 0x4026: "Restore",
    0x4027: "BeginContainer", 0x4028: "BeginContainerNoParams", 0x4029: "EndContainer", 0x402A: "SetWorldTransform",
    0x402B: "ResetWorldTransform", 0x402C: "MultiplyWorldTransform", 0x402D: "TranslateWorldTransform",
    0x402E: "ScaleWorldTransform", 0x402F: "RotateWorldTransform", 0x4030: "SetPageTransform", 0x4031: "ResetClip",
    0x4032: "SetClipRect", 0x4033: "SetClipPath", 0x4034: "SetClipRegion", 0x4035: "OffsetClip",
    0x4036: "DrawDriverString", 0x4037: "StrokeFillPath", 0x4038: "SerializableObject", 0x4039: "SetTSGraphics",
    0x403A: "SetTSClip"}
NO_EFFECT = {0x4003, 0x401D, 0x401E, 0x401F, 0x4020, 0x4021, 0x4022, 0x4023, 0x4024, 0x4005, 0x4006, 0x4007,
             0x4038}
DASHES = {1: [3, 1], 2: [1, 1], 3: [3, 1, 1, 1], 4: [3, 1, 1, 1, 1, 1]}
CAPS = {0: 0, 1: 2, 2: 1, 3: 0, 0x11: 2, 0x12: 1}
JOINS = {0: 0, 1: 2, 2: 1, 3: 0}


def argb(v: int) -> tuple[tuple[int, int, int], float]:
    return ((v >> 16) & 255, (v >> 8) & 255, v & 255), ((v >> 24) & 255) / 255


class _Reader:
    def __init__(self, data: bytes, pos: int = 0):
        self.d = data
        self.p = pos

    def u32(self) -> int:
        v = struct.unpack_from("<I", self.d, self.p)[0]
        self.p += 4
        return v

    def i32(self) -> int:
        v = struct.unpack_from("<i", self.d, self.p)[0]
        self.p += 4
        return v

    def f32(self) -> float:
        v = struct.unpack_from("<f", self.d, self.p)[0]
        self.p += 4
        return v

    def floats(self, n: int) -> tuple:
        v = struct.unpack_from(f"<{n}f", self.d, self.p)
        self.p += 4 * n
        return v

    def bytes(self, n: int) -> bytes:
        v = self.d[self.p:self.p + n]
        self.p += n
        return v

    def points(self, n: int, compressed: bool) -> list:
        if compressed:
            v = struct.unpack_from(f"<{2 * n}h", self.d, self.p)
            self.p += 4 * n
        else:
            v = struct.unpack_from(f"<{2 * n}f", self.d, self.p)
            self.p += 8 * n
        return [(v[2 * k], v[2 * k + 1]) for k in range(n)]

    def rect(self, compressed: bool) -> tuple:
        if compressed:
            v = struct.unpack_from("<4h", self.d, self.p)
            self.p += 8
            return v
        return self.floats(4)


class PlusPen:
    def __init__(self):
        self.width = 1.0
        self.unit = 0
        self.color, self.alpha = (0, 0, 0), 1.0
        self.cap, self.join, self.miter = 0, 0, 10.0
        self.clipped = True  # LineJoinMiter cuts a long miter off at the limit, where PDF bevels it
        self.start_cap = self.end_cap = 0  # GDI+ line caps as recorded (anchors 0x11-0x14 are drawn as shapes)
        self.style = 0
        self.dash_cap = 0  # the ends of each dash: flat unless the pen says round or triangle
        self.dashes: list | None = None
        self.transform = None
        self.custom: dict = {}  # 0: the start, -1: the end -> a custom line cap (_read_cap) for LineCapCustom (0xFF)


class Plus:
    def __init__(self, emf):
        self.emf = emf
        self.canvas = emf.canvas
        self.dpi = (96.0, 96.0)
        self.objects: dict[int, object] = {}
        self.pending: dict[int, bytearray] = {}
        self.world = IDENTITY
        self.page_unit, self.page_scale = 2, 1.0
        self.clip: tuple = ()  # (device path, even-odd) entries the drawing is kept inside
        self.stack: dict[int, tuple] = {}
        self.unhandled: dict[str, int] = {}
        self.skip_transforms = emf.player.skip_transforms

    def count(self, what: str) -> None:
        self.emf.player.count(what)

    # ---- coordinates
    def unit_scale(self, unit: int, axis: int = 0) -> float:
        dpi = self.dpi[axis]
        return {0: 1.0, 1: 1.0, 2: 1.0, 3: dpi / 72, 4: dpi, 5: dpi / 300, 6: dpi / 25.4}.get(unit, 1.0)

    def matrix(self):
        if self.skip_transforms:
            return IDENTITY
        kx = self.unit_scale(self.page_unit, 0) * self.page_scale
        ky = self.unit_scale(self.page_unit, 1) * self.page_scale
        return mul(self.world, (kx, 0.0, 0.0, ky, 0.0, 0.0))

    def pts(self, points, m=None) -> list:
        m = m or self.matrix()
        return [(m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]) for x, y in points]

    def rect_path(self, x, y, w, h, m=None) -> list:
        p = self.pts([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], m)
        return [("m", *p[0]), ("l", *p[1]), ("l", *p[2]), ("l", *p[3]), ("h",)]

    def ellipse_path(self, x, y, w, h, a1=0.0, sweep=360.0, start=True, m=None) -> list:
        """GDI+ angles: degrees clockwise from the x axis (y down), on the ellipse in the box."""
        m = m or self.matrix()
        cx, cy, rx, ry = x + w / 2, y + h / 2, w / 2, h / 2
        if abs(sweep) >= 360:
            sweep = math.copysign(360.0, sweep)
        # parametric angles: GDI+ measures the angle to the point on the ellipse
        def param(a):
            t = math.radians(a)
            return math.degrees(math.atan2(math.sin(t) * (rx or 1), math.cos(t) * (ry or 1)))
        p1 = param(a1)
        if abs(sweep) >= 360 or sweep == 0:
            p2 = p1 + sweep
        else:
            delta = (param(a1 + sweep) - p1) % 360.0
            if sweep < 0:
                delta -= 360.0
            p2 = p1 + (delta or sweep)
        segs = arc_segments(0.0, 0.0, 1.0, -p1, -p2, sweep > 0)

        def P(u, v):
            px, py = cx + rx * u, cy - ry * v
            return (m[0] * px + m[2] * py + m[4], m[1] * px + m[3] * py + m[5])

        out = [("m" if start else "l", *P(*segs[0]))]
        for s in segs[1:]:
            out.append(("c", *P(s[0], s[1]), *P(s[2], s[3]), *P(s[4], s[5])))
        return out

    # ---- records
    def records(self, data: bytes) -> None:
        off = 0
        while off + 12 <= len(data):
            typ, flags, size, dsize = struct.unpack_from("<HHII", data, off)
            if size < 12:
                break
            body = data[off + 12:off + 12 + dsize]
            off += size
            if typ == 0x4001:
                self.emf.plus_draws = True
                r = _Reader(body)
                r.u32()
                r.u32()
                dx, dy = r.u32(), r.u32()
                if dx and dy:
                    self.dpi = (float(dx), float(dy))
                continue
            if typ == 0x4004:
                self.emf.get_dc = True
                continue
            if typ == 0x4002:
                continue
            try:
                self.record(typ, flags, body)
            except (struct.error, IndexError, ValueError, ZeroDivisionError, OverflowError, KeyError) as e:
                self.count(f"damaged EMF+ {NAMES.get(typ, hex(typ))} record left out ({type(e).__name__})")

    def record(self, typ: int, flags: int, d: bytes) -> None:
        r = _Reader(d)
        comp = bool(flags & 0x4000)
        if typ == 0x4008:
            self._object(flags, d)
        elif typ == 0x4009:
            c, a = argb(r.u32())
            w, h = self.canvas.size
            inv = invert(self.canvas.base)
            corners = [(inv[0] * x + inv[2] * y + inv[4], inv[1] * x + inv[3] * y + inv[5])
                       for x, y in ((0, 0), (w, 0), (w, h), (0, h))]
            self._fill([("m", *corners[0]), ("l", *corners[1]), ("l", *corners[2]), ("l", *corners[3]), ("h",)],
                       ("rgb", c), a, False)
        elif typ == 0x400A:
            brush = r.u32()
            for _ in range(r.u32()):
                self._fill(self.rect_path(*r.rect(comp)), *self._brush(flags, brush))
        elif typ == 0x400B:
            pen = flags & 0xFF
            for _ in range(r.u32()):
                self._stroke(self.rect_path(*r.rect(comp)), pen)
        elif typ == 0x400C:
            brush = r.u32()
            pts = self.pts(self._points(r, flags))
            if pts:
                self._fill([("m", *pts[0])] + [("l", *p) for p in pts[1:]] + [("h",)], *self._brush(flags, brush),
                           evenodd=not flags & 0x2000)
        elif typ == 0x400D:
            pts = self.pts(self._points(r, flags))
            if pts:
                path = [("m", *pts[0])] + [("l", *p) for p in pts[1:]] + ([("h",)] if flags & 0x2000 else [])
                self._stroke(path, flags & 0xFF)
        elif typ == 0x400E:
            brush = r.u32()
            x, y, w, h = r.rect(comp)
            self._fill(self.ellipse_path(x, y, w, h) + [("h",)], *self._brush(flags, brush))
        elif typ == 0x400F:
            x, y, w, h = r.rect(comp)
            self._stroke(self.ellipse_path(x, y, w, h) + [("h",)], flags & 0xFF)
        elif typ in (0x4010, 0x4011, 0x4012):
            brush = r.u32() if typ == 0x4010 else None
            a, sweep = r.f32(), r.f32()
            x, y, w, h = r.rect(comp)
            arc = self.ellipse_path(x, y, w, h, a, sweep)
            if typ == 0x4012:
                self._stroke(arc, flags & 0xFF)
                return
            c = self.pts([(x + w / 2, y + h / 2)])[0]
            path = [("m", *c), ("l", *arc[0][1:])] + arc[1:] + [("h",)]
            if typ == 0x4010:
                self._fill(path, *self._brush(flags, brush))
            else:
                self._stroke(path, flags & 0xFF)
        elif typ == 0x4013:
            brush = r.u32()
            reg = self.objects.get(flags & 0xFF)
            if isinstance(reg, tuple) and reg[0] == "region":
                self._fill_region(reg[1], self._brush(flags, brush))
        elif typ == 0x4014:
            brush = r.u32()
            path = self.objects.get(flags & 0xFF)
            if isinstance(path, tuple) and path[0] == "path":
                self._fill(self._closed(self.pts_path(path[1])), *self._brush(flags, brush), evenodd=not path[2])
        elif typ == 0x4015:
            pen = r.u32()
            path = self.objects.get(flags & 0xFF)
            if isinstance(path, tuple) and path[0] == "path":
                self._stroke(self.pts_path(path[1]), pen)
        elif typ in (0x4016, 0x4017):
            brush = r.u32() if typ == 0x4016 else None
            tension = r.f32()
            pts = self._points(r, flags)
            path = _cardinal(self.pts(pts), tension, closed=True)
            if typ == 0x4016:
                self._fill(path, *self._brush(flags, brush), evenodd=not flags & 0x2000)
            else:
                self._stroke(path, flags & 0xFF)
        elif typ == 0x4018:
            tension, offset, nseg = r.f32(), r.u32(), r.u32()
            pts = self.pts(r.points(r.u32(), comp))
            path = _cardinal(pts, tension, closed=False)
            if offset or nseg < len(pts) - 1:
                path = [("m", *_point_at(pts, offset))] + path[1 + offset:1 + offset + nseg]
            self._stroke(path, flags & 0xFF)
        elif typ == 0x4019:
            pts = self.pts(self._points(r, flags))
            if len(pts) >= 4:
                path = [("m", *pts[0])] + [("c", *pts[i], *pts[i + 1], *pts[i + 2]) for i in range(1, len(pts) - 2, 3)]
                self._stroke(path, flags & 0xFF)
        elif typ in (0x401A, 0x401B):
            self._image(typ, flags, r)
        elif typ == 0x401C:
            self._string(flags, r)
        elif typ == 0x4036:
            self._driver_string(flags, r)
        elif typ == 0x4025:
            self.stack[r.u32()] = (self.world, self.page_unit, self.page_scale, self.clip)
        elif typ in (0x4026, 0x4029):
            got = self.stack.pop(r.u32(), None)
            if got is not None:
                self.world, self.page_unit, self.page_scale, self.clip = got
        elif typ == 0x4027:
            dest, src = r.floats(4), r.floats(4)
            idx = r.u32()
            self.stack[idx] = (self.world, self.page_unit, self.page_scale, self.clip)
            k = self.unit_scale(flags & 0xFF)
            sx = dest[2] / src[2] if src[2] else 1.0
            sy = dest[3] / src[3] if src[3] else 1.0
            m = (sx * k, 0.0, 0.0, sy * k, dest[0] - src[0] * sx * k, dest[1] - src[1] * sy * k)
            self.world = mul(m, self.world)
        elif typ == 0x4028:
            self.stack[r.u32()] = (self.world, self.page_unit, self.page_scale, self.clip)
        elif typ == 0x402A:
            self.world = r.floats(6)
        elif typ == 0x402B:
            self.world = IDENTITY
        elif typ == 0x402C:
            self._transform(flags, r.floats(6))
        elif typ == 0x402D:
            dx, dy = r.f32(), r.f32()
            self._transform(flags, (1.0, 0.0, 0.0, 1.0, dx, dy))
        elif typ == 0x402E:
            sx, sy = r.f32(), r.f32()
            self._transform(flags, (sx, 0.0, 0.0, sy, 0.0, 0.0))
        elif typ == 0x402F:
            t = math.radians(r.f32())
            c, s = math.cos(t), math.sin(t)
            self._transform(flags, (c, s, -s, c, 0.0, 0.0))
        elif typ == 0x4030:
            self.page_unit = flags & 0xFF
            self.page_scale = r.f32() or 1.0
        elif typ == 0x4031:
            self.clip = ()
        elif typ == 0x4032:
            self._set_clip((flags >> 8) & 15, [(self.rect_path(*r.floats(4)), False)])
        elif typ == 0x4033:
            path = self.objects.get(flags & 0xFF)
            if isinstance(path, tuple) and path[0] == "path":
                self._set_clip((flags >> 8) & 15, [(self._closed(self.pts_path(path[1])), not path[2])])
        elif typ == 0x4034:
            reg = self.objects.get(flags & 0xFF)
            if isinstance(reg, tuple) and reg[0] == "region":
                self._set_clip((flags >> 8) & 15, self._region_entries(reg[1]))
        elif typ == 0x4035:
            dx, dy = r.f32(), r.f32()
            m = self.matrix()
            ddx, ddy = m[0] * dx + m[2] * dy, m[1] * dx + m[3] * dy
            self.clip = tuple(([(s[0], *[v + (ddx if i % 2 == 0 else ddy) for i, v in enumerate(s[1:])]) for s in p], eo)
                              for p, eo in self.clip)
        elif typ in NO_EFFECT:
            pass
        else:
            name = NAMES.get(typ, hex(typ))
            self.unhandled[name] = self.unhandled.get(name, 0) + 1

    def _transform(self, flags: int, m) -> None:
        if flags & 0x2000:  # append: after the current transform
            self.world = mul(self.world, tuple(m))
        else:
            self.world = mul(tuple(m), self.world)

    def _points(self, r: _Reader, flags: int) -> list:
        n = r.u32()
        if flags & 0x0800:  # relative points: each a 7- or 15-bit offset from the one before
            out, x, y = [], 0.0, 0.0
            for _ in range(n):
                dx = _relative(r)
                dy = _relative(r)
                x, y = x + dx, y + dy
                out.append((x, y))
            return out
        return r.points(n, bool(flags & 0x4000))

    # ---- painting
    def _brush(self, flags: int, value: int):
        """(paint, alpha) of a brush: a colour in the record (flag S) or a brush object."""
        if flags & 0x8000:
            c, a = argb(value)
            return ("rgb", c), a
        b = self.objects.get(value & 0xFF)
        if isinstance(b, tuple) and b[0] == "brush":
            return self._device_paint(b[1]), b[2]
        return None, 1.0

    def _device_paint(self, paint):
        if paint and paint[0] == "linear":
            _, p0, p1, c0, c1, a0, a1 = paint
            q = self.pts([p0, p1])
            return ("linear", q[0], q[1], c0, c1, a0, a1)
        if paint and paint[0] == "bitmap":  # a texture: one picture pixel to a world unit
            m = self.matrix()
            unit = math.sqrt(abs(m[0] * m[3] - m[1] * m[2])) * self.canvas.page_scale()
            return paint[:4] + (unit or 1.0,)
        return paint

    def _fill(self, path, paint, alpha: float = 1.0, evenodd: bool = False) -> None:
        if paint is None or not path or alpha <= 0:
            return
        self._apply_clip()
        self.canvas.fill(path, evenodd, paint, alpha)

    def _apply_clip(self) -> None:
        cache = getattr(self, "_clip_page", None)
        if cache is None or cache[0] is not self.clip:
            cache = self._clip_page = (self.clip, tuple((self.canvas.to_page(p), eo) for p, eo in self.clip))
        self.canvas.set_clip(cache[1])

    def _pen(self, pen_id: int) -> PlusPen | None:
        p = self.objects.get(pen_id & 0xFF)
        return p if isinstance(p, PlusPen) else None

    def _stroke(self, path, pen_id: int) -> None:
        pen = self._pen(pen_id)
        if pen is None or not path or pen.alpha <= 0:
            return
        m = self.matrix()
        if pen.unit in (0, 1):
            w = pen.width * math.sqrt(abs(m[0] * m[3] - m[1] * m[2]))
        else:
            w = pen.width * self.unit_scale(pen.unit)
        if pen.transform is not None:
            w *= math.sqrt(abs(pen.transform[0] * pen.transform[3] - pen.transform[1] * pen.transform[2]))
        if w * self.canvas.page_scale() < PX * 0.5:
            w = 0.0
        dashes, cap = None, pen.cap
        if pen.dashes:
            dashes = [d * max(w, 1.0) for d in pen.dashes]
        elif pen.style in DASHES:
            dashes = [d * max(w, 1.0) for d in DASHES[pen.style]]
        ends = []
        if w > 0 and (dashes or pen.start_cap != pen.end_cap or pen.start_cap > 3):
            ends = [(pen.start_cap, pt, d, pen.custom.get(0)) for pt, d in _ends(path, 0)] + \
                [(pen.end_cap, pt, d, pen.custom.get(-1)) for pt, d in _ends(path, -1)]
            cap = pen.dash_cap if dashes else 0
        elif dashes:
            cap = pen.dash_cap
        self._apply_clip()
        miter = pen.miter * 1.15 if pen.clipped else pen.miter  # a miter just past the limit keeps its point
        self.canvas.stroke(path, pen.color, w, cap, pen.join, miter, dashes, pen.alpha)
        for kind, pt, d, custom in ends:
            if kind == 0xFF:  # LineCapCustom: the pen's own cap, filled or stroked with the pen
                for shape, filled in _custom_cap(custom, pt, d, w) if custom else ():
                    if filled:
                        self.canvas.fill(shape, False, ("rgb", pen.color), pen.alpha)
                    else:
                        self.canvas.stroke(shape, pen.color, w, 0, pen.join, miter, None, pen.alpha)
                continue
            shape = _cap_shape(kind, pt, d, w)
            if shape:
                self.canvas.fill(shape, False, ("rgb", pen.color), pen.alpha)

    def _set_clip(self, mode: int, entries: list) -> None:
        if mode == 0:
            self.clip = tuple(entries)
        elif mode == 1:
            self.clip = self.clip + tuple(entries)
        elif mode == 4:
            big = [("m", -1e7, -1e7), ("l", 1e7, -1e7), ("l", 1e7, 1e7), ("l", -1e7, 1e7), ("h",)]
            self.clip = self.clip + tuple((big + p, True) for p, _eo in entries[:1])
        else:
            self.count("EMF+ clip combined by union, XOR or complement (drawn as the new clip)")
            self.clip = tuple(entries)

    @staticmethod
    def _closed(path: list) -> list:
        out = []
        for s in path:
            if s[0] == "m" and out and out[-1][0] != "h":
                out.append(("h",))
            out.append(s)
        if out and out[-1][0] != "h":
            out.append(("h",))
        return out

    def pts_path(self, segs: list) -> list:
        m = self.matrix()
        out = []
        for s in segs:
            if s[0] == "h":
                out.append(s)
            else:
                v = s[1:]
                pts = self.pts([(v[i], v[i + 1]) for i in range(0, len(v), 2)], m)
                out.append((s[0], *[c for p in pts for c in p]))
        return out

    # ---- regions
    def _region_entries(self, node) -> list:
        """A region as entries the drawing is kept inside (their intersection)."""
        kind = node[0]
        if kind == "rect":
            return [(self.rect_path(*node[1]), False)]
        if kind == "path":
            return [(self._closed(self.pts_path(node[1])), not node[2])]
        if kind == "infinite":
            return []
        if kind == "empty":
            return [([("m", 0, 0), ("h",)], False)]
        a, b = self._region_entries(node[1]), self._region_entries(node[2])
        if kind == 1:
            return a + b
        if len(a) == 1 and len(b) == 1:
            if kind == 2:
                return [(a[0][0] + b[0][0], False)]
            if kind in (3, 4):
                return [(a[0][0] + b[0][0], True)]
            if kind == 5:
                return [(b[0][0] + a[0][0], True)]
        self.count("EMF+ region combination drawn approximately")
        return a or b

    def _fill_region(self, node, paint) -> None:
        entries = self._region_entries(node)
        if not entries:
            return
        saved = self.clip
        self.clip = self.clip + tuple(entries[:-1])
        path, eo = entries[-1]
        self._fill(path, paint[0], paint[1], eo)
        self.clip = saved

    # ---- objects
    def _object(self, flags: int, d: bytes) -> None:
        oid = flags & 0xFF
        kind = (flags >> 8) & 0x7F
        if flags & 0x8000:  # continued: TotalObjectSize, then this piece
            total = struct.unpack_from("<I", d, 0)[0]
            buf = self.pending.setdefault(oid, bytearray())
            buf += d[4:]
            if len(buf) < total:
                return
            d = bytes(buf[:total])
            del self.pending[oid]
        elif oid in self.pending:
            buf = self.pending.pop(oid)
            d = bytes(buf) + d
        r = _Reader(d)
        if kind == 1:
            r.u32()
            self.objects[oid] = ("brush", *self._read_brush(r))
        elif kind == 2:
            self.objects[oid] = self._read_pen(r)
        elif kind == 3:
            r.u32()
            self.objects[oid] = ("path", *self._read_path(r))
        elif kind == 4:
            r.u32()
            r.u32()
            self.objects[oid] = ("region", self._read_region(r))
        elif kind == 5:
            r.u32()
            self.objects[oid] = ("image", self._read_image(r))
        elif kind == 6:
            r.u32()
            em, unit, style, _res, n = r.f32(), r.u32(), r.i32(), r.u32(), r.u32()
            name = r.bytes(2 * n).decode("utf-16-le", "replace")
            self.objects[oid] = ("font", em, unit, style, name)
        elif kind == 7:
            r.u32()
            fl, _lang, align, line_align = r.u32(), r.u32(), r.u32(), r.u32()
            r.u32()
            r.u32()
            r.f32()
            r.i32()
            lead, trail = r.f32(), r.f32()
            self.objects[oid] = ("format", fl, align, line_align, lead, trail)
        else:
            self.objects[oid] = ("other", kind)

    def _read_brush(self, r: _Reader):
        t = r.u32()
        if t == 0:
            c, a = argb(r.u32())
            return ("rgb", c), a
        if t == 1:
            style, fore, back = r.u32(), r.u32(), r.u32()
            fc, fa = argb(fore)
            bc, ba = argb(back)
            if style > 5:
                self.count("EMF+ hatch style drawn as its two colours mixed")
                return ("rgb", tuple((f + b) // 2 for f, b in zip(fc, bc))), max(fa, ba)
            return ("hatch", style, fc, bc if ba > 0.5 else None), fa
        if t == 2:
            fl, _wrap = r.u32(), r.i32()
            if fl & 0x2:
                r.floats(6)
            r.u32()
            pic = self._read_image(r)
            if pic is None:
                return None, 1.0
            return ("bitmap", pic, None, None, 1.0), 1.0
        if t == 4:
            fl, _wrap = r.u32(), r.i32()
            x, y, w, _h = r.floats(4)
            c0, a0 = argb(r.u32())
            c1, a1 = argb(r.u32())
            r.u32()
            r.u32()
            m = r.floats(6) if fl & 0x2 else IDENTITY
            p0 = (m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5])
            x1 = x + w
            p1 = (m[0] * x1 + m[2] * y + m[4], m[1] * x1 + m[3] * y + m[5])
            if fl & 0x0E0:
                self.count("EMF+ gradient blend drawn as a straight two-colour blend")
            return ("linear", p0, p1, c0, c1, a0, a1), max(a0, a1)
        if t == 3:
            _fl, _wrap = r.u32(), r.i32()
            c, a = argb(r.u32())
            self.count("EMF+ path gradient drawn in its centre colour")
            return ("rgb", c), a
        return None, 1.0

    def _read_pen(self, r: _Reader) -> PlusPen:
        r.u32()
        r.u32()
        p = PlusPen()
        fl, p.unit, p.width = r.u32(), r.u32(), r.f32()
        if fl & 0x1:
            p.transform = r.floats(6)
        if fl & 0x2:
            p.start_cap = r.i32()
            p.cap = CAPS.get(p.start_cap, 0)
        if fl & 0x4:
            p.end_cap = r.i32()
        if fl & 0x8:
            raw = r.u32()
            p.join, p.clipped = JOINS.get(raw, 0), raw == 0
        if fl & 0x10:
            p.miter = r.f32()
        if fl & 0x20:
            p.style = r.i32()
        if fl & 0x40:
            p.dash_cap = 1 if r.i32() == 2 else 0
        if fl & 0x80:
            r.f32()
        if fl & 0x100:
            n = r.u32()
            p.dashes = list(r.floats(n))
        if fl & 0x200:
            r.i32()
        if fl & 0x400:
            n = r.u32()
            r.floats(n)
            self.count("EMF+ compound line drawn as one line")
        if fl & 0x800:
            p.custom[0] = self._read_cap(r.bytes(r.u32()))
        if fl & 0x1000:
            p.custom[-1] = self._read_cap(r.bytes(r.u32()))
        r.u32()
        paint, alpha = self._read_brush(r)
        if paint is not None and paint[0] == "rgb":
            p.color = paint[1]
        elif paint is not None and paint[0] == "hatch":
            p.color = paint[2]
        elif paint is not None and paint[0] == "linear":
            p.color = paint[3]
        p.alpha = alpha
        return p

    def _read_cap(self, blob: bytes):
        """A custom line cap ([MS-EMFPLUS] 2.2.1.2): ("arrow", width, height, middle inset, filled, width scale) for an
        adjustable arrow (2.2.2.12), ("path", fill path, outline path, width scale) for one drawn from paths (2.2.2.11),
        their sizes in pen widths; None (counted) for one that can't be read."""
        r = _Reader(blob)
        try:
            r.u32()
            kind = r.i32()
            if kind == 1:
                width, height, inset = r.floats(3)
                filled = r.u32() != 0
                r.u32(), r.u32(), r.u32(), r.f32()  # the line's start and end caps, join and miter limit
                scale = r.f32()
                if width > 0 and height > 0:
                    return ("arrow", width, height, inset, filled, scale or 1.0)
            elif kind == 0:
                flags = r.u32()
                r.u32(), r.f32(), r.u32(), r.u32(), r.u32(), r.f32()  # base cap and inset, stroke caps, join, miter
                scale = r.f32()
                r.floats(4)  # the fill and stroke hot spots (reserved)
                fill = line = None
                if flags & 0x1:
                    sub = _Reader(r.bytes(r.i32()))
                    sub.u32()
                    fill = self._read_path(sub)[0]
                if flags & 0x2:
                    sub = _Reader(r.bytes(r.i32()))
                    sub.u32()
                    line = self._read_path(sub)[0]
                if fill or line:
                    return ("path", fill, line, scale or 1.0)
        except (IndexError, ValueError, struct.error):
            pass
        self.count("EMF+ custom line cap not drawn")
        return None

    def _read_path(self, r: _Reader):
        n, fl = r.u32(), r.u32()
        if fl & 0x0800:
            pts = []
            x = y = 0.0
            for _ in range(n):
                x += _relative(r)
                y += _relative(r)
                pts.append((x, y))
        else:
            pts = r.points(n, bool(fl & 0x4000))
        if fl & 0x1000:  # run-length types
            types = []
            while len(types) < n:
                b0, t = r.bytes(1)[0], r.bytes(1)[0]
                types += [t] * (b0 & 0x3F)
        else:
            types = list(r.bytes(n))
        segs = []
        i = 0
        while i < n:
            t = types[i] & 7
            if t == 0:
                segs.append(("m", *pts[i]))
            elif t == 1:
                segs.append(("l", *pts[i]))
            elif t == 3 and i + 2 < n:
                segs.append(("c", *pts[i], *pts[i + 1], *pts[i + 2]))
                i += 2
            if types[i] & 0x80:
                segs.append(("h",))
            i += 1
        return segs, False  # GDI+ paths keep their fill mode in the record that fills them; alternate by default

    def _read_region(self, r: _Reader):
        t = r.u32()
        if t == 0x10000000:
            return ("rect", r.floats(4))
        if t == 0x10000001:
            size = r.u32()
            sub = _Reader(r.bytes(size))
            sub.u32()
            segs, winding = self._read_path(sub)
            return ("path", segs, winding)
        if t == 0x10000002:
            return ("empty",)
        if t == 0x10000003:
            return ("infinite",)
        a = self._read_region(r)
        b = self._read_region(r)
        return (t, a, b)

    def _read_image(self, r: _Reader) -> Picture | None:
        t = r.u32()
        if t != 1:
            self.count("EMF+ metafile picture inside left out")
            return None
        w, h, stride, fmt, kind = r.i32(), r.i32(), r.i32(), r.u32(), r.u32()
        rest = r.d[r.p:]
        if kind == 1:
            try:
                if rest[:3] == b"\xff\xd8\xff":
                    return Picture(w, h, None, jpeg=rest)
                img = decode_png(rest) if rest[:4] == b"\x89PNG" else decode_gif(rest) if rest[:3] == b"GIF" \
                    else decode_bmp(rest)
            except (ValueError, struct.error, IndexError, KeyError):
                self.count("EMF+ picture in a format left out")
                return None
            rgb, alpha = _split(img.pixels, img.mode, img.width * img.height)
            return Picture(img.width, img.height, rgb, alpha)
        bpp = (fmt >> 8) & 0xFF
        palette = None
        if fmt & 0x10000:  # indexed: a palette first
            r2 = _Reader(rest)
            r2.u32()
            n = r2.u32()
            palette = [argb(r2.u32())[0] for _ in range(n)]
            rest = rest[r2.p:]
        stride = stride or ((w * bpp + 31) // 32) * 4
        rgb = bytearray(3 * w * h)
        alpha = bytearray(w * h) if fmt & 0x40000 else None
        for y in range(h):
            row = rest[y * stride:(y + 1) * stride].ljust(stride, b"\0")
            o = 3 * w * y
            if bpp == 24:
                rgb[o:o + 3 * w:3], rgb[o + 1:o + 3 * w:3], rgb[o + 2:o + 3 * w:3] = row[2:3 * w:3], row[1:3 * w:3], \
                    row[0:3 * w:3]
            elif bpp == 32:
                rgb[o:o + 3 * w:3], rgb[o + 1:o + 3 * w:3], rgb[o + 2:o + 3 * w:3] = row[2:4 * w:4], row[1:4 * w:4], \
                    row[0:4 * w:4]
                if alpha is not None:
                    alpha[w * y:w * (y + 1)] = row[3:4 * w:4]
            elif bpp in (1, 4, 8) and palette:
                for x in range(w):
                    idx = row[x] if bpp == 8 else (row[x // 2] >> (4 if x % 2 == 0 else 0)) & 15 if bpp == 4 \
                        else (row[x // 8] >> (7 - x % 8)) & 1
                    rgb[o + 3 * x:o + 3 * x + 3] = bytes(palette[idx] if idx < len(palette) else (0, 0, 0))
            elif bpp == 16:
                for x in range(w):
                    v = row[2 * x] | (row[2 * x + 1] << 8)
                    rgb[o + 3 * x:o + 3 * x + 3] = bytes((((v >> 10) & 31) * 255 // 31, ((v >> 5) & 31) * 255 // 31,
                                                          (v & 31) * 255 // 31))
            else:
                self.count("EMF+ picture in a pixel format left out")
                return None
        if alpha is not None and fmt & 0x80000:  # premultiplied
            for i, a in enumerate(alpha):
                if 0 < a < 255:
                    for j in range(3):
                        rgb[3 * i + j] = min(255, rgb[3 * i + j] * 255 // a)
        if alpha is not None and all(a == 255 for a in alpha[:4096]) and min(alpha) == 255:
            alpha = None
        return Picture(w, h, bytes(rgb), bytes(alpha) if alpha is not None else None)

    # ---- pictures
    def _image(self, typ: int, flags: int, r: _Reader) -> None:
        obj = self.objects.get(flags & 0xFF)
        r.u32()
        src_unit = r.i32()
        sx, sy, sw, sh = r.floats(4)
        if typ == 0x401A:
            x, y, w, h = r.rect(bool(flags & 0x4000))
            dest = [(x, y), (x + w, y), (x, y + h)]
        else:
            n = r.u32()
            dest = r.points(n, bool(flags & 0x4000))[:3]
        if not isinstance(obj, tuple) or obj[0] != "image" or obj[1] is None or len(dest) < 3:
            return
        pic = obj[1]
        k = 1.0 / self.unit_scale(src_unit) if src_unit not in (0, 2) else 1.0
        from .gdi import crop
        if pic.rgb is not None:
            part = crop(pic, sx * k, sy * k, sw * k, sh * k)
            if part is None:
                return
            pic = part
        self._apply_clip()
        self.canvas.image(pic, tuple(self.pts(dest)))

    # ---- text
    def _font(self, fid: int):
        f = self.objects.get(fid & 0xFF)
        if not isinstance(f, tuple) or f[0] != "font":
            return None
        _, em, unit, style, name = f
        emb, fb, fi = self.canvas.fonts.face(name, bool(style & 1), bool(style & 2))
        if unit not in (0, 1):
            k = self.unit_scale(unit) / (self.unit_scale(self.page_unit) * self.page_scale or 1.0)
            em *= k
        return emb, fb, fi, em, style, name

    def _string(self, flags: int, r: _Reader) -> None:
        brush, fmt_id, n = r.u32(), r.u32(), r.u32()
        x, y, w, h = r.floats(4)
        text = r.bytes(2 * n).decode("utf-16-le", "replace")
        got = self._font(flags)
        if got is None or got[0] is None:
            return
        font, fake_b, fake_i, em, style, name = got
        paint, alpha = self._brush(flags, brush)
        color = paint[1] if paint and paint[0] == "rgb" else paint[2] if paint and paint[0] == "hatch" \
            else paint[3] if paint and paint[0] == "linear" else (0, 0, 0)
        fmt = self.objects.get(fmt_id & 0xFF) if fmt_id != 0xFFFFFFFF else None
        fl, align, line_align, lead, trail = (fmt[1:] if isinstance(fmt, tuple) and fmt[0] == "format"
                                               else (0, 0, 0, 1 / 6, 1 / 6))
        met = font.metrics
        units = met.units
        cs = self.canvas.fonts
        line_h = (met.win_ascent + met.win_descent + max(0, met.line_gap)) / units * em
        pad_l, pad_r = lead * em, trail * em
        width = w - pad_l - pad_r if w > 0 else 0.0

        def adv_of(ch):
            f = cs.for_char(font, name, ch, bool(style & 1), bool(style & 2)) or font
            return f.advance(cs.glyph(f, ch))

        lines = _wrap(text, lambda s: sum(adv_of(c) for c in s) * em, width if not fl & 0x1000 else 0.0)
        total_h = line_h * len(lines)
        top = y if line_align == 0 or h <= 0 else y + (h - total_h) / 2 if line_align == 1 else y + h - total_h
        rtl = bool(fl & 1)
        saved = self.clip
        if w > 0 and h > 0 and not fl & 0x4000:
            self.clip = self.clip + ((self.rect_path(x, y, w, h), False),)
        m = self.matrix()
        for i, line in enumerate(lines):
            lw = sum(adv_of(c) for c in line) * em
            a = align if not rtl else (2 - align if align != 1 else 1)
            if w <= 0:
                lx = x + pad_l if a == 0 else x - lw / 2 if a == 1 else x - lw - pad_r
            else:
                lx = x + pad_l if a == 0 else x + (w - lw) / 2 if a == 1 else x + w - pad_r - lw
            base_y = top + i * line_h + met.win_ascent / units * em
            self._line(line, lx, base_y, em, font, name, style, fake_b, fake_i, color, alpha, m, rtl)
        self.clip = saved

    def _line(self, line: str, x: float, y: float, em: float, font, name, style, fake_b, fake_i, color, alpha, m,
              rtl: bool) -> None:
        cs = self.canvas.fonts
        advs = []
        for ch in line:
            f = cs.for_char(font, name, ch, bool(style & 1), bool(style & 2)) or font
            advs.append(f.advance(cs.glyph(f, ch)))
        shaped, advs, src = shape(line, advs)
        shaped, order = displayed(shaped, rtl) if (rtl or has_rtl(shaped)) else (shaped, list(range(len(shaped))))
        X = (m[0] * em, m[1] * em)
        Y = (-m[2] * em, -m[3] * em)  # up: against the y axis
        ox, oy = m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]
        tm_dev = (X[0], X[1], Y[0], Y[1], ox, oy)
        if fake_i:
            tm_dev = mul((1.0, 0.0, 0.2, 1.0, 0.0, 0.0), tm_dev)
        where = [0.0] * len(shaped)
        pos = 0.0
        for vi in order:
            where[vi] = pos
            pos += advs[vi]
        placed = []
        for i, ch in enumerate(shaped):
            f = cs.for_char(font, name, ch, bool(style & 1), bool(style & 2)) or font
            g = cs.glyph(f, ch)
            f.use(g, ch)
            placed.append((f, g, where[i], src[i]))
        self._apply_clip()
        base = self.canvas.base
        em_page = math.hypot(*Y) * self.canvas.page_scale()
        for f, start, items, words in glyph_runs(placed, self.canvas.svg):
            tm = mul((1.0, 0.0, 0.0, 1.0, start, 0.0), mul(tm_dev, base))
            self.canvas.text(f, [(tm, items)], color, words or None, bold=fake_b, stroke_w=em_page * 0.03, alpha=alpha)
        units = font.metrics.units
        for on, pos_u, size_u in ((style & 4, font.metrics.under_pos, font.metrics.under_size),
                                  (style & 8, font.metrics.strike_pos, font.metrics.strike_size)):
            if not on:
                continue
            y0, y1 = (pos_u - size_u / 2) / units, (pos_u + size_u / 2) / units
            q = [(ox + Y[0] * y0, oy + Y[1] * y0), (ox + X[0] * pos + Y[0] * y0, oy + X[1] * pos + Y[1] * y0),
                 (ox + X[0] * pos + Y[0] * y1, oy + X[1] * pos + Y[1] * y1), (ox + Y[0] * y1, oy + Y[1] * y1)]
            self.canvas.fill([("m", *q[0]), ("l", *q[1]), ("l", *q[2]), ("l", *q[3]), ("h",)], False, ("rgb", color),
                             alpha)

    def _driver_string(self, flags: int, r: _Reader) -> None:
        brush, opts, has_matrix, n = r.u32(), r.u32(), r.u32(), r.u32()
        glyphs = list(struct.unpack_from(f"<{n}H", r.d, r.p))
        r.p += 2 * n
        pos = r.points(n, False)
        extra = r.floats(6) if has_matrix else None
        got = self._font(flags)
        if got is None or got[0] is None or not n:
            return
        font, fake_b, _fake_i, em, style, name = got
        paint, alpha = self._brush(flags, brush)
        color = paint[1] if paint and paint[0] == "rgb" else (0, 0, 0)
        m = self.matrix()
        if extra:
            m = mul(extra, m)
        cs = self.canvas.fonts
        if opts & 4:  # realized advance: only the first position counts
            x0, y0 = pos[0]
            pos = []
            x = x0
            for g in glyphs:
                pos.append((x, y0))
                f = font
                gid = cs.glyph(f, chr(g)) if opts & 1 else g
                x += f.advance(gid) * em
        for (x, y), g in zip(pos, glyphs):
            if opts & 1:
                ch = chr(g)
                f = cs.for_char(font, name, ch, bool(style & 1), bool(style & 2)) or font
                gid = cs.glyph(f, ch)
            else:
                f, gid = font, g
                from .gdi import Player
                ch = Player._glyph_text(font, g)
            f.use(gid, ch)
            X = (m[0] * em, m[1] * em)
            Y = (-m[2] * em, -m[3] * em)
            ox, oy = m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]
            tm = mul((X[0], X[1], Y[0], Y[1], ox, oy), self.canvas.base)
            self._apply_clip()
            self.canvas.text(f, [(tm, [gid.to_bytes(2, "big")])], color, ch or None, bold=fake_b, alpha=alpha)


def _relative(r: _Reader) -> int:
    b = r.d[r.p]
    if b & 0x80:
        v = ((b & 0x7F) << 8) | r.d[r.p + 1]
        r.p += 2
        return v - 0x8000 if v & 0x4000 else v
    r.p += 1
    return b - 0x80 if b & 0x40 else b


def _point_at(pts: list, i: int):
    return pts[min(i, len(pts) - 1)]


def _cardinal(pts: list, tension: float, closed: bool) -> list:
    """A cardinal spline through the points as Beziers (GDI+ curves: control points a third of the tension along
    the neighbours' chord)."""
    n = len(pts)
    if n < 2:
        return []
    t = tension / 3
    out = [("m", *pts[0])]
    count = n if closed else n - 1
    for i in range(count):
        p0 = pts[(i - 1) % n] if closed or i > 0 else pts[0]
        p1 = pts[i]
        p2 = pts[(i + 1) % n]
        p3 = pts[(i + 2) % n] if closed or i + 2 < n else pts[-1]
        c1 = (p1[0] + t * (p2[0] - p0[0]), p1[1] + t * (p2[1] - p0[1]))
        c2 = (p2[0] - t * (p3[0] - p1[0]), p2[1] - t * (p3[1] - p1[1]))
        out.append(("c", *c1, *c2, *p2))
    if closed:
        out.append(("h",))
    return out


def _wrap(text: str, measure, width: float) -> list[str]:
    """Lines of the text that fit the width (0: no wrapping): at spaces, or anywhere in a word too long and in
    Chinese, Japanese and Korean text."""
    out = []
    for para in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if width <= 0 or measure(para) <= width:
            out.append(para)
            continue
        line = ""
        tokens = []
        word = ""
        for ch in para:
            if ch == " ":
                tokens.append(word + " ")
                word = ""
            elif 0x2E80 <= ord(ch) <= 0x9FFF:
                if word:
                    tokens.append(word)
                    word = ""
                tokens.append(ch)
            else:
                word += ch
        if word:
            tokens.append(word)
        for tok in tokens:
            if line and measure((line + tok).rstrip()) > width:
                out.append(line.rstrip())
                line = ""
            while not line and measure(tok.rstrip()) > width and len(tok) > 1:
                k = len(tok) - 1
                while k > 1 and measure(tok[:k]) > width:
                    k -= 1
                out.append(tok[:k])
                tok = tok[k:]
            line += tok
        out.append(line.rstrip())
    return out


def _ends(path: list, which: int) -> list:
    """Each open figure's first (which 0) or last (-1) point, with the direction pointing out of the line there."""
    figures, cur = [], []
    for op in path:
        if op[0] == "m":
            if len(cur) > 1:
                figures.append(cur)
            cur = [op[1:3]]
        elif op[0] == "h":
            cur = []
        elif op[0] == "l":
            cur.append(op[1:3])
        elif op[0] == "c":
            cur += [op[1:3], op[3:5], op[5:7]]
    if len(cur) > 1:
        figures.append(cur)
    out = []
    for pts in figures:
        seq = pts if which == 0 else pts[::-1]
        end = seq[0]
        for q in seq[1:]:
            dx, dy = end[0] - q[0], end[1] - q[1]
            n = math.hypot(dx, dy)
            if n > 1e-9:
                out.append((end, (dx / n, dy / n)))
                break
    return out


def _custom_cap(cap: tuple, pt, d, w: float) -> list:
    """A custom line cap at a line's end, in device units: (path, filled) pairs. Its own coordinates are in pen widths
    (times its width scale) with y pointing out of the line and x across it, the line's end at the origin."""
    (x, y), (ux, uy) = pt, d
    vx, vy = -uy, ux

    def P(a, b):  # a along the line (outwards), b across it
        return (x + ux * a + vx * b, y + uy * a + vy * b)

    if cap[0] == "arrow":
        _k, width, height, inset, filled, scale = cap
        s = w * scale
        hw, h, m = width * s / 2, height * s, inset * s
        tip, left, right = P(0, 0), P(-h, -hw), P(-h, hw)
        if filled:
            return [([("m", *tip), ("l", *left), ("l", *P(-h + m, 0)), ("l", *right), ("h",)], True)]
        return [([("m", *left), ("l", *tip), ("l", *right)], False)]
    _k, fill, line, scale = cap
    s = w * scale
    out = []
    for segs, filled in ((fill, True), (line, False)):
        if not segs:
            continue
        mapped = []
        for op in segs:
            c = op[1:]
            pts = [P(c[i + 1] * s, c[i] * s) for i in range(0, len(c), 2)]
            mapped.append((op[0], *[v for q in pts for v in q]))
        out.append((mapped, filled))
    return out


def _cap_shape(kind: int, pt, d, w: float) -> list | None:
    """A line cap GDI+ draws at the end of a dashed line or a line with two different caps, in device units:
    square, round and triangle reach half the width past the end; anchors (round, square, diamond, arrow) sit on it."""
    (x, y), (ux, uy) = pt, d
    vx, vy = -uy, ux

    def P(a, b):  # a along the line (outwards), b across it
        return (x + ux * a + vx * b, y + uy * a + vy * b)

    def poly(*pts):
        return [("m", *pts[0])] + [("l", *q) for q in pts[1:]] + [("h",)]

    h = w / 2
    if kind == 1:
        return poly(P(0, -h), P(h, -h), P(h, h), P(0, h))
    if kind == 3:
        return poly(P(0, -h), P(h, 0), P(0, h))
    if kind in (2, 0x12):
        r = h if kind == 2 else w
        k = 0.5523 * r
        return [("m", x + r, y), ("c", x + r, y + k, x + k, y + r, x, y + r), ("c", x - k, y + r, x - r, y + k, x - r, y),
                ("c", x - r, y - k, x - k, y - r, x, y - r), ("c", x + k, y - r, x + r, y - k, x + r, y), ("h",)]
    if kind == 0x11:
        a = w / math.sqrt(2)
        return poly(P(-a, -a), P(a, -a), P(a, a), P(-a, a))
    if kind == 0x13:
        return poly(P(w, 0), P(0, w), P(-w, 0), P(0, -w))
    if kind == 0x14:
        return poly(P(0, 0), P(-2 * w, w), P(-2 * w, -w))
    return None
