"""Dublin Core publication fields in a PDF catalog's XMP stream."""

import xml.etree.ElementTree as ET

from ..markup import parse_xml

_DC = "http://purl.org/dc/elements/1.1/"
_RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"


def publication_packet(publisher: str, date: str) -> bytes:
    root = ET.Element("x:xmpmeta", {"xmlns:x": "adobe:ns:meta/", "xmlns:rdf": _RDF, "xmlns:dc": _DC})
    rdf = ET.SubElement(root, "rdf:RDF")
    description = ET.SubElement(rdf, "rdf:Description", {"rdf:about": ""})
    for field, container, value in (("publisher", "Bag", publisher), ("date", "Seq", date)):
        if value:
            prop = ET.SubElement(description, f"dc:{field}")
            values = ET.SubElement(prop, f"rdf:{container}")
            ET.SubElement(values, "rdf:li").text = value
    return ET.tostring(root, encoding="utf-8")


def read_publication(xmp: bytes) -> tuple[str, str]:
    root = parse_xml(xmp, "PDF XMP metadata")

    def first(field: str) -> str:
        for prop in root.iter(f"{{{_DC}}}{field}"):
            for item in prop.iter(f"{{{_RDF}}}li"):
                if item.text and item.text.strip():
                    return item.text.strip()
            if prop.text and prop.text.strip():
                return prop.text.strip()
        return ""

    return first("publisher"), first("date")
