"""DOCX reader: cells merged down keep their rowspan, and a page break inside a paragraph keeps the
words on its two sides apart."""

import re
import zipfile

import pytest

import bookport

NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
TYPES = ('<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
         '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
         '<Default Extension="xml" ContentType="application/xml"/>'
         '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.'
         'wordprocessingml.document.main+xml"/></Types>')
RELS = ('<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
        'officeDocument" Target="word/document.xml"/></Relationships>')
RESTART, CONTINUE = '<w:vMerge w:val="restart"/>', "<w:vMerge/>"
PAGE_BREAK = '<w:r><w:br w:type="page"/></w:r>'


def t(text):
    return f'<w:r><w:t xml:space="preserve">{text}</w:t></w:r>'


def tc(text, props=""):
    return f"<w:tc><w:tcPr>{props}</w:tcPr><w:p>{t(text) if text else ''}</w:p></w:tc>"


def read(tmp_path, body):
    path = tmp_path / "in.docx"
    document = f'<?xml version="1.0" encoding="UTF-8"?><w:document {NS}><w:body>{body}<w:sectPr/></w:body></w:document>'
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", TYPES)
        z.writestr("_rels/.rels", RELS)
        z.writestr("word/document.xml", document)
    book = bookport.read(path)
    html = "".join(doc.data.decode("utf-8") for _name, doc in book.documents())
    return book, html[html.find("<body"):]


def rows(html):
    return re.findall(r"<tr>(.*?)</tr>", html)


def test_a_cell_merged_down_two_rows_keeps_its_rowspan(tmp_path):
    table = (f"<w:tbl><w:tr>{tc('A1')}{tc('B1')}</w:tr>"
             f"<w:tr>{tc('A2', RESTART)}{tc('B2')}</w:tr>"
             f"<w:tr>{tc('', CONTINUE)}{tc('B3')}</w:tr></w:tbl>")

    _book, html = read(tmp_path, table)

    assert rows(html) == ["<td>A1</td><td>B1</td>", '<td rowspan="2">A2</td><td>B2</td>', "<td>B3</td>"]


def test_a_cell_merged_down_three_rows_and_a_second_merge_below_it(tmp_path):
    table = (f"<w:tbl><w:tr>{tc('A1', RESTART)}{tc('B1')}</w:tr>"
             f"<w:tr>{tc('', CONTINUE)}{tc('B2')}</w:tr>"
             f"<w:tr>{tc('', CONTINUE)}{tc('B3')}</w:tr>"
             f"<w:tr>{tc('A4', RESTART)}{tc('B4')}</w:tr>"
             f"<w:tr>{tc('', CONTINUE)}{tc('B5')}</w:tr>"
             f"<w:tr>{tc('A6')}{tc('B6')}</w:tr></w:tbl>")

    _book, html = read(tmp_path, table)

    assert rows(html) == ['<td rowspan="3">A1</td><td>B1</td>', "<td>B2</td>", "<td>B3</td>",
                          '<td rowspan="2">A4</td><td>B4</td>', "<td>B5</td>", "<td>A6</td><td>B6</td>"]


def test_a_merge_in_the_second_column_is_counted_by_grid_column(tmp_path):
    # the first cell of each row spans two grid columns, so the merged cell is at grid column 2
    wide = '<w:gridSpan w:val="2"/>'
    table = (f"<w:tbl><w:tr>{tc('A1', wide)}{tc('C1', RESTART)}{tc('D1')}</w:tr>"
             f"<w:tr>{tc('A2', wide)}{tc('', CONTINUE)}{tc('D2')}</w:tr></w:tbl>")

    _book, html = read(tmp_path, table)

    assert rows(html) == ['<td colspan="2">A1</td><td rowspan="2">C1</td><td>D1</td>',
                          '<td colspan="2">A2</td><td>D2</td>']


