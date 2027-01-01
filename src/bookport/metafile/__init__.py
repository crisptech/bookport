"""Windows metafiles (EMF, EMF+ and WMF) as PDF and SVG, in pure Python from Microsoft's published specifications
([MS-EMF], [MS-EMFPLUS], [MS-WMF]): no LibreOffice, no GDI.

    from bookport import metafile
    metafile.to_pdf("chart.emf", "chart.pdf")   # one page the size of the picture's frame
    metafile.to_svg("logo.wmf", "logo.svg")

The picture is drawn on the PostScript reader's PDF device (ps.device): text stays text (embedded TrueType subsets of
the fonts the file names, found on the system as Windows finds them), and the SVG holds it as SVG text. Both take a
path or the file's bytes (a gzip-compressed .emz or .wmz too), write ``dst`` when given (else return the bytes) and
add to ``notes`` what they couldn't draw as it was (records counted by name)."""

from __future__ import annotations

import gzip
import os
import zlib
from pathlib import Path

from .. import limits
from ..errors import BookportError

__all__ = ["kind", "to_pdf", "to_svg"]

DAMAGE = (IndexError, KeyError, ValueError, TypeError, OverflowError, ZeroDivisionError, MemoryError, RecursionError,
          __import__("struct").error, zlib.error)


def _data(src) -> tuple[bytes, str]:
    if isinstance(src, (bytes, bytearray, memoryview)):
        data, name = bytes(src), "file"
    else:
        path = Path(src)
        if not path.is_file():
            raise BookportError(f"No such file: {path}")
        data, name = path.read_bytes(), path.name
    if data[:2] == b"\x1f\x8b":  # .emz / .wmz
        try:
            data = limits.inflate(data, 16 + zlib.MAX_WBITS)
        except (zlib.error, OSError, EOFError, gzip.BadGzipFile):
            raise BookportError(f"Damaged compressed metafile: {name}") from None
    return data, name


def kind(data: bytes) -> str:
    """"emf" or "wmf" (placeable or not); BookportError for anything else."""
    if len(data) >= 44 and data[:4] == b"\x01\x00\x00\x00" and data[40:44] == b" EMF":
        return "emf"
    if data[:4] == b"\xd7\xcd\xc6\x9a":
        return "wmf"
    if len(data) >= 18 and data[:2] in (b"\x01\x00", b"\x02\x00") and data[2:4] == b"\x09\x00":
        return "wmf"
    raise BookportError("This isn't a Windows metafile (EMF or WMF)")


def draw(data: bytes, doc, notes: list[str], skip_transforms: bool = False) -> tuple[float, float]:
    """The picture as one page of ``doc`` (a ps.device.Document); its size in points."""
    if kind(data) == "emf":
        from . import emf
        return emf.convert(data, doc, notes, skip_transforms)
    from . import wmf
    return wmf.convert(data, doc, notes, skip_transforms)


def _save(data: bytes, dst) -> bytes | Path:
    if dst is None:
        return data
    dst = Path(dst)
    tmp = dst.with_name(f".bookport-{dst.name}.tmp")
    try:
        tmp.write_bytes(data)
        tmp.replace(dst)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return dst


def to_pdf(src, dst: str | os.PathLike | None = None, notes: list[str] | None = None) -> bytes | Path:
    from ..ps.device import Document
    data, name = _data(src)
    got: list[str] = []
    with limits.reading():
        try:
            doc = Document()
            draw(data, doc, got)
            pdf = doc.finish()
        except BookportError:
            raise
        except DAMAGE as e:
            raise BookportError(f"Damaged metafile: {name} ({type(e).__name__})") from None
    if notes is not None:
        notes.extend(got)
    return _save(pdf, dst)


def to_svg(src, dst: str | os.PathLike | None = None, notes: list[str] | None = None) -> bytes | Path:
    from ..ps.tosvg import SvgDocument, _Svg
    data, name = _data(src)
    got: list[str] = []
    with limits.reading():
        try:
            doc = SvgDocument()
            draw(data, doc, got)
            svg = _Svg(doc).page(*doc.svg_pages[0]).encode("utf-8")
        except BookportError:
            raise
        except DAMAGE as e:
            raise BookportError(f"Damaged metafile: {name} ({type(e).__name__})") from None
    if notes is not None:
        notes.extend(got)
    return _save(svg, dst)
