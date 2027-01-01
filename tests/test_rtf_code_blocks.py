import bookport


def test_html_code_block_round_trip_through_rtf(tmp_path):
    src = tmp_path / "in.html"
    src.write_text("<html><head><title>T</title></head><body><p>Code:</p>"
                   "<pre>def f():\n    return 1\n\n    # done</pre>"
                   "<p>After <code>f()</code>.</p><p>Plain after.</p></body></html>", encoding="utf-8")
    direct = bookport.convert(src, tmp_path / "direct.md").read_text(encoding="utf-8")
    mid = bookport.convert(src, tmp_path / "mid.rtf")
    result = bookport.convert(mid, tmp_path / "roundtrip.md").read_text(encoding="utf-8")
    expected = "Code:\n\n```\ndef f():\n    return 1\n\n    # done\n```\n\nAfter `f()`.\n\nPlain after.\n"
    assert direct[direct.index("Code:"):] == expected
    assert result[result.index("Code:"):] == expected


def test_code_style_and_monospace_paragraphs(tmp_path):
    src = tmp_path / "in.rtf"
    src.write_bytes(rb"{\rtf1\ansi\deff1"
                    rb"{\fonttbl{\f0\fmodern Fixed;}{\f1\froman Georgia;}}"
                    rb"{\stylesheet{\s0 Normal;}{\s2 Code;}}"
                    rb"\pard\plain\s2 first\line   styled\par"
                    rb"\pard\plain\f0 one\line \tab two\par"
                    rb"\pard\plain See {\f0 mono} here.\par"
                    rb"\pard\plain first\line second\par}")
    book = bookport.read(src)
    body = book.tree(book.spine[0]).find("body")
    assert [el.tag for el in body][:4] == ["pre", "pre", "p", "p"]
    assert ["".join(el.itertext()) for el in body.findall("pre")] == ["first\n  styled", "one\n\ttwo"]
    assert body[2].find("code").text == "mono"
    assert body[3].find("br") is not None


def test_a_document_typed_in_courier_is_not_code(tmp_path):
    src = tmp_path / "in.rtf"
    src.write_bytes(rb"{\rtf1\ansi\deff0{\fonttbl{\f0\fmodern Courier New;}}"
                    rb"\pard\plain\f0 It was a dark night.\par\pard\plain\f0 The rain fell.\par}")
    book = bookport.read(src)
    assert [el.tag for el in book.tree(book.spine[0]).find("body")][:2] == ["p", "p"]
