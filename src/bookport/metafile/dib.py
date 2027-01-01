"""Device-independent bitmaps as metafiles hold them ([MS-WMF] 2.2.2.9 DeviceIndependentBitmap): a
BITMAPCOREHEADER or BITMAPINFOHEADER (and the V4/V5 forms), a colour table, then the rows bottom up (or top down),
1, 4, 8, 16, 24 or 32 bits a pixel, plain, with bit fields, or RLE8/RLE4; JPEG and PNG inside are passed on."""

from __future__ import annotations

import struct
from dataclasses import dataclass

from .. import limits
from ..images import decode_png


@dataclass
class Picture:
    width: int
    height: int
    rgb: bytes | None  # rows top to bottom
    alpha: bytes | None = None
    jpeg: bytes | None = None  # a JPEG kept as it is (DCTDecode)
    mono: bool = False  # 1 bit a pixel: colours may come from the DC (pattern brushes)
    bits: bytes | None = None  # the 0/1 value of each pixel, for monochrome pictures


def header_size(data: bytes, off: int = 0) -> int:
    """The size of the BITMAPINFO (header and colour table) at off."""
    size = struct.unpack_from("<I", data, off)[0]
    if size == 12:
        bpp = struct.unpack_from("<H", data, off + 10)[0]
        return 12 + (3 << bpp if bpp <= 8 else 0)
    bpp, comp = struct.unpack_from("<HI", data, off + 14)
    used = struct.unpack_from("<I", data, off + 32)[0]
    n = used or (1 << bpp if bpp <= 8 else 0)
    extra = 12 if comp in (3, 6) and size == 40 else 0
    return size + extra + 4 * n


