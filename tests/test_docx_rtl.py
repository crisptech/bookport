"""A paragraph's direction in DOCX: written as <w:bidi/>, read back as dir="rtl"."""

import io
import zipfile

import bookport
from bookport import Book, Metadata

HE = "שלום עולם"
AR = "مرحبا بالعالم"


def book_with(paragraphs):
    """A book whose one document holds the given (html, text) paragraphs."""
    b = Book(Metadata(title="Direction", authors=["A"], language="he"))
    body = "".join(paragraphs)
    b.add(
        "c.xhtml",
        '<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml">'
        f"<head><title>t</title></head><body>{body}</body></html>",
        spine=True,
    )
    return b


def document_xml(book, tmp_path, name="out.docx"):
    path = tmp_path / name
    book.write(path)
    with zipfile.ZipFile(path) as z:
        return z.read("word/document.xml").decode()


def paragraph_xml(xml, text):
    """The <w:p> around a given text, so assertions do not spill into the next one."""
    start = xml.rindex("<w:p>", 0, xml.index(text))
    end = xml.index("</w:p>", xml.index(text)) + len("</w:p>")
    return xml[start:end]


def test_an_rtl_paragraph_is_written_as_bidi(tmp_path):
    xml = document_xml(book_with([f'<p dir="rtl">{HE}</p>']), tmp_path)
    paragraph = paragraph_xml(xml, HE)
    assert "<w:bidi/>" in paragraph
    assert "<w:rtl/>" in paragraph


def test_its_neighbour_stays_left_to_right(tmp_path):
    """The control: only the marked paragraph is changed."""
    xml = document_xml(book_with([f'<p dir="rtl">{HE}</p><p>left to right</p>']), tmp_path)
    rtl, ltr = paragraph_xml(xml, HE), paragraph_xml(xml, "left to right")
    assert "<w:bidi/>" in rtl
    assert "<w:bidi/>" not in ltr and "<w:rtl/>" not in ltr


def test_css_direction_rtl_is_kept_too(tmp_path):
    xml = document_xml(book_with([f'<p style="direction: rtl">{AR}</p>']), tmp_path)
    assert "<w:bidi/>" in paragraph_xml(xml, AR)


def test_direction_is_inherited_from_a_container(tmp_path):
    xml = document_xml(book_with([f'<div dir="rtl"><p>{HE}</p></div>']), tmp_path)
    assert "<w:bidi/>" in paragraph_xml(xml, HE)


def test_right_alignment_alone_is_not_direction(tmp_path):
    """The control the issue names: text-align:right survives, unchanged."""
    xml = document_xml(book_with(['<p style="text-align:right">CONTROL</p>']), tmp_path)
    paragraph = paragraph_xml(xml, "CONTROL")
    assert 'w:val="right"' in paragraph
    assert "<w:bidi/>" not in paragraph


def test_a_bidi_paragraph_is_read_as_rtl(tmp_path):
    document = docx_document(
        [
            f"<w:p><w:pPr><w:bidi/></w:pPr><w:r><w:rPr><w:rtl/></w:rPr><w:t>{HE}</w:t></w:r></w:p>",
            "<w:p><w:r><w:t>left to right</w:t></w:r></w:p>",
        ]
    )
    path = tmp_path / "in.docx"
    path.write_bytes(docx_bytes(document))
    book = bookport.read(path)
    html = "".join(x.data.decode() for _, x in book.documents())
    assert f'<p dir="rtl">{HE}</p>' in html
    assert '<p dir="rtl">left to right</p>' not in html
    assert "left to right" in html


def test_a_round_trip_keeps_the_direction(tmp_path):
    source = tmp_path / "in.docx"
    source.write_bytes(
        docx_bytes(
            docx_document(
                [f"<w:p><w:pPr><w:bidi/></w:pPr><w:r><w:t>{HE}</w:t></w:r></w:p>"]
            )
        )
    )
    book = bookport.read(source)
    path = tmp_path / "round.docx"
    book.write(path)
    again = bookport.read(path)
    html = "".join(x.data.decode() for _, x in again.documents())
    assert f'<p dir="rtl">{HE}</p>' in html


def test_a_bidi_list_item_is_read_as_rtl(tmp_path):
    document = docx_document(
        [
            (
                "<w:p><w:pPr><w:bidi/><w:numPr>"
                '<w:ilvl w:val="0"/><w:numId w:val="1"/>'
                f"</w:numPr></w:pPr><w:r><w:t>{HE}</w:t></w:r></w:p>"
            )
        ],
        numbering=True,
    )
    path = tmp_path / "list.docx"
    path.write_bytes(docx_bytes(document))
    book = bookport.read(path)
    html = "".join(x.data.decode() for _, x in book.documents())
    assert f'<li dir="rtl">{HE}</li>' in html


def docx_document(body, numbering=False):
    """One Word document part, with the parts a reader needs beside it."""
    return {
        "document": (
            '<?xml version="1.0"?><w:document '
            'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"<w:body>{''.join(body)}</w:body></w:document>"
        ),
        "numbering": numbering,
    }


def docx_bytes(document):
    document, numbering = document["document"], document["numbering"]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            + (
                '<Override PartName="/word/numbering.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"/>'
                if numbering
                else ""
            )
            + "</Types>",
        )
        z.writestr(
            "_rels/.rels",
            '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"'
            ' Target="word/document.xml"/></Relationships>',
        )
        z.writestr("word/document.xml", document)
        z.writestr(
            "word/_rels/document.xml.rels",
            '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + (
                '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering"'
                ' Target="numbering.xml"/>'
                if numbering
                else ""
            )
            + "</Relationships>",
        )
        if numbering:
            z.writestr(
                "word/numbering.xml",
                '<?xml version="1.0"?><w:numbering xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="0"><w:numFmt w:val="bullet"/>'
                '<w:lvlText w:val="•"/></w:lvl></w:abstractNum>'
                '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num></w:numbering>',
            )
    return buffer.getvalue()
