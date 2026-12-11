"""Merged table cells (colspan / rowspan) survive writing RTF and FB2, and reading RTF."""

import re

import pytest

import bookport
from bookport import Book, Metadata
from bookport.fmt import rtf

XHTML = ('<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>t</title></head>'
         "<body><table>{rows}</table></body></html>")
ACROSS_AND_DOWN = ('<tr><td colspan="2">HEAD</td><td>H3</td></tr>'
                   '<tr><td rowspan="2">R2</td><td>B2</td><td>C2</td></tr>'
                   "<tr><td>B3</td><td>C3</td></tr>")
BLOCK = ('<tr><td colspan="2" rowspan="2">BIG</td><td>C1</td></tr>'
         "<tr><td>C2</td></tr>"
         "<tr><td>A3</td><td>B3</td><td>C3</td></tr>")
PLAIN = "<tr><td>A1</td><td>B1</td></tr><tr><td>A2</td><td>B2</td></tr>"


def _table(book):
    """The first table as rows of (text, colspan, rowspan)."""
    html = "".join(doc.data.decode("utf-8") for _item, doc in book.documents())
    rows = []
    for tr in re.findall(r"<tr\b.*?</tr>", html, re.DOTALL):
        row = []
        for attrs, inner in re.findall(r"<t[dh]\b([^>]*)>(.*?)</t[dh]>", tr, re.DOTALL):
            span = {name: int(n) for name, n in re.findall(r'(colspan|rowspan)="(\d+)"', attrs)}
            row.append((re.sub(r"<[^>]+>", "", inner).strip(), span.get("colspan", 1), span.get("rowspan", 1)))
        rows.append(row)
    return rows


def _round_trip(tmp_path, rows, fmt):
    book = Book(Metadata(title="T", authors=["A"]))
    book.add("c.xhtml", XHTML.format(rows=rows), spine=True)
    path = tmp_path / f"out.{fmt}"
    book.write(path)
    return _table(bookport.read(path)), path


@pytest.mark.parametrize("fmt", ["rtf", "fb2"])
def test_cells_merged_across_and_down_are_kept(tmp_path, fmt):
    table, _path = _round_trip(tmp_path, ACROSS_AND_DOWN, fmt)

    assert table == [[("HEAD", 2, 1), ("H3", 1, 1)],
                     [("R2", 1, 2), ("B2", 1, 1), ("C2", 1, 1)],
                     [("B3", 1, 1), ("C3", 1, 1)]]


@pytest.mark.parametrize("fmt", ["rtf", "fb2"])
def test_a_cell_merged_both_ways_is_kept(tmp_path, fmt):
    table, _path = _round_trip(tmp_path, BLOCK, fmt)

    assert table == [[("BIG", 2, 2), ("C1", 1, 1)],
                     [("C2", 1, 1)],
                     [("A3", 1, 1), ("B3", 1, 1), ("C3", 1, 1)]]


@pytest.mark.parametrize("fmt", ["rtf", "fb2", "odt", "html"])
def test_control_a_table_without_merged_cells_gets_no_spans(tmp_path, fmt):
    table, path = _round_trip(tmp_path, PLAIN, fmt)

    assert table == [[("A1", 1, 1), ("B1", 1, 1)], [("A2", 1, 1), ("B2", 1, 1)]]
    if fmt == "rtf":
        assert b"\\clmgf" not in path.read_bytes() and b"\\clvmgf" not in path.read_bytes()


@pytest.mark.parametrize("fmt", ["odt", "html"])
def test_control_formats_that_already_kept_merged_cells(tmp_path, fmt):
    table, _path = _round_trip(tmp_path, ACROSS_AND_DOWN, fmt)

    assert table[0][0] == ("HEAD", 2, 1) and table[1][0] == ("R2", 1, 2)


