import re
import zipfile

import pytest

import bookport
from bookport import markup


@pytest.mark.parametrize("break_tag", [b"<w:br/>", b"<w:cr/>"])
def test_word_code_block_preserves_lines_and_indentation(tmp_path, break_tag):
    source = tmp_path / "in.html"
    source.write_text("<html><head><title>T</title></head><body><p>Code:</p>"
                      "<pre><b>def f():\n    first = 1</b>\n\n    return first</pre>"
                      "<p>First<br/>Second</p></body></html>", encoding="utf-8")
    direct = tmp_path / "direct.md"
    docx = tmp_path / "mid.docx"
    converted = tmp_path / "converted.md"
    bookport.convert(source, direct)
    bookport.convert(source, docx)
    if break_tag != b"<w:br/>":
        alternate = tmp_path / "mid-cr.docx"
        with zipfile.ZipFile(docx) as original, zipfile.ZipFile(alternate, "w") as rewritten:
            for name in original.namelist():
                content = original.read(name)
                if name == "word/document.xml":
                    assert b"<w:br/>" in content
                    content = content.replace(b"<w:br/>", break_tag)
                rewritten.writestr(name, content)
        docx = alternate
    bookport.convert(docx, converted)
    expected = "```\ndef f():\n    first = 1\n\n    return first\n```"
    pattern = r"```\n.*?\n```"
    assert re.search(pattern, direct.read_text(encoding="utf-8"), re.DOTALL).group() == expected
    assert re.search(pattern, converted.read_text(encoding="utf-8"), re.DOTALL).group() == expected
    book = bookport.read(docx)
    root = book.tree(book.spine[0])
    assert markup.text_of(next(root.iter("pre"))) == expected[4:-4]
    plain = next(p for p in root.iter("p") if markup.text_of(p) == "FirstSecond")
    assert [el.tag for el in plain] == ["br"]
