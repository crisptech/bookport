"""Publication metadata in PDFs produced by the ebook converter."""

import xml.etree.ElementTree as ET

import pytest

import bookport

_DC = "{http://purl.org/dc/elements/1.1/}"
_RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"


@pytest.mark.parametrize("published", ["2020", "2020-05", "2020-05-17"])
def test_pdf_publication_metadata_round_trip(book, tmp_path, published):
    book.metadata.publisher = "Éditions A & B <Press>"
    book.metadata.date = published
    source = tmp_path / "book.epub"
    pdf = tmp_path / "book.pdf"
    book.write(source)
    bookport.convert(source, pdf)
    metadata = bookport.read(pdf).metadata
    assert metadata.publisher == book.metadata.publisher
    assert metadata.date == published
    assert metadata.title == book.metadata.title
    assert metadata.authors == book.metadata.authors


def test_pdf_xml_metadata_in_independent_reader(book, tmp_path):
    pymupdf = pytest.importorskip("pymupdf")
    book.metadata.publisher = "Éditions A & B <Press>"
    book.metadata.date = "2020-05-17"
    pdf = tmp_path / "book.pdf"
    book.write(pdf)
    with pymupdf.open(pdf) as doc:
        assert not doc.metadata["creationDate"].startswith("D:20200517")
        xmp = ET.fromstring(doc.get_xml_metadata())
    assert xmp.findtext(f".//{_DC}publisher/{_RDF}Bag/{_RDF}li") == book.metadata.publisher
    assert xmp.findtext(f".//{_DC}date/{_RDF}Seq/{_RDF}li") == book.metadata.date


def test_pdf_without_publication_date_keeps_creation_date_fallback(book, tmp_path):
    book.metadata.publisher = "Just the publisher"
    book.metadata.date = ""
    pdf = tmp_path / "book.pdf"
    book.write(pdf)
    metadata = bookport.read(pdf).metadata
    assert metadata.publisher == book.metadata.publisher
    assert metadata.date
