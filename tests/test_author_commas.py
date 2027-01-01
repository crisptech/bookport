"""Authors containing commas must survive Markdown, Org and SNB round trips."""

from pathlib import Path

import pytest

import bookport
from bookport.fmt.markdown import book_from_markdown

PAGE = "<html><head><title>T</title></head><body><p>text</p></body></html>"
AUTHORS = ["Martin Luther King, Jr.", "Bo Kim"]


def test_authors_with_commas_survive_md_org_snb(tmp_path: Path):
    source = tmp_path / "in.html"
    source.write_text(PAGE, encoding="utf-8")
    book = bookport.read(source)
    book.metadata.authors = list(AUTHORS)
    for ext in ("md", "org", "snb"):
        output = tmp_path / f"out.{ext}"
        book.write(output)
        assert bookport.read(output).metadata.authors == AUTHORS, ext


def test_markdown_yaml_author_list_and_handwritten_comma(tmp_path: Path):
    from bookport.fmt.markdown import _front_matter

    source = tmp_path / "in.html"
    source.write_text(PAGE, encoding="utf-8")
    book = bookport.read(source)
    book.metadata.authors = list(AUTHORS)
    output = tmp_path / "out.md"
    book.write(output)
    meta, _ = _front_matter(output.read_text(encoding="utf-8"))
    assert meta["author"] == '["Martin Luther King, Jr.", "Bo Kim"]'

    handwritten = tmp_path / "hand.md"
    handwritten.write_text('---\ntitle: T\nauthor: "A, B"\n---\n\n# H\n\ntext\n', encoding="utf-8")
    assert book_from_markdown(handwritten.read_text(encoding="utf-8")).metadata.authors == ["A", "B"]


def test_org_semicolon_authors_and_handwritten_comma(tmp_path: Path):
    source = tmp_path / "in.html"
    source.write_text(PAGE, encoding="utf-8")
    book = bookport.read(source)
    book.metadata.authors = list(AUTHORS)
    output = tmp_path / "out.org"
    book.write(output)
    assert "#+author: Martin Luther King, Jr.; Bo Kim" in output.read_text(encoding="utf-8")

    handwritten = tmp_path / "hand.org"
    handwritten.write_text("#+title: T\n#+author: A, B\n\n* H\n\ntext\n", encoding="utf-8")
    assert bookport.read(handwritten).metadata.authors == ["A", "B"]


@pytest.mark.parametrize("name", ["King, Jr.", "Smith and Sons", "Bo Kim"])
@pytest.mark.parametrize("ext", ["md", "org", "snb"])
def test_one_author_stays_one(tmp_path, ext, name):
    source = tmp_path / "in.html"
    source.write_text(PAGE, encoding="utf-8")
    book = bookport.read(source)
    book.metadata.authors = [name]
    book.write(tmp_path / f"out.{ext}")
    assert bookport.read(tmp_path / f"out.{ext}").metadata.authors == [name]
