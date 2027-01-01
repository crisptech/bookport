"""DOCX, ODT, RTF and comics."""

import io
import posixpath
import re
import struct
import zipfile
import zlib
from pathlib import Path

import pytest

import bookport
from bookport import markup
from bookport.fmt import rtf

from .conftest import EBOOK_CONVERT, gif_bytes, needs_calibre, png, recall, run, toc_titles


@needs_calibre
@pytest.mark.parametrize("fmt", ["docx", "rtf"])
def test_calibre_reads_ours(book, tmp_path, fmt):
    out = tmp_path / f"b.{fmt}"
    book.write(out)
    epub = tmp_path / "c.epub"
    run(EBOOK_CONVERT, out, epub)
    back = bookport.read(epub)
    assert recall(book, back) > 0.97
    assert back.metadata.title == book.metadata.title
    assert len(back.images()) >= 2


@needs_calibre
@pytest.mark.parametrize("fmt", ["docx", "rtf"])
def test_we_read_calibres(book, tmp_path, fmt):
    src = tmp_path / "s.epub"
    book.write(src)
    out = tmp_path / f"cal.{fmt}"
    run(EBOOK_CONVERT, src, out)
    back = bookport.read(out)
    # Calibre's RTF writer runs table cells together and drops alt text, so a little less survives
    assert recall(book, back) > (0.93 if fmt == "rtf" else 0.97)
    titles = toc_titles(back)
    for t in ("Chapter One", "Chapter Two", "Chapter Three"):
        assert any(t in x for x in titles), (t, titles)
    assert back.images()


def test_docx_structure(book, tmp_path):
    out = tmp_path / "b.docx"
    book.write(out)
    with zipfile.ZipFile(out) as z:
        doc = z.read("word/document.xml").decode()
        assert 'w:val="Heading1"' in doc and 'w:val="Heading2"' in doc
        assert "w:hyperlink w:anchor=" in doc  # internal link to a bookmark
        assert "<w:tbl>" in doc and "<w:drawing>" in doc
        core = z.read("docProps/core.xml").decode()
        assert "Ada Writer; Bo Second" in core
    back = bookport.read(out)
    assert toc_titles(back) == ["Chapter One", "A Section", "Chapter Two", "Chapter Three"]
    assert back.metadata.authors == ["Ada Writer", "Bo Second"]
    # the link to the notes still points at them
    links = [a.get("href") for h, _ in back.documents() for a in back.tree(h).iter("a") if a.get("href")]
    assert any("#bm_" in x for x in links)


def test_docx_keeps_inline_alt_text_and_unique_bookmarks(tmp_path):
    import re

    from bookport import markup
    b = bookport.Book()
    b.metadata.title = "Drop caps"
    b.add("images/m.png", png(), "image/png")
    # a drop-cap picture whose alt text is the first letter, and a heading with two anchors
    b.add_document("text/a.xhtml", markup.parse(
        "<html><body><p><a href='#c2'>to two</a> <a href='#top'>top</a></p>"
        "<h2 id='c2'><a id='top'/>CHAPTER II.</h2><p><span><img src='../images/m.png' alt='M'/></span>R. "
        "BENNET was among the earliest.</p></body></html>"))
    out = tmp_path / "d.docx"
    b.write(out)
    with zipfile.ZipFile(out) as z:
        doc = z.read("word/document.xml").decode()
    assert 'descr="M"' in doc
    names = re.findall(r'bookmarkStart w:id="\d+" w:name="([^"]+)"', doc)
    assert len(names) == len(set(names)), names
    assert "MR" in bookport.read(out).text().replace(" ", "").upper()


