"""Preserve paragraph alignment in an ODT export."""

import bookport
from bookport import markup


def test_odt_round_trip_paragraph_alignment(tmp_path):
    book = bookport.Book(bookport.Metadata(title="Alignment", authors=["A"]))
    book.add("chapter.xhtml", """<html xmlns="http://www.w3.org/1999/xhtml">
      <head><title>Alignment</title></head>
      <body>
        <p style="text-align:center">Centered</p>
        <p style="text-align:right">Right</p>
        <p style="text-align:justify">Justified</p>
        <p>Plain</p>
        <blockquote><p style="text-align:center">Quoted</p></blockquote>
      </body>
    </html>""", spine=True)
    path = tmp_path / "alignment.odt"
    book.write(path)

    result = bookport.read(path)
    paragraphs = {markup.text_of(p): (p.get("style"), p) for h, _ in result.documents() for p in result.tree(h).iter("p")}
    assert {name: style for name, (style, _) in paragraphs.items()} == {
        "Centered": "text-align: center",
        "Right": "text-align: right",
        "Justified": "text-align: justify",
        "Plain": None,
        "Quoted": "text-align: center",
    }
    assert any(result.tree(h).find(".//blockquote/p") is paragraphs["Quoted"][1] for h, _ in result.documents())