def decode(info: bytes, bits: bytes, usage: int = 0, keep_alpha: bool = False) -> Picture:
    """``info``: the BITMAPINFO; ``bits``: the pixel data. ``usage`` 1 (DIB_PAL_COLORS) has palette indexes, drawn
    here as grey levels of the index."""
    size = struct.unpack_from("<I", info, 0)[0]
    if size == 12:
        w, h, _planes, bpp = struct.unpack_from("<HHHH", info, 4)
        comp, used, entry = 0, 0, 3
    else:
        w, h, _planes, bpp, comp = struct.unpack_from("<iiHHI", info, 4)
        used = struct.unpack_from("<I", info, 32)[0]
        entry = 4
    top_down = h < 0
    h = abs(h)
    w = abs(w)
    if w == 0 or h == 0:
        raise ValueError("empty bitmap")
    if comp == 4:
        return Picture(w, h, None, jpeg=bits)
    if comp == 5:
        r = decode_png(bits)
        rgb, alpha = _split(r.pixels, r.mode, r.width * r.height)
        return Picture(r.width, r.height, rgb, alpha if keep_alpha else None)
    if comp in (0, 3, 6) and ((w * bpp + 31) // 32) * 4 * (h - 1) >= len(bits):
        raise ValueError("bitmap pixels cut short")  # a size the pixels don't fill: damaged (GDI refuses it too)
    limits.check_pixels(w, h)
    pal_off = size
    masks = None
    if comp in (3, 6):
        if size == 40:
            n = 3 if comp == 3 else 4
            masks = struct.unpack_from(f"<{n}I", info, size)
            pal_off = size + 4 * n
        else:
            masks = struct.unpack_from("<4I", info, 40)
    palette = []
    if bpp <= 8:
        n = min(used, 1 << bpp) or (1 << bpp)  # biClrUsed past 2^bpp: damaged, never more entries than indexes
        for i in range(n):
            p = pal_off + entry * i
            if usage == 1:
                v = (i * 255 // max(1, n - 1)) if p + 2 > len(info) else i & 255
                palette.append((v, v, v))
            elif p + 3 <= len(info):
                b, g, r = info[p:p + 3]
                palette.append((r, g, b))
            else:
                palette.append((0, 0, 0))
    if comp in (1, 2):
        idx = _rle(bits, w, h, 8 if comp == 1 else 4)
        return _indexed(idx, w, h, palette, bpp, top_down=False)
    stride = ((w * bpp + 31) // 32) * 4
    rows = []
    for y in range(h):
        ry = y if top_down else h - 1 - y
        rows.append(bits[ry * stride:(ry + 1) * stride].ljust(stride, b"\0"))
    if bpp <= 8:
        per = 8 // bpp
        out = bytearray()
        for row in rows:
            if bpp == 8:
                out += row[:w]
            else:
                mask = (1 << bpp) - 1
                for x in range(w):
                    out.append((row[x // per] >> (8 - bpp * (x % per + 1))) & mask)
        return _indexed(bytes(out), w, h, palette, bpp, top_down=True)
    rgb = bytearray(3 * w * h)
    alpha = bytearray(w * h) if keep_alpha and bpp == 32 else None
    if bpp == 24:
        for y, row in enumerate(rows):
            seg = row[:3 * w]
            o = 3 * w * y
            rgb[o:o + 3 * w:3] = seg[2::3]
            rgb[o + 1:o + 3 * w:3] = seg[1::3]
            rgb[o + 2:o + 3 * w:3] = seg[0::3]
    elif bpp == 32 and masks is None:
        for y, row in enumerate(rows):
            seg = row[:4 * w]
            o = 3 * w * y
            rgb[o:o + 3 * w:3] = seg[2::4]
            rgb[o + 1:o + 3 * w:3] = seg[1::4]
            rgb[o + 2:o + 3 * w:3] = seg[0::4]
            if alpha is not None:
                alpha[w * y:w * (y + 1)] = seg[3::4]
    elif bpp in (16, 32):
        if masks is None:
            masks = (0x7C00, 0x03E0, 0x001F)
        shifts = [_shift(m) for m in masks[:3]]
        fmt = "<H" if bpp == 16 else "<I"
        step = bpp // 8
        for y, row in enumerate(rows):
            for x in range(w):
                v = struct.unpack_from(fmt, row, x * step)[0]
                o = 3 * (w * y + x)
                for k in range(3):
                    m, s, top = shifts[k]
                    rgb[o + k] = ((v & m) >> s) * 255 // top if top else 0
    else:
        raise ValueError(f"{bpp}-bit bitmap")
    if alpha is not None and not any(alpha):
        alpha = None  # an unused fourth byte: opaque
    return Picture(w, h, bytes(rgb), bytes(alpha) if alpha is not None else None)


def _shift(m: int) -> tuple[int, int, int]:
    if not m:
        return 0, 0, 0
    s = (m & -m).bit_length() - 1
    return m, s, m >> s


def _indexed(idx: bytes, w: int, h: int, palette, bpp: int, top_down: bool) -> Picture:
    pal = list(palette) + [(0, 0, 0)] * (256 - len(palette))
    tr = bytes(p[0] for p in pal[:256])
    tg = bytes(p[1] for p in pal[:256])
    tb = bytes(p[2] for p in pal[:256])
    rgb = bytearray(3 * w * h)
    rgb[0::3] = idx.translate(tr)
    rgb[1::3] = idx.translate(tg)
    rgb[2::3] = idx.translate(tb)
    mono = bpp == 1
    return Picture(w, h, bytes(rgb), mono=mono, bits=idx if mono else None)


def _rle(data: bytes, w: int, h: int, bits: int) -> bytes:
    """RLE8 / RLE4 to one index byte a pixel, rows top to bottom."""
    out = bytearray(w * h)
    x, y = 0, 0  # y counts from the bottom row
    i = 0
    n = len(data)

    def put(v: int) -> None:
        nonlocal x
        if 0 <= x < w and 0 <= y < h:
            out[(h - 1 - y) * w + x] = v
        x += 1

    while i + 1 < n:
        count, val = data[i], data[i + 1]
        i += 2
        if count:
            for k in range(count):
                put(val if bits == 8 else (val >> 4 if k % 2 == 0 else val & 15))
        elif val == 0:
            x, y = 0, y + 1
        elif val == 1:
            break
        elif val == 2:
            if i + 1 >= n:
                break
            x += data[i]
            y += data[i + 1]
            i += 2
        else:
            if bits == 8:
                for k in range(val):
                    put(data[i + k] if i + k < n else 0)
                i += val + (val & 1)
            else:
                nbytes = (val + 1) // 2
                for k in range(val):
                    b = data[i + k // 2] if i + k // 2 < n else 0
                    put(b >> 4 if k % 2 == 0 else b & 15)
                i += nbytes + (nbytes & 1)
    return bytes(out)


def _split(pixels: bytes, mode: str, n: int) -> tuple[bytes, bytes | None]:
    if mode == "RGB":
        return pixels, None
    if mode == "RGBA":
        rgb = bytearray(3 * n)
        rgb[0::3], rgb[1::3], rgb[2::3] = pixels[0::4], pixels[1::4], pixels[2::4]
        return bytes(rgb), pixels[3::4]
    if mode == "L":
        rgb = bytearray(3 * n)
        rgb[0::3] = rgb[1::3] = rgb[2::3] = pixels
        return bytes(rgb), None
    if mode == "LA":
        g = pixels[0::2]
        rgb = bytearray(3 * n)
        rgb[0::3] = rgb[1::3] = rgb[2::3] = g
        return bytes(rgb), pixels[1::2]
    raise ValueError(mode)