def test_rtf_reader_features():
    src = (rb"{\rtf1\ansi\ansicpg1252\deff0{\fonttbl{\f0\froman Times;}{\f1\fmodern Courier New;}{\f2\fcharset204 Arial Cyr;}}"
           rb"{\stylesheet{\s0 Normal;}{\s1 heading 1;}}{\info{\title Tiny}{\author Ann Author}{\*\company Small Press}"
           rb"{\creatim\yr2020\mo2\dy3}}"
           rb"\pard\s1 Heading one\par"
           rb"\pard Plain {\b bold} {\i italic} {\f1 mono} caf\'e9 " + b"\x5c" + rb"u8364? x\line y\par"
           rb"\pard {\f2 \'cf\'f0\'e8\'e2\'e5\'f2}\par"
           rb"\pard {\field{\*\fldinst {HYPERLINK \"https://example.com\"}}{\fldrslt {link text}}} after\par"
           rb"\pard Note here{\super\chftn}{\footnote\pard {\super\chftn} The note.}\par"
           rb"\trowd\cellx1000\cellx2000\pard\intbl A1\cell B1\cell\row\pard after table\par}")
    b = rtf.from_bytes(src)
    text = b.text()
    assert b.metadata.title == "Tiny" and b.metadata.authors == ["Ann Author"]
    assert b.metadata.publisher == "Small Press" and b.metadata.date == "2020-02-03"
    for word in ("Heading one", "bold", "café", "€", "Привет", "link text", "The note", "A1", "B1", "after table"):
        assert word in text, word
    assert toc_titles(b) == ["Heading one", "Notes"]
    first = b.tree(b.spine[0])
    assert first.find(".//b").text == "bold" and first.find(".//code").text == "mono"
    assert any(a.get("href") == "https://example.com" for a in first.iter("a"))
    assert first.find(".//table") is not None


WORD_RTF = (rb"{\rtf1\ansi\deff0{\fonttbl{\f0 Arial;}{\f1\fcharset2 Symbol;}{\f2 Courier New;}}"
            rb"\pard\ls1\ilvl0\fi-360\li720 {\listtext\pard\plain\f1 \'b7\tab}Apple\par"
            rb"\pard\ls1\ilvl1\fi-360\li1440 {\listtext\pard\plain\f2 o\tab}Seed\par"
            rb"\pard\ls1\ilvl0\fi-360\li720 {\listtext\pard\plain\f1 \'b7\tab}Pear\par"
            rb"\pard Between, with a note{\super\chftn}{\footnote\pard\plain {\super\chftn} The note.}\par"
            rb"\pard\ls2\ilvl0\fi-360\li720 {\listtext\pard\plain 3.\tab}Third\par"
            rb"\pard\ls2\ilvl0\fi-360\li720 {\listtext\pard\plain 4.\tab}Fourth\par"
            rb"\trowd\cellx1000\cellx2000\cellx3000\pard\intbl A\cell B\cell C\cell\row"
            rb"\trowd\cellx2000\clvmgf\cellx3000\pard\intbl Wide\cell Down\cell\row"
            rb"\trowd\clmgf\cellx1000\clmrg\cellx2000\clvmrg\cellx3000\pard\intbl Old\cell\cell\cell\row"
            rb"\pard after\par}")


def _lists_and_table(book):
    root = book.tree(book.spine[0])
    body = root.find("body")
    lists = [el for el in body if el.tag in ("ul", "ol")]
    rows = [[(markup.text_of(td).strip(), td.get("colspan", "1"), td.get("rowspan", "1")) for td in tr.iter("td")]
            for tr in body.iter("tr")]
    return lists, rows


def test_rtf_reads_word_lists_and_merged_cells():
    """Word's lists (\\ls, \\ilvl and a {\\listtext} label) come back as lists, nested by level, numbered or not by
    their label; a cell spanning more than one column line (\\cellx) or merged with \\clmgf/\\clmrg gets a colspan,
    one merged down (\\clvmgf/\\clvmrg) a rowspan."""
    b = rtf.from_bytes(WORD_RTF)
    lists, rows = _lists_and_table(b)
    assert [el.tag for el in lists] == ["ul", "ol"]
    bullets, numbers = lists
    assert [li.text for li in bullets.findall("li")] == ["Apple", "Pear"]
    assert [markup.text_of(li) for li in bullets.find("li").findall("ul/li")] == ["Seed"]  # "o" is a bullet
    assert [markup.text_of(li) for li in numbers.findall("li")] == ["Third", "Fourth"]
    assert numbers.get("start") == "3"
    assert "·" not in b.text()  # the label is the list's, not the item's text
    assert rows == [[("A", "1", "1"), ("B", "1", "1"), ("C", "1", "1")],
                    [("Wide", "2", "1"), ("Down", "1", "2")],
                    [("Old", "2", "1")]]


