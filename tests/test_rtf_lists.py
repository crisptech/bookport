"""RTF lists, in both directions (issue #16)."""

import bookport
from bookport import Book, Metadata

BS = chr(92)


def word_list(*items, marker=BS + "'b7"):
    body = "".join(
        BS + "pard" + BS + "ls1" + BS + "ilvl0{" + BS + "listtext " + marker + BS + "tab}" + text + BS + "par"
        for text in items
    )
    return ("{" + BS + "rtf1" + BS + "ansi{" + BS + "fonttbl{" + BS + "f0 Arial;}}" + body + "}").encode("latin-1")


def book_with(html_body):
    book = Book(Metadata(title="T", authors=["A"]))
    book.add(
        "c.xhtml",
        '<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>t</title></head>'
        f"<body>{html_body}</body></html>",
        spine=True,
    )
    return book


def html_of(path):
    return "".join(resource.data.decode("utf-8") for _, resource in bookport.read(path).documents())


def test_a_word_style_bullet_list_is_a_list(tmp_path):
    (tmp_path / "in.rtf").write_bytes(word_list("ALPHA", "BETA"))
    html = html_of(tmp_path / "in.rtf")
    assert "<ul><li>ALPHA</li><li>BETA</li></ul>" in html
    assert BS not in html  # the listtext group is not part of the text


def test_a_word_style_numbered_list_is_ordered(tmp_path):
    (tmp_path / "in.rtf").write_bytes(word_list("ONE", "TWO", marker="1."))
    assert "<ol><li>ONE</li><li>TWO</li></ol>" in html_of(tmp_path / "in.rtf")


def test_a_deeper_level_nests_inside_the_item_above(tmp_path):
    body = (BS + "pard" + BS + "ls1" + BS + "ilvl0{" + BS + "listtext " + BS + "'b7" + BS + "tab}OUTER" + BS + "par"
            + BS + "pard" + BS + "ls1" + BS + "ilvl1{" + BS + "listtext" + BS + "'b7" + BS + "tab}INNER" + BS + "par")
    (tmp_path / "in.rtf").write_bytes(("{" + BS + "rtf1" + BS + "ansi" + body + "}").encode("latin-1"))
    html = html_of(tmp_path / "in.rtf")
    assert "<ul><li>OUTER<ul><li>INNER</li></ul></li></ul>" in html


def test_an_epub_becomes_rtf_lists_and_comes_back_with_four_items(tmp_path):
    book_with("<ul><li>ALPHA</li><li>BETA</li></ul><ol><li>ONE</li><li>TWO</li></ol>").write(tmp_path / "o.rtf")
    raw = (tmp_path / "o.rtf").read_text(encoding="latin-1")
    assert "listtable" in raw
    assert BS + "ls" in raw
    assert BS + "listtext" in raw
    html = html_of(tmp_path / "o.rtf")
    assert html.count("<li") == 4
    assert "<ul><li>ALPHA</li><li>BETA</li></ul>" in html
    assert "<ol><li>ONE</li><li>TWO</li></ol>" in html


def test_a_paragraph_between_lists_is_not_a_list_item(tmp_path):
    book_with("<ul><li>ALPHA</li></ul><p>BETWEEN</p><ul><li>BETA</li></ul>").write(tmp_path / "o.rtf")
    html = html_of(tmp_path / "o.rtf")
    assert html.count("<ul>") == 2
    assert "<p>BETWEEN</p>" in html

    (tmp_path / "in.rtf").write_bytes(word_list("ALPHA"))
    plain = ("{" + BS + "rtf1" + BS + "ansi" + BS + "pard" + BS + "fs24 PLAIN" + BS + "par}")
    (tmp_path / "plain.rtf").write_bytes(plain.encode("latin-1"))
    assert "<p>PLAIN</p>" in html_of(tmp_path / "plain.rtf")
