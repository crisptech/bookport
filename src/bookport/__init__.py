"""bookport: read and write ebooks in every common and rare format, in pure Python.

    import bookport
    book = bookport.read("novel.mobi")          # -> Book
    book.write("novel.epub")                     # format from the extension
    bookport.convert("novel.fb2", "novel.pdf", page_size="a5", text_size="normal")
    bookport.formats()                           # {"epub": {"name": ..., "read": True, "write": True}, ...}
    bookport.unpack("help.chm")                  # [("index.html", b"..."), ...]: the files inside a CHM or LIT

or from a terminal: ``bookport novel.mobi novel.epub``.
"""

from __future__ import annotations

__version__ = "0.5.0"

from typing import TYPE_CHECKING

from .errors import BookportError, DRMError

if TYPE_CHECKING:
    from .book import Book, Landmark, Metadata, Resource, TocEntry
    from .registry import convert, detect, formats, read, unpack

__all__ = [
    "Book",
    "BookportError",
    "DRMError",
    "Landmark",
    "Metadata",
    "Resource",
    "TocEntry",
    "__version__",
    "convert",
    "detect",
    "formats",
    "read",
    "unpack",
]


_FROM = {**dict.fromkeys(("Book", "Landmark", "Metadata", "Resource", "TocEntry"), "book"),
         **dict.fromkeys(("convert", "detect", "formats", "read", "unpack"), "registry")}


def __getattr__(name: str):
    # loaded when first asked for: a program that only writes PDFs or draws metafiles with bookport starts 40 ms sooner
    import importlib
    if name in _FROM:
        value = getattr(importlib.import_module(f"{__name__}.{_FROM[name]}"), name)
        globals()[name] = value
        return value
    if name in ("djvu", "ps"):  # bookport.djvu.to_pdf, bookport.ps.to_pdf
        return importlib.import_module(f"{__name__}.{name}")
    raise AttributeError(f"module 'bookport' has no attribute {name!r}")