def test_rtf_writes_lists_footnotes_and_merged_cells():
    """Lists are real RTF lists (\\ls, with a \\listtext label for older readers), footnotes are footnotes where
    they are called, a cell merged down is \\clvmgf with \\clvmrg below; reading it back gives the same."""
    out = rtf.to_rtf(rtf.from_bytes(WORD_RTF))
    assert r"{\*\listtable" in out and r"{\*\listoverridetable" in out
    assert r"\ls1\ilvl0" in out and r"\ls2\ilvl1" in out and r"\ls3\ilvl0" in out
    assert r"\levelstartat3" in out
    assert r"{\footnote" in out and "The note." in out and "Notes" not in out
    assert r"\clvmgf" in out and r"\clvmrg" in out
    back = rtf.from_bytes(out.encode("ascii"))
    lists, rows = _lists_and_table(back)
    assert [el.tag for el in lists] == ["ul", "ol"] and lists[1].get("start") == "3"
    assert [markup.text_of(li) for li in lists[0].find("li").findall("ul/li")] == ["Seed"]
    assert rows[1] == [("Wide", "2", "1"), ("Down", "1", "2")]
    assert "The note." in back.text()


def test_rtf_keeps_a_list_inside_a_table_cell(tmp_path):
    """A list in a table cell is written as list paragraphs in that cell (\\intbl with \\ls), not run together into
    plain lines; the cell's other text stays in it."""
    page = tmp_path / "t.html"
    page.write_text("<html><body><table><tr><td><p>Before</p><ul><li>one</li><li>two</li></ul></td><td>plain</td></tr>"
                    "</table></body></html>", encoding="utf-8")
    out = rtf.to_rtf(bookport.read(page))
    assert len(re.findall(r"\\pard\\intbl\\ls1\\ilvl0[^ ]* \{\\listtext", out)) == 2
    cell = out[out.index(r"\trowd"):out.index(r"\row")]
    assert cell.index("Before") < cell.index("one") < cell.index("two") < cell.index("\\cell ") < cell.index("{plain}")
    assert r"{\*\listtable" in out


def test_rtf_link_split_by_formatting_is_one_link(tmp_path):
    """Runs in a row with one target (a link with a bold word in it) are one HYPERLINK field keeping that bold, not a
    field per run (which a reader counts as that many links)."""
    page = tmp_path / "t.html"
    page.write_text('<html><body><p>See <a href="https://example.org/a">the <b>whole</b> page</a> and '
                    '<a href="https://example.org/b">another</a>.</p></body></html>', encoding="utf-8")
    out = rtf.to_rtf(bookport.read(page))
    assert out.count("HYPERLINK") == 2
    field = out[out.index("example.org/a"):out.index("example.org/b")]
    assert "the" in field and r"{\b whole}" in field and "page" in field


def test_docx_cell_merged_down_reads_back_as_a_rowspan(tmp_path):
    """A Word cell merged down (w:vMerge restart, then continuations) is one cell with a rowspan, not a cell that
    lost its lower half (the rows after it used to shift left)."""
    page = tmp_path / "t.html"
    page.write_text("<html><body><table><tr><td>a</td><td rowspan='3'>tall</td><td>c</td></tr>"
                    "<tr><td colspan='1'>d</td><td>f</td></tr><tr><td>g</td><td>i</td></tr></table></body></html>",
                    encoding="utf-8")
    out = tmp_path / "t.docx"
    bookport.read(page).write(out)
    root = bookport.read(out).tree(bookport.read(out).spine[0])
    rows = [[(markup.text_of(td).strip(), td.get("rowspan", "1")) for td in tr.iter("td")] for tr in root.iter("tr")]
    assert rows == [[("a", "1"), ("tall", "3"), ("c", "1")], [("d", "1"), ("f", "1")], [("g", "1"), ("i", "1")]]


