"""Scene breaks (<hr>) survive round trips through DOCX, ODT and RTF."""

import io
import zipfile

import pytest

import bookport
from bookport.fmt import rtf


def _html_of(book):
    return "".join(res.data.decode("utf-8") for _, res in book.documents())


def _body_tags(book):
    tags = []
    for href, _ in book.documents():
        body = book.tree(href).find("body")
        if body is not None:
            tags.extend(el.tag for el in body)
    return tags


def _docx_bytes(body_xml, styles_xml=None):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            + (
                '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
                if styles_xml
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
        z.writestr(
            "word/_rels/document.xml.rels",
            '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + (
                '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles"'
                ' Target="styles.xml"/>'
                if styles_xml
                else ""
            )
            + "</Relationships>",
        )
        z.writestr(
            "word/document.xml",
            '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"<w:body>{body_xml}</w:body></w:document>",
        )
        if styles_xml:
            z.writestr("word/styles.xml", styles_xml)
    return buf.getvalue()


def _odt_bytes(body_xml, auto_styles="", styles_xml=None):
    ns = (
        'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
        'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
        'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0"'
    )
    content = (
        f'<?xml version="1.0" encoding="UTF-8"?><office:document-content {ns}>'
        f"<office:automatic-styles>{auto_styles}</office:automatic-styles>"
        f"<office:body><office:text>{body_xml}</office:text></office:body></office:document-content>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("mimetype", "application/vnd.oasis.opendocument.text", compress_type=zipfile.ZIP_STORED)
        z.writestr("content.xml", content)
        if styles_xml is not None:
            z.writestr("styles.xml", f'<?xml version="1.0" encoding="UTF-8"?><office:document-styles {ns}>{styles_xml}</office:document-styles>')
    return buf.getvalue()


@pytest.mark.parametrize("ext", ["epub", "docx", "odt", "rtf"])
def test_scene_break_round_trip_keeps_hr(tmp_path, ext):
    """Control from #35: fails without the fix for docx, odt and rtf."""
    src = tmp_path / "scene.html"
    src.write_text(
        "<html><head><title>T</title></head><body>"
        "<p>End of one scene.</p><hr/><p>The next morning.</p>"
        "</body></html>",
        encoding="utf-8",
    )
    mid = tmp_path / f"scene.{ext}"
    back_html = tmp_path / f"back_{ext}.html"
    bookport.read(src).write(mid)
    bookport.read(mid).write(back_html)
    page = back_html.read_text(encoding="utf-8")
    between = page[page.index("End of one scene.</p>") + 21 : page.index("<p>The next morning.")]
    assert between.strip() == "<hr/>"


def test_scene_break_survives_chain_across_office_formats(tmp_path):
    src = tmp_path / "chain.html"
    src.write_text(
        "<html><head><title>T</title></head><body><p>First.</p><hr/><p>Second.</p></body></html>",
        encoding="utf-8",
    )
    docx_p = tmp_path / "a.docx"
    odt_p = tmp_path / "b.odt"
    rtf_p = tmp_path / "c.rtf"
    bookport.read(src).write(docx_p)
    bookport.read(docx_p).write(odt_p)
    bookport.read(odt_p).write(rtf_p)
    back = bookport.read(rtf_p)
    assert "hr" in _body_tags(back)
    assert "First." in back.text() and "Second." in back.text()


def test_docx_bottom_border_rules_and_controls(tmp_path):
    body = (
        "<w:p><w:r><w:t>Before</w:t></w:r></w:p>"
        '<w:p><w:pPr><w:pBdr><w:bottom w:val="single" w:sz="6" w:space="1" w:color="auto"/></w:pBdr></w:pPr></w:p>'
        '<w:p><w:pPr><w:pBdr><w:bottom w:val="double"/></w:pBdr></w:pPr><w:r><w:rPr><w:i/></w:rPr><w:t xml:space="preserve"> </w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pBdr><w:bottom w:val="none"/></w:pBdr></w:pPr></w:p>'
        '<w:p><w:pPr><w:pBdr><w:bottom w:val="nil"/></w:pBdr></w:pPr></w:p>'
        '<w:p><w:pPr><w:pBdr><w:top w:val="single"/></w:pBdr></w:pPr></w:p>'
        '<w:p><w:pPr><w:pBdr><w:bottom w:val="single"/></w:pBdr></w:pPr><w:r><w:t>Bordered text</w:t></w:r></w:p>'
        "<w:p/>"
        "<w:p><w:r><w:t>After</w:t></w:r></w:p>"
    )
    path = tmp_path / "rules.docx"
    path.write_bytes(_docx_bytes(body))
    book = bookport.read(path)
    assert _body_tags(book) == ["p", "hr", "hr", "p", "p", "p", "p", "p", "p"]
    assert "Bordered text" in book.text()


def test_docx_style_inherited_bottom_border(tmp_path):
    styles = (
        '<?xml version="1.0"?><w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
        '<w:style w:type="paragraph" w:styleId="SceneBreak"><w:name w:val="Scene Break"/>'
        '<w:basedOn w:val="Normal"/><w:pPr><w:pBdr><w:bottom w:val="single" w:sz="6"/></w:pBdr></w:pPr></w:style>'
        "</w:styles>"
    )
    body = (
        '<w:p><w:pPr><w:pStyle w:val="SceneBreak"/></w:pPr></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="SceneBreak"/><w:pBdr><w:bottom w:val="none"/></w:pBdr></w:pPr></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="SceneBreak"/></w:pPr><w:r><w:t>Not empty</w:t></w:r></w:p>'
    )
    path = tmp_path / "styled.docx"
    path.write_bytes(_docx_bytes(body, styles_xml=styles))
    book = bookport.read(path)
    assert _body_tags(book) == ["hr", "p", "p"]
    assert "Not empty" in book.text()


def test_odt_horizontal_line_and_controls(tmp_path):
    styles = (
        "<office:styles>"
        '<style:style style:name="Standard" style:family="paragraph"/>'
        '<style:style style:name="Horizontal_20_Line" style:display-name="Horizontal Line" style:family="paragraph" '
        'style:parent-style-name="Standard">'
        '<style:paragraph-properties fo:border-bottom="0.06pt solid #808080"/>'
        "</style:style>"
        "</office:styles>"
    )
    auto = (
        '<style:style style:name="P_child" style:family="paragraph" style:parent-style-name="Horizontal_20_Line"/>'
        '<style:style style:name="P_override" style:family="paragraph" style:parent-style-name="Horizontal_20_Line">'
        '<style:paragraph-properties fo:border-bottom="none"/></style:style>'
        '<style:style style:name="P_border" style:family="paragraph" style:parent-style-name="Standard">'
        '<style:paragraph-properties fo:border-bottom="0.5pt solid #000000"/></style:style>'
        '<style:style style:name="P_zero" style:family="paragraph" style:parent-style-name="Standard">'
        '<style:paragraph-properties fo:border-bottom="0pt solid #000000"/></style:style>'
    )
    body = (
        "<text:p>Before</text:p>"
        '<text:p text:style-name="Horizontal_20_Line"/>'
        '<text:p text:style-name="P_child"/>'
        '<text:p text:style-name="P_border"/>'
        '<text:p text:style-name="P_override"/>'
        '<text:p text:style-name="P_zero"/>'
        '<text:p text:style-name="Horizontal_20_Line">Still text</text:p>'
        "<text:p/>"
        "<text:p>After</text:p>"
    )
    path = tmp_path / "rules.odt"
    path.write_bytes(_odt_bytes(body, auto_styles=auto, styles_xml=styles))
    book = bookport.read(path)
    assert _body_tags(book) == ["p", "hr", "hr", "hr", "p", "p", "p", "p", "p"]
    assert "Still text" in book.text()


def test_odt_horizontal_line_without_styles_xml(tmp_path):
    body = '<text:p>One</text:p><text:p text:style-name="Horizontal_20_Line"/><text:p>Two</text:p>'
    path = tmp_path / "nostyles.odt"
    path.write_bytes(_odt_bytes(body, styles_xml=None))
    book = bookport.read(path)
    assert _body_tags(book) == ["p", "hr", "p"]


def test_rtf_bottom_border_rules_and_controls():
    src = (
        rb"{\rtf1\ansi"
        rb"\pard Before\par"
        rb"\pard\brdrb\brdrs\brdrw10\brsp20\par"
        rb"\pard\brdrb\brdrs\brdrt\brdrnone\par"
        rb"\pard\brdrb\brdrnone\par"
        rb"\pard\brdrb\brdrnil\par"
        rb"\pard\brdrt\brdrs\par"
        rb"\pard\brdrb\brdrs Bordered text\par"
        rb"\pard\par"
        rb"\pard After\par}"
    )
    book = rtf.from_bytes(src)
    tags = _body_tags(book)
    assert tags.count("hr") == 2
    assert tags[:9] == ["p", "hr", "hr", "p", "p", "p", "p", "p", "p"]
    assert "Bordered text" in book.text()


def test_rtf_trailing_rule_emits_once():
    with_par = rtf.from_bytes(rb"{\rtf1\ansi\pard Before\par\pard\brdrb\brdrs\par}")
    without_par = rtf.from_bytes(rb"{\rtf1\ansi\pard Before\par\pard\brdrb\brdrs}")
    assert _body_tags(with_par).count("hr") == 1
    assert _body_tags(without_par).count("hr") == 1


def test_rtf_rule_separates_lists():
    src = (
        rb"{\rtf1\ansi"
        rb"{\listtable{\list\listtemplateid1{\listlevel\levelnfc23\levelnfcn23\levelstartat1}\listid1}}"
        rb"{\listoverridetable{\listoverride\listid1\listoverridecount0\ls1}}"
        rb"\pard\ls1\ilvl0{\listtext *\tab}First\par"
        rb"\pard\brdrb\brdrs\brdrw10\brsp20\par"
        rb"\pard\ls1\ilvl0{\listtext *\tab}Second\par}"
    )
    book = rtf.from_bytes(src)
    tags = _body_tags(book)
    assert tags[:3] == ["ul", "hr", "ul"]
    html = _html_of(book)
    assert "First" in html and "Second" in html
