"""GDI regions as lists of rectangles (as RGNDATA keeps them): combined band by band (AND, OR, XOR, DIFF, COPY)."""

from __future__ import annotations

from itertools import pairwise

AND, OR, XOR, DIFF, COPY = 1, 2, 3, 4, 5
MAX_RECTS = 20000


def _intervals(rects, y0: float, y1: float) -> list[tuple[float, float]]:
    xs = sorted((r[0], r[2]) for r in rects if r[1] <= y0 and r[3] >= y1 and r[2] > r[0])
    out: list[list[float]] = []
    for a, b in xs:
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def _inside(iv, x: float) -> bool:
    return any(a <= x < b for a, b in iv)


def _op(a, b, mode: int) -> list[tuple[float, float]]:
    pts = sorted({p for iv in (a, b) for seg in iv for p in seg})
    out: list[tuple[float, float]] = []
    for x0, x1 in pairwise(pts):
        m = (x0 + x1) / 2
        ia, ib = _inside(a, m), _inside(b, m)
        keep = (ia and ib) if mode == AND else (ia or ib) if mode == OR else (ia != ib) if mode == XOR \
            else (ia and not ib)
        if keep:
            if out and out[-1][1] == x0:
                out[-1] = (out[-1][0], x1)
            else:
                out.append((x0, x1))
    return out


def combine(a: list, b: list, mode: int) -> list:
    """Rectangles (x0, y0, x1, y1) of a MODE b."""
    if mode == COPY:
        return list(b)
    if mode == AND and (not a or not b):
        return []
    if mode == DIFF and not b:
        return list(a)
    ys = sorted({y for r in list(a) + list(b) for y in (r[1], r[3])})
    out: list[tuple[float, float, float, float]] = []
    prev: dict[tuple[float, float], int] = {}
    for y0, y1 in pairwise(ys):
        if y1 <= y0:
            continue
        cur: dict[tuple[float, float], int] = {}
        for x0, x1 in _op(_intervals(a, y0, y1), _intervals(b, y0, y1), mode):
            k = prev.get((x0, x1))
            if k is not None and out[k][3] == y0:  # the same span as the band above: one taller rectangle
                r = out[k]
                out[k] = (r[0], r[1], r[2], y1)
                cur[(x0, x1)] = k
            else:
                cur[(x0, x1)] = len(out)
                out.append((x0, y0, x1, y1))
        prev = cur
        if len(out) > MAX_RECTS:
            break
    return out


def offset(rects: list, dx: float, dy: float) -> list:
    return [(r[0] + dx, r[1] + dy, r[2] + dx, r[3] + dy) for r in rects]


def bounds(rects: list):
    if not rects:
        return None
    return (min(r[0] for r in rects), min(r[1] for r in rects), max(r[2] for r in rects), max(r[3] for r in rects))
