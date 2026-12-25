"""Conversion must never replace the input book through its output path."""

import os

import pytest

from bookport.__main__ import main

PAGE = b"<html><body><!-- original note --><p>Maple grove</p></body></html>"


@pytest.mark.parametrize("alias", [False, True], ids=["same-path", "hard-link"])
def test_refuse_source_as_output(tmp_path, capsys, alias):
    source = tmp_path / "page.html"
    source.write_bytes(PAGE)
    output = source
    if alias:
        output = tmp_path / "alias.html"
        try:
            os.link(source, output)
        except OSError as exc:
            pytest.skip(f"Hard links unavailable: {exc}")

    assert main([str(source), str(output)]) == 1
    assert "same file" in capsys.readouterr().err
    assert source.read_bytes() == PAGE


def test_distinct_output_is_still_writable(tmp_path):
    source = tmp_path / "page.html"
    source.write_bytes(PAGE)
    output = tmp_path / "copy.html"
    for _ in range(2):  # New output, then an existing file distinct from the source.
        assert main([str(source), str(output)]) == 0
        assert b"Maple grove" in output.read_bytes()
    assert source.read_bytes() == PAGE
