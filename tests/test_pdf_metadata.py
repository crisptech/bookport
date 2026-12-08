"""Publication metadata in PDFs produced by the ebook converter."""

import xml.etree.ElementTree as ET

import pytest

import bookport
from bookport.pdf.objects import Name, Writer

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


def _external_pdf(tmp_path, packet):
    writer = Writer()
    pages = writer.reserve()
    page = writer.add({"Type": Name("Page"), "Parent": pages, "MediaBox": [0, 0, 72, 72]})
    writer.put(pages, {"Type": Name("Pages"), "Kids": [page], "Count": 1})
    catalog = {"Type": Name("Catalog"), "Pages": pages}
    if packet is not None:
        catalog["Metadata"] = writer.stream(packet, {"Type": Name("Metadata"), "Subtype": Name("XML")}, compress=False)
    root = writer.add(catalog)
    info = writer.add({"CreationDate": b"D:20240102030405Z", "Title": b"An external PDF"})
    pdf = tmp_path / "external.pdf"
    pdf.write_bytes(writer.finish(root, info))
    return pdf


@pytest.mark.parametrize("timestamp", ["2020-05-17T10:11:12Z", "2020-05-17T00:15:00+08:00", "2020-05-17T10:11"])
def test_pdf_reads_external_publication_timestamp_as_printed_date(tmp_path, timestamp):
    packet = f"""<x:xmpmeta xmlns:x="adobe:ns:meta/">
      <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
        <rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/">
          <dc:date><rdf:Seq><rdf:li>{timestamp}</rdf:li></rdf:Seq></dc:date>
          <dc:publisher><rdf:Bag><rdf:li>External Press</rdf:li></rdf:Bag></dc:publisher>
        </rdf:Description>
      </rdf:RDF>
    </x:xmpmeta>""".encode()
    metadata = bookport.read(_external_pdf(tmp_path, packet)).metadata
    assert metadata.publisher == "External Press"
    assert metadata.date == "2020-05-17"


@pytest.mark.parametrize("packet", [None, b"<xmpmeta><damaged>"])
def test_pdf_without_readable_xmp_uses_creation_date(tmp_path, packet):
    metadata = bookport.read(_external_pdf(tmp_path, packet)).metadata
    assert metadata.title == "An external PDF"
    assert metadata.date == "2024-01-02"