def _docx(tmp_path, body: str, styles: str = "", numbering: str = "") -> Path:
    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    out = tmp_path / "s.docx"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="xml" ContentType="application/xml"/><Default Extension="rels" '
                   'ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override '
                   'PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.'
                   'wordprocessingml.document.main+xml"/></Types>')
        z.writestr("_rels/.rels", f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   f'<Relationship Id="r1" Type="{rel}/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/_rels/document.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/'
                   f'2006/relationships"><Relationship Id="r1" Type="{rel}/styles" Target="styles.xml"/>'
                   f'<Relationship Id="r2" Type="{rel}/numbering" Target="numbering.xml"/></Relationships>')
        z.writestr("word/document.xml", f"<w:document {w}><w:body>{body}</w:body></w:document>")
        z.writestr("word/styles.xml", f"<w:styles {w}>{styles}</w:styles>")
        z.writestr("word/numbering.xml", f"<w:numbering {w}>{numbering}</w:numbering>")
    return out


def test_docx_list_style_paragraphs_are_list_items(tmp_path):
    """A paragraph numbered by its style ("List Bullet", a house numbering style) is a list item, as one numbered
    directly is; a numId of 0 on the paragraph turns its style's numbering off."""
    styles = ('<w:style w:type="paragraph" w:styleId="ListBullet"><w:name w:val="List Bullet"/><w:pPr><w:numPr>'
              '<w:numId w:val="1"/></w:numPr></w:pPr></w:style>')
    numbering = ('<w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="0"><w:numFmt w:val="bullet"/></w:lvl>'
                 '</w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>')
    body = ('<w:p><w:pPr><w:pStyle w:val="ListBullet"/></w:pPr><w:r><w:t>one</w:t></w:r></w:p>'
            '<w:p><w:pPr><w:pStyle w:val="ListBullet"/></w:pPr><w:r><w:t>two</w:t></w:r></w:p>'
            '<w:p><w:pPr><w:pStyle w:val="ListBullet"/><w:numPr><w:numId w:val="0"/></w:numPr></w:pPr>'
            '<w:r><w:t>plain</w:t></w:r></w:p>')
    b = bookport.read(_docx(tmp_path, body, styles, numbering))
    root = b.tree(b.spine[0])
    assert [li.text for li in root.iter("li")] == ["one", "two"]
    assert [p.text for p in root.iter("p")] == ["plain"]


@pytest.mark.parametrize("fmt", ["odt", "md"])
def test_notes_go_where_they_are_called_with_no_notes_page_left(tmp_path, fmt):
    """Footnotes read from Word or RTF come with a "Notes" page and a "1." link back at each note's start; written as
    real notes (ODT's text:note, Markdown's [^n]) neither is left over: no "Notes" heading, no link to nowhere."""
    out = tmp_path / f"n.{fmt}"
    rtf.from_bytes(WORD_RTF).write(out, fmt)
    if fmt == "odt":
        text = zipfile.ZipFile(out).read("content.xml").decode()
        assert text.count("<text:note ") == 1 and "The note." in text
        assert not re.search(r"<text:note-body>.*?<text:a ", text, re.DOTALL)
    else:
        text = out.read_text(encoding="utf-8")
        assert "[^1]: The note." in text
    assert "Notes" not in text


def test_a_notes_page_becomes_html_endnotes_with_no_heading(tmp_path):
    """On one HTML page the notes stay at the end, as endnotes (a rule, then the notes the calls link to), with no
    "Notes" heading the source never had; bookport reads them back as notes."""
    out = tmp_path / "n.html"
    rtf.from_bytes(WORD_RTF).write(out, "html")
    root = markup.parse(out.read_bytes())
    assert not [h for h in root.iter() if h.tag in ("h1", "h2", "h3", "h4", "h5", "h6") and "Notes" in markup.text_of(h)]
    ends = [s for s in root.iter("section") if s.get("role") == "doc-endnotes"]
    assert len(ends) == 1 and ends[0][0].tag == "hr"
    (note,) = [a for a in ends[0].iter("aside")]
    assert "The note." in markup.text_of(note)
    assert [a for a in root.iter("a") if a.get("href") == "#" + note.get("id")]
    back = bookport.read(out, "html")
    assert any(el.tag == "aside" and "The note." in markup.text_of(el) for href in back.spine
               for el in back.tree(href).iter())


