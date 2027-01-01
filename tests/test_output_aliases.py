"""Readable output aliases should write through their main format while keeping the filename."""

import pytest

from bookport import formats
from bookport.__main__ import main
from bookport.registry import _WRITE_ALIASES

PAGE = b"<html><head><title>T</title></head><body><p>text</p></body></html>"


@pytest.mark.parametrize("alias", ["htm", "markdown", "latex", "xhtml", "text",
                                   "asciidoc", "asc", "mediawiki", "docbook"])


def test_cli_writes_readable_output_aliases(tmp_path, capsys, alias):
    source = tmp_path / "in.html"
    source.write_bytes(PAGE)
    output = tmp_path / f"out.{alias}"

    assert main([str(source), str(output)]) == 0, capsys.readouterr().err
    assert output.is_file() and output.stat().st_size > 0
    assert source.read_bytes() == PAGE
    assert formats()[alias]["read"] is True
    assert formats()[alias]["write"] is False


@pytest.mark.parametrize("alias, canonical", sorted(_WRITE_ALIASES.items()))
def test_write_alias_uses_main_format_writer(tmp_path, alias, canonical):
    from bookport import read
    from bookport.registry import write_book

    source = tmp_path / "in.html"
    source.write_bytes(PAGE)
    book = read(source)
    output = tmp_path / f"out.{alias}"

    assert write_book(book, output) == output
    assert output.is_file() and output.stat().st_size > 0
    assert read(output).word_count() >= 1
