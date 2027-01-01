"""Metadata XML cleaning/escaping for DOCX (control characters) and EPUB (']]>')."""

import xml.etree.ElementTree as ET
import zipfile

import pytest

import bookport
from bookport import Book, Metadata

HTML = '<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>t</title></head><body><p>x</p></body></html>'


def _make_book(title: str, authors: list[str] | None = None, description: str = "") -> Book:
    book = Book(Metadata(title=title, authors=authors or ["Author"], language="en", description=description))
    book.add("c.xhtml", HTML, spine=True)
    return book


@pytest.mark.parametrize("bad_char", ["\x00", "\x01", "\x0b", "\ufffe"])
def test_docx_strips_xml_control_chars_from_metadata(tmp_path, bad_char):
    out = tmp_path / "control.docx"
    book = _make_book(
        title=f"Title{bad_char}Clean",
        authors=[f"Alice{bad_char}Smith"],
        description=f"Desc{bad_char}Text",
    )
    book.write(out)

    read_back = bookport.read(out)
    assert read_back.metadata.title == "TitleClean"
    with zipfile.ZipFile(out) as zf:
        ET.fromstring(zf.read("docProps/core.xml"))


def test_epub_escapes_cdata_end_marker_in_metadata(tmp_path):
    out = tmp_path / "cdata.epub"
    book = _make_book(title="A ]]> B", authors=["Auth ]]> Or"], description="Desc ]]> End")
    book.write(out)

    read_back = bookport.read(out)
    assert read_back.metadata.title == "A ]]> B"
    assert read_back.metadata.authors == ["Auth ]]> Or"]


def test_plain_metadata_roundtrips_unchanged_for_docx_and_epub(tmp_path):
    for ext in ("docx", "epub"):
        out = tmp_path / f"plain.{ext}"
        _make_book(title="Plain Title").write(out)
        assert bookport.read(out).metadata.title == "Plain Title"


@pytest.mark.parametrize("ext", ["docx", "odt"])
def test_office_description_preserves_line_breaks(tmp_path, ext):
    out = tmp_path / f"description.{ext}"
    _make_book(
        title="  Sample  title\n  continued ",
        description=" First   line\twith words \n  \n Second\tparagraph \n Final   line ",
    ).write(out)

    metadata = bookport.read(out).metadata
    assert metadata.description == "First line with words\n\nSecond paragraph\nFinal line"
    assert metadata.title == "Sample title continued"