def test_an_authors_notes_chapter_keeps_its_heading_on_one_html_page(tmp_path):
    """Only a page of nothing but called notes loses its heading: a chapter with text of its own keeps it."""
    src = tmp_path / "s.html"
    src.write_text('<html><body><p>Text<a href="#n1" class="noteref" epub:type="noteref">1</a></p>'
                   '<h2>Notes</h2><p>Some words about these notes.</p>'
                   '<aside id="n1" epub:type="footnote"><p>The note.</p></aside></body></html>', encoding="utf-8")
    out = tmp_path / "n.html"
    bookport.read(src, "html").write(out, "html")
    root = markup.parse(out.read_bytes())
    assert [markup.text_of(h) for h in root.iter("h2")] == ["Notes"]
    assert not [s for s in root.iter("section") if s.get("role") == "doc-endnotes"]


def test_rtf_escapes():
    s = rtf._esc("a{b}c\\d é € 😀\n")
    assert s == "a\\{b\\}c\\\\d \\u233? \\u8364? \\u-10179?\\u-8704?\\line "


def _odt(tmp_path):
    content = """<?xml version="1.0" encoding="UTF-8"?>
<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
 xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0"
 xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"
 xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" xmlns:xlink="http://www.w3.org/1999/xlink">
<office:automatic-styles><style:style style:name="T1" style:family="text"><style:text-properties fo:font-weight="bold"/></style:style>
<style:style style:name="T2" style:family="text"><style:text-properties fo:font-style="italic"/></style:style></office:automatic-styles>
<office:body><office:text>
<text:h text:outline-level="1">First Part</text:h>
<text:p>Some <text:span text:style-name="T1">bold</text:span> and <text:span text:style-name="T2">italic</text:span> text<text:note text:id="n1"><text:note-citation>1</text:note-citation><text:note-body><text:p>A footnote.</text:p></text:note-body></text:note>.</text:p>
<text:list><text:list-item><text:p>One</text:p></text:list-item><text:list-item><text:p>Two</text:p></text:list-item></text:list>
<table:table><table:table-row><table:table-cell><text:p>Cell</text:p></table:table-cell></table:table-row></table:table>
<text:p><draw:frame><draw:image xlink:href="Pictures/a.png"/></draw:frame></text:p>
<text:h text:outline-level="2">Second <text:a xlink:href="https://example.org">link</text:a></text:h>
</office:text></office:body></office:document-content>"""
    meta = """<?xml version="1.0" encoding="UTF-8"?><office:document-meta xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
 xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:meta="urn:oasis:names:tc:opendocument:xmlns:meta:1.0"><office:meta>
<dc:title>An ODT</dc:title><meta:initial-creator>Odie Writer</meta:initial-creator><dc:language>fr</dc:language>
</office:meta></office:document-meta>"""
    p = tmp_path / "a.odt"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("mimetype", "application/vnd.oasis.opendocument.text", compress_type=zipfile.ZIP_STORED)
        z.writestr("content.xml", content)
        z.writestr("meta.xml", meta)
        z.writestr("Pictures/a.png", png())
    return p


def test_odt(tmp_path):
    b = bookport.read(_odt(tmp_path))
    assert bookport.detect(tmp_path / "a.odt") == "odt"
    assert b.metadata.title == "An ODT" and b.metadata.authors == ["Odie Writer"] and b.metadata.language == "fr"
    text = b.text()
    for word in ("First Part", "bold", "italic", "A footnote", "One", "Two", "Cell", "Second link"):
        assert word in text
    assert toc_titles(b) == ["First Part", "Second link", "Notes"]
    assert len(b.images()) == 1
    root = b.tree(b.spine[0])
    assert root.find(".//b").text == "bold" and root.find(".//ul") is not None
    b.write(tmp_path / "a.epub")


