"""A standard font that leaves out /Widths is measured from Adobe's metrics.

Helvetica, Times and Courier (and their bold and italic cuts) may be used
without a /Widths table, as the format allows. Before, bookport gave every
character 500 (600 for Courier) thousandths of an em, so words placed one by
one were joined when read back.
"""

import lzma
from pathlib import Path

import pytest

import bookport
from bookport.pdf.reader import _standard_widths

pymupdf = pytest.importorskip("pymupdf")

WORDS = [
    "Illuminating",
    "wildfires",
    "mimic",
    "little",
    "millions",
    "while",
    "lilies",
    "sing",
]
FONTS = Path(bookport.__file__).parent / "fonts"


def placed_one_by_one(tmp_path, name, fontname, fontfile=None):
    """Each word is its own text-show, placed by the font's real width."""
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    font = pymupdf.Font(fontname, str(fontfile)) if fontfile else pymupdf.Font(fontname)
    x = 50.0
    for word in WORDS:
        options = {"fontname": "F1" if fontfile else fontname, "fontsize": 12}
        if fontfile:
            options["fontfile"] = str(fontfile)
        page.insert_text((x, 100), word, **options)
        x += font.text_length(word, 12) + font.text_length(" ", 12)
    path = tmp_path / name
    document.save(str(path))
    return path


def embedded_font(tmp_path):
    """Bytes of a real font file, so a page can be built with embedded glyphs."""
    path = tmp_path / "NotoSerif-Regular.ttf"
    with lzma.open(FONTS / "NotoSerif-Regular.ttf.xz") as packed:
        path.write_bytes(packed.read())
    return path


def test_words_placed_one_by_one_keep_their_gaps(tmp_path):
    path = placed_one_by_one(tmp_path, "helvetica.pdf", "helv")
    assert bookport.read(path).text().split() == WORDS


def test_a_times_page_is_measured_too(tmp_path):
    path = placed_one_by_one(tmp_path, "times.pdf", "tiro")
    assert bookport.read(path).text().split() == WORDS


def test_a_courier_page_is_measured_too(tmp_path):
    path = placed_one_by_one(tmp_path, "courier.pdf", "cour")
    assert bookport.read(path).text().split() == WORDS


def test_the_control_an_embedded_font_reads_the_same(tmp_path):
    """The control: with widths in the file the words were always separate."""
    path = placed_one_by_one(tmp_path, "embedded.pdf", "notos", embedded_font(tmp_path))
    assert bookport.read(path).text().split() == WORDS


def test_the_metrics_are_adobes():
    helvetica = _standard_widths("Helvetica")
    assert helvetica[" "] == 278
    assert helvetica["i"] == 222
    assert helvetica["m"] == 833
    assert _standard_widths("Courier")["i"] == 600
    assert _standard_widths("Times-Roman")["m"] == 778


def test_bold_and_italic_cuts_have_their_own_widths():
    assert _standard_widths("Helvetica-Bold")["m"] == 889  # Helvetica's is 833
    assert _standard_widths("Helvetica")["m"] == 833
    assert _standard_widths("Times-Italic")["m"] == 722  # Times-Roman's is 778
    assert _standard_widths("Times-Roman")["m"] == 778


def test_a_name_no_standard_font_has_falls_back_to_the_nearest_family():
    assert _standard_widths("ArialMT")["m"] == _standard_widths("Helvetica")["m"]
    assert _standard_widths("TimesNewRomanPS-BoldMT")["m"] == _standard_widths("Times-Bold")["m"]
    assert _standard_widths("") == {}


def test_an_embedded_font_is_read_through_its_own_table(tmp_path):
    """A page with an embedded font has /Widths, so the standard metrics stay out of it."""
    path = placed_one_by_one(tmp_path, "embedded.pdf", "notos", embedded_font(tmp_path))
    assert bookport.read(path).text().split() == WORDS
    assert b"/FontFile2" in path.read_bytes()