def test_a_merged_cell_that_also_spans_columns_keeps_both(tmp_path):
    both = '<w:gridSpan w:val="2"/>'
    table = (f"<w:tbl><w:tr>{tc('A1', both + RESTART)}{tc('C1')}</w:tr>"
             f"<w:tr>{tc('', both + CONTINUE)}{tc('C2')}</w:tr></w:tbl>")

    _book, html = read(tmp_path, table)

    first = rows(html)[0]
    assert 'colspan="2"' in first and 'rowspan="2"' in first
    assert rows(html)[1] == "<td>C2</td>"


def test_a_merge_under_a_row_shifted_with_grid_before_lands_on_the_right_cell(tmp_path):
    # Row 2 skips the first grid column (w:gridBefore), so its one continuation cell is in column 2.
    shifted = '<w:trPr><w:gridBefore w:val="1"/></w:trPr>'
    table = (f"<w:tbl><w:tr>{tc('A1', RESTART)}{tc('B1', RESTART)}</w:tr>"
             f"<w:tr>{shifted}{tc('', CONTINUE)}</w:tr></w:tbl>")

    _book, html = read(tmp_path, table)

    assert rows(html)[0] == '<td>A1</td><td rowspan="2">B1</td>'


def test_grid_before_also_places_a_merge_that_starts_in_the_shifted_row(tmp_path):
    shifted = '<w:trPr><w:gridBefore w:val="1"/></w:trPr>'
    table = (f"<w:tbl><w:tr>{tc('A1')}{tc('B1')}</w:tr>"
             f"<w:tr>{shifted}{tc('B2', RESTART)}</w:tr>"
             f"<w:tr>{tc('A3')}{tc('', CONTINUE)}</w:tr></w:tbl>")

    _book, html = read(tmp_path, table)

    assert '<td rowspan="2">B2</td>' in rows(html)[1]
    assert rows(html)[2] == "<td>A3</td>"


def test_a_continuation_with_no_cell_above_it_keeps_the_columns(tmp_path):
    table = f"<w:tbl><w:tr>{tc('', CONTINUE)}{tc('B1')}</w:tr><w:tr>{tc('A2')}{tc('B2')}</w:tr></w:tbl>"

    _book, html = read(tmp_path, table)

    assert [row.count("<td") for row in rows(html)] == [2, 2]
    assert "rowspan" not in html


def test_a_table_without_merges_reads_as_before(tmp_path):
    table = f"<w:tbl><w:tr>{tc('A1')}{tc('B1')}</w:tr><w:tr>{tc('A2')}{tc('B2')}</w:tr></w:tbl>"

    _book, html = read(tmp_path, table)

    assert rows(html) == ["<td>A1</td><td>B1</td>", "<td>A2</td><td>B2</td>"]


def test_a_page_break_inside_a_paragraph_keeps_the_words_apart(tmp_path):
    book, html = read(tmp_path, f"<w:p>{t('BEFORE')}{PAGE_BREAK}{t('AFTER')}</w:p>")

    assert "BEFORE<br/>AFTER" in html.replace("<br />", "<br/>")
    assert "BEFOREAFTER" not in book.text()


@pytest.mark.parametrize("paragraph", [
    f"<w:p>{PAGE_BREAK}</w:p>",
    f"<w:p>{PAGE_BREAK}{t('AFTER')}</w:p>",
    f"<w:p>{t('BEFORE')}{PAGE_BREAK}</w:p>",
], ids=["alone", "leading", "trailing"])
def test_a_page_break_at_the_edge_of_a_paragraph_leaves_nothing_behind(tmp_path, paragraph):
    _book, html = read(tmp_path, f"<w:p>{t('FIRST')}</w:p>{paragraph}<w:p>{t('LAST')}</w:p>")

    assert "<br" not in html


def test_an_ordinary_line_break_still_reads_as_a_break(tmp_path):
    _book, html = read(tmp_path, f"<w:p>{t('LINEONE')}<w:r><w:br/></w:r>{t('LINETWO')}</w:p>")

    assert "LINEONE<br/>LINETWO" in html.replace("<br />", "<br/>")