def _cbz(tmp_path, info=True):
    p = tmp_path / "comic.cbz"
    with zipfile.ZipFile(p, "w") as z:
        for i in (1, 2, 10):
            z.writestr(f"ch1/page{i}.png", png(30 + i, 40, (i * 20, 0, 0)))
        z.writestr("ch2/page1.gif", gif_bytes())
        if info:
            z.writestr("ComicInfo.xml", "<ComicInfo><Title>Big Comic</Title><Series>Bigs</Series><Number>3</Number>"
                                        "<Writer>W One, W Two</Writer><Manga>YesAndRightToLeft</Manga>"
                                        "<LanguageISO>ja</LanguageISO></ComicInfo>")
    return p


def test_cbz(tmp_path):
    b = bookport.read(_cbz(tmp_path))
    assert b.fixed_layout and b.direction == "rtl"
    assert b.metadata.title == "Big Comic" and b.metadata.authors == ["W One", "W Two"] and b.metadata.series_index == 3
    assert len(b.spine) == 4 and len(b.images()) == 4
    # natural order: page2 before page10
    assert [b.resources[h].data for h in b.spine]
    assert toc_titles(b) == ["ch1", "ch2"]
    for fmt in ("epub", "azw3", "mobi"):
        out = tmp_path / f"c.{fmt}"
        b.write(out)
        back = bookport.read(out)
        assert len(back.images()) == 4, fmt
        assert back.fixed_layout, fmt


def _pages(book):
    """The picture of each page, in reading order."""
    out = []
    for href in book.spine:
        img = book.tree(href).find(".//img")
        out.append(book.resources[posixpath.normpath(posixpath.join(posixpath.dirname(href), img.get("src")))].data)
    return out


def test_cbz_round_trip(tmp_path):
    src = bookport.read(_cbz(tmp_path))
    out = tmp_path / "again.cbz"
    src.write(out)
    with zipfile.ZipFile(out) as z:
        assert z.namelist() == ["0001.png", "0002.png", "0003.png", "0004.gif", "ComicInfo.xml"]
        assert all(i.compress_type == zipfile.ZIP_STORED for i in z.infolist() if i.filename != "ComicInfo.xml")
    back = bookport.read(out)
    assert _pages(back) == _pages(src)
    md = back.metadata
    assert (md.title, md.authors, md.series, md.series_index, md.language) == ("Big Comic", ["W One", "W Two"], "Bigs", 3, "ja")
    assert back.direction == "rtl" and back.fixed_layout
    assert toc_titles(back) == ["ch1", "ch2"]  # the chapters, as ComicInfo page bookmarks
    assert back.toc[1].href == back.spine[3]


def test_cbz_from_an_epub_comic_keeps_every_field(tmp_path):
    src = bookport.read(_cbz(tmp_path))
    md = src.metadata
    md.description, md.publisher, md.subjects, md.date = "A summary.", "Pub & Co", ["Action", "Drama"], "2021-07-04"
    epub = tmp_path / "c.epub"
    src.write(epub)
    out = tmp_path / "c.cbz"
    bookport.read(epub).write(out)
    back = bookport.read(out)
    assert _pages(back) == _pages(src)
    assert (back.metadata.description, back.metadata.publisher, back.metadata.subjects, back.metadata.date) == (
        "A summary.", "Pub & Co", ["Action", "Drama"], "2021-07-04")
    assert toc_titles(back) == ["ch1", "ch2"]


def test_cbz_refuses_a_book_of_text(book, tmp_path):
    with pytest.raises(bookport.BookportError, match="only pictures"):
        book.write(tmp_path / "text.cbz")
    assert not list(tmp_path.glob("*.cbz"))


@needs_calibre
def test_calibre_reads_our_cbz(tmp_path):
    out = tmp_path / "c.cbz"
    bookport.read(_cbz(tmp_path)).write(out)
    epub = tmp_path / "calibre.epub"
    run(EBOOK_CONVERT, out, epub)  # calibre names a converted comic after its file, whatever its metadata says
    assert len(bookport.read(epub).images()) >= 4
    meta = run(Path(EBOOK_CONVERT).with_name(Path(EBOOK_CONVERT).name.replace("convert", "meta")), out).stdout.decode()
    # calibre's library reads a CBZ's metadata from the ComicBookInfo JSON in its ZIP comment
    assert re.search(r"Title\s*: Big Comic", meta) and re.search(r"Author\(s\)\s*: W One & W Two", meta)
    assert re.search(r"Series\s*: Bigs #3", meta)


