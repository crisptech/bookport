"""The CLI reports what a reader left out, on stderr and in --info."""

import json
import sys

from .conftest import run


def test_reader_warnings(tmp_path):
    source = tmp_path / "book.typ"
    source.write_text("#set page(columns: 2)\n#show heading: it => it\n= Title\nText.\n", encoding="utf-8")
    output = tmp_path / "book.epub"
    cli = (sys.executable, "-m", "bookport", source)
    info = run(*cli, "--info")
    assert not info.stderr
    lost = json.loads(info.stdout)["lost"]
    assert len(lost) == 2
    assert "#set" in lost[0] and "#show" in lost[1]

    result = run(*cli, output)
    assert result.stdout.decode().strip() == str(output)
    assert result.stderr.decode().splitlines() == [f"bookport: warning: {message}" for message in lost]


def test_no_reader_warnings(tmp_path):
    source = tmp_path / "book.txt"
    source.write_text("Hello world.\n", encoding="utf-8")
    cli = (sys.executable, "-m", "bookport", source)
    assert json.loads(run(*cli, "--info").stdout)["lost"] == []
    result = run(*cli, tmp_path / "book.epub")
    assert not result.stderr