def test_rtf_gives_every_row_the_same_number_of_cells(tmp_path):
    _table_read, path = _round_trip(tmp_path, ACROSS_AND_DOWN, "rtf")

    rows = re.findall(rb"\\trowd.*?\\row\b", path.read_bytes(), re.DOTALL)
    assert [len(re.findall(rb"\\cellx\d+", row)) for row in rows] == [3, 3, 3]
    assert [len(re.findall(rb"\\cell ", row)) for row in rows] == [3, 3, 3]
    assert rows[0].count(b"\\clmgf") == 1 and rows[0].count(b"\\clmrg") == 1
    assert rows[1].count(b"\\clvmgf") == 1 and rows[2].count(b"\\clvmrg") == 1


def test_fb2_writes_the_span_attributes(tmp_path):
    _table_read, path = _round_trip(tmp_path, ACROSS_AND_DOWN, "fb2")

    xml = path.read_text("utf-8")
    assert '<td colspan="2">HEAD</td>' in xml and '<td rowspan="2">R2</td>' in xml
    assert "<td>H3</td>" in xml


def test_merged_cells_from_another_rtf_writer_are_read():
    # the way Word writes them: the row's definition is repeated, and a row may reuse the last one
    src = (rb"{\rtf1\ansi "
           rb"\trowd\clmgf\cellx1000\clmrg\cellx2000\cellx3000\pard\intbl HEAD\cell\cell H3\cell\row"
           rb"\trowd\clvmgf\cellx1000\cellx2000\cellx3000\pard\intbl R2\cell B2\cell C2\cell\row"
           rb"\trowd\clvmrg\cellx1000\cellx2000\cellx3000\pard\intbl\cell B3\cell C3\cell\row"
           rb"\pard\intbl\cell B4\cell C4\cell\row"
           rb"\pard after\par}")

    table = _table(rtf.from_bytes(src))

    assert table == [[("HEAD", 2, 1), ("H3", 1, 1)],
                     [("R2", 1, 3), ("B2", 1, 1), ("C2", 1, 1)],
                     [("B3", 1, 1), ("C3", 1, 1)],
                     [("B4", 1, 1), ("C4", 1, 1)]]


def test_rtf_merge_words_that_do_not_fit_the_row_are_ignored():
    # two cells defined, three written: the definition can't be trusted, so every cell is kept
    src = (rb"{\rtf1\ansi \trowd\clmgf\cellx1000\clmrg\cellx2000\pard\intbl A\cell B\cell C\cell\row\pard x\par}")

    assert _table(rtf.from_bytes(src)) == [[("A", 1, 1), ("B", 1, 1), ("C", 1, 1)]]


def _cells_html(src: bytes) -> list[str]:
    html = "".join(doc.data.decode("utf-8") for _item, doc in rtf.from_bytes(src).documents())
    return re.findall(r"<td\b[^>]*>.*?</td>", html, re.DOTALL)


def test_text_in_the_rest_of_a_cell_merged_across_is_kept():
    # writers leave \\clmrg cells empty, but one that holds text must not lose it: LibreOffice shows "A B"
    src = (rb"{\rtf1\ansi{\fonttbl{\f0 Arial;}}\trowd\clmgf\cellx2000\clmrg\cellx4000"
           rb"\pard\intbl A\cell B\cell\row\pard x\par}")

    assert _cells_html(src) == ['<td colspan="2">A<br/>B</td>']


def test_text_in_the_rest_of_a_cell_merged_down_is_kept():
    src = (rb"{\rtf1\ansi \trowd\clvmgf\cellx1000\cellx2000\pard\intbl A\cell X\cell\row"
           rb"\trowd\clvmrg\cellx1000\cellx2000\pard\intbl B\cell Y\cell\row\pard x\par}")

    assert _cells_html(src) == ['<td rowspan="2">A<br/>B</td>', "<td>X</td>", "<td>Y</td>"]


def test_an_empty_rest_of_a_merged_cell_adds_nothing():
    src = (rb"{\rtf1\ansi \trowd\clmgf\cellx2000\clmrg\cellx4000\cellx6000"
           rb"\pard\intbl A\cell\pard\intbl\cell C\cell\row\pard x\par}")

    assert _cells_html(src) == ['<td colspan="2">A</td>', "<td>C</td>"]
