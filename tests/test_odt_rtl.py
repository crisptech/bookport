"""Ordinary ODT paragraphs keep their direction and explicit physical alignment."""

import xml.etree.ElementTree as ET
import zipfile

from bookport import Book, Metadata
from bookport.fmt import odt


def _book_with(body):
    book = Book(Metadata(title="Direction", language="he"))
    book.add(
        "c.xhtml",
        '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Direction</title></head>'
        f"<body>{body}</body></html>",
        spine=True,
    )
    return book


def test_writing_direction_and_alignment_are_separate(tmp_path):
    path = tmp_path / "direction.odt"
    _book_with(
        '<p dir="rtl">שלום</p>'
        '<div style="direction: rtl"><p style="text-align: left">Inherited</p>'
        '<p style="text-align: right">Physical right</p><p dir="ltr">Reset</p></div>'
        '<p style="text-align: right">Right aligned only</p>'
    ).write(path)

    with zipfile.ZipFile(path) as package:
        content = ET.fromstring(package.read("content.xml"))
    q = odt.q
    properties = {
        style.get(q("style", "name")): style.find(q("style", "paragraph-properties"))
        for style in content.iter(q("style", "style"))
    }
    paragraphs = {
        "".join(p.itertext()): properties.get(p.get(q("text", "style-name")))
        for p in content.iter(q("text", "p"))
    }
    mode = q("style", "writing-mode")
    align = q("fo", "text-align")
    assert paragraphs["שלום"] is not None
    assert paragraphs["שלום"].get(mode) == "rl-tb"
    assert paragraphs["Inherited"].get(mode) == "rl-tb"
    assert paragraphs["Inherited"].get(align) == "left"
    assert paragraphs["Physical right"].get(align) == "right"
    assert paragraphs["Reset"] is None
    assert paragraphs["Right aligned only"].get(mode) is None


def test_odt_paragraph_direction_round_trip(tmp_path):
    path = tmp_path / "direction.odt"
    _book_with(
        '<p dir="rtl" style="text-align: left">שלום</p>'
        '<p style="direction: rtl">Explicit CSS</p><p>Unchanged</p>'
    ).write(path)

    restored = odt.read(path)
    paragraphs = {
        "".join(p.itertext()): p
        for href, _ in restored.documents()
        for p in restored.tree(href).iter("p")
    }
    assert paragraphs["שלום"].get("dir") == "rtl"
    assert paragraphs["שלום"].get("style") == "text-align: left"
    assert paragraphs["Explicit CSS"].get("dir") == "rtl"
    assert "dir" not in paragraphs["Unchanged"].attrib
