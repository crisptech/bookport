"""Which side a right-to-left paragraph stands at, in the words each format has for it: Word's "right" is the side a
line ends at, so the left one here, and LibreOffice takes OpenDocument's "start" for the left whatever the direction."""

import re
import zipfile

import pytest

import bookport
from bookport import Book, Metadata

CASES = {  # style -> (Word's jc, OpenDocument's text-align, the alignment read back)
    "": (None, "right", None),
    "text-align: start": (None, "right", None),
    "text-align: right": (None, "right", None),
    "text-align: left": ("right", "left", "left"),
    "text-align: end": ("right", "left", "left"),
    "text-align: center": ("center", "center", "center"),
}


def written(path, style, direction="rtl"):
    b = Book(Metadata(title="T", language="he"))
    b.add("c.xhtml", '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>T</title></head><body>'
          f'<p dir="{direction}" style="{style}">AB</p></body></html>', spine=True)
    b.write(path)
    html = "".join(r.data.decode() for _, r in bookport.read(path).documents())
    tag = re.search(r"<p([^>]*)>AB", html).group(1)
    found = re.search(r"text-align: (\w+)", tag)
    return 'dir="rtl"' in tag, found and found.group(1)


@pytest.mark.parametrize("style", CASES)
def test_word(tmp_path, style):
    back = written(tmp_path / "x.docx", style)
    with zipfile.ZipFile(tmp_path / "x.docx") as z:
        xml = z.read("word/document.xml").decode()
    p = xml[xml.rindex("<w:p>", 0, xml.index("AB")):xml.index("AB")]
    jc = re.search(r'<w:jc w:val="(\w+)"', p)
    assert (jc and jc.group(1)) == CASES[style][0]
    assert back == (True, CASES[style][2])


@pytest.mark.parametrize("style", CASES)
def test_opendocument(tmp_path, style):
    back = written(tmp_path / "x.odt", style)
    with zipfile.ZipFile(tmp_path / "x.odt") as z:
        xml = z.read("content.xml").decode()
    name = re.search(r'<text:p text:style-name="([^"]+)">AB', xml).group(1)
    props = xml[xml.index(f'style:name="{name}"'):]
    assert re.search(r'fo:text-align="(\w+)"', props).group(1) == CASES[style][1]
    assert back == (True, CASES[style][2])


@pytest.mark.parametrize("ext", ["docx", "odt", "rtf"])
def test_left_to_right_paragraphs_are_as_before(tmp_path, ext):
    assert written(tmp_path / f"x.{ext}", "text-align: right", "ltr") == (False, "right")
    assert written(tmp_path / f"y.{ext}", "", "ltr") == (False, None)


def test_a_paragraphs_own_css_direction_wins_over_the_one_around_it(tmp_path):
    from bookport.flow import book_blocks
    b = Book(Metadata(title="T"))
    b.add("c.xhtml", '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>T</title></head><body dir="rtl"><p>a</p>'
          '<p style="direction: ltr">b</p><div style="direction: ltr"><p>c</p><p dir="rtl">d</p></div></body></html>', spine=True)
    assert [x.direction for x in book_blocks(b)] == ["rtl", "ltr", "ltr", "rtl"]