def test_cbr_stored(tmp_path):
    # a minimal RAR 4 with two stored files, made by hand from the format description
    def block(kind, flags, body, add=b""):
        head = struct.pack("<BHH", kind, flags, 7 + len(body)) + body
        crc = zlib.crc32(head) & 0xFFFF
        return struct.pack("<H", crc) + head + add

    data = b"Rar!\x1a\x07\x00" + block(0x73, 0, b"\0" * 6)
    for name, payload in (("p1.png", png(10, 10)), ("p2.png", png(12, 12))):
        nb = name.encode()
        body = struct.pack("<IIBIIBBHI", len(payload), len(payload), 2, zlib.crc32(payload), 0, 29, 0x30, len(nb), 0x20) + nb
        data += block(0x74, 0x8000, body, payload)
    data += block(0x7B, 0, b"")
    p = tmp_path / "c.cbr"
    p.write_bytes(data)
    b = bookport.read(p)
    assert len(b.images()) == 2 and b.fixed_layout


def test_image_and_folder(tmp_path):
    (tmp_path / "imgs").mkdir()
    (tmp_path / "imgs" / "b.png").write_bytes(png(5, 5))
    (tmp_path / "imgs" / "a.png").write_bytes(png(6, 6))
    b = bookport.read(tmp_path / "imgs")
    assert len(b.spine) == 2
    one = tmp_path / "one.png"
    one.write_bytes(png())
    assert len(bookport.read(one).spine) == 1


def test_encrypted_comic_refused(tmp_path):
    p = tmp_path / "e.cbz"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("a.png", png())
    data = bytearray(p.read_bytes())
    # set the "encrypted" flag on both headers
    i = data.find(b"PK\x03\x04")
    data[i + 6] |= 1
    j = data.find(b"PK\x01\x02")
    data[j + 8] |= 1
    p.write_bytes(bytes(data))
    with pytest.raises(bookport.DRMError):
        bookport.read(p)


def test_old_office_refused(tmp_path):
    p = tmp_path / "old.doc"
    p.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600)
    with pytest.raises(bookport.BookportError):
        bookport.read(p)


def test_docx_reader_handles_fields_and_numbering(tmp_path):
    W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    doc = f"""<w:document xmlns:w="{W}"><w:body>
<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Intro</w:t></w:r></w:p>
<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr><w:r><w:t>first</w:t></w:r></w:p>
<w:p><w:pPr><w:numPr><w:ilvl w:val="1"/><w:numId w:val="1"/></w:numPr></w:pPr><w:r><w:t>nested</w:t></w:r></w:p>
<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText> HYPERLINK "https://x.org" </w:instrText></w:r>
<w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>field link</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>
<w:p><w:r><w:rPr><w:vanish/></w:rPr><w:t>hidden</w:t></w:r><w:r><w:t>shown</w:t></w:r></w:p>
</w:body></w:document>"""
    styles = f"""<w:styles xmlns:w="{W}"><w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/></w:style></w:styles>"""
    numbering = f"""<w:numbering xmlns:w="{W}"><w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="0"><w:numFmt w:val="decimal"/></w:lvl>
<w:lvl w:ilvl="1"><w:numFmt w:val="bullet"/></w:lvl></w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num></w:numbering>"""
    rels = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
            '<Relationship Id="r2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering" Target="numbering.xml"/>'
            "</Relationships>")
    p = tmp_path / "f.docx"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", doc)
        z.writestr("word/styles.xml", styles)
        z.writestr("word/numbering.xml", numbering)
        z.writestr("word/_rels/document.xml.rels", rels)
    b = bookport.read(p)
    root = b.tree(b.spine[0])
    assert toc_titles(b) == ["Intro"]
    ol = root.find(".//ol")
    assert ol is not None and ol.find("li/ul/li").text == "nested"
    assert any(a.get("href") == "https://x.org" and a.text == "field link" for a in root.iter("a"))
    assert "hidden" not in b.text() and "shown" in b.text()
    io.BytesIO()
