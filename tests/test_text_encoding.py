"""Text files in another code page, and UTF-16 without a byte-order mark (issue #13)."""

import subprocess
import sys

import pytest

import bookport
from bookport import markup
from bookport.errors import BookportError

RU = "Война и мир. Привет, мир! "


def cp1251_book(path):
    path.write_bytes((RU * 3).encode("cp1251"))
    return path


def written_text(path):
    return bookport.read(path).text()


def run_cli(*args):
    return subprocess.run([sys.executable, "-m", "bookport", *map(str, args)], check=False,
                          capture_output=True, text=True)


def test_convert_gives_the_reader_its_encoding(tmp_path):
    src = cp1251_book(tmp_path / "ru.txt")
    bookport.convert(src, tmp_path / "out.epub", encoding="cp1251")
    assert RU.strip()[:20] in written_text(tmp_path / "out.epub")


def test_convert_without_the_encoding_is_mojibake(tmp_path):
    src = cp1251_book(tmp_path / "ru.txt")
    bookport.convert(src, tmp_path / "out.epub")
    assert RU.strip()[:20] not in written_text(tmp_path / "out.epub")


def test_the_command_line_names_the_encoding(tmp_path):
    src = cp1251_book(tmp_path / "ru.txt")
    out = tmp_path / "cli.epub"
    result = run_cli(src, out, "--encoding", "cp1251")
    assert result.returncode == 0, result.stderr
    assert RU.strip()[:20] in written_text(out)


def test_the_command_line_without_the_flag_leaves_mojibake(tmp_path):
    src = cp1251_book(tmp_path / "ru.txt")
    out = tmp_path / "cli.epub"
    result = run_cli(src, out)
    assert result.returncode == 0, result.stderr
    assert RU.strip()[:20] not in written_text(out)


def test_a_format_without_that_reader_option_refuses_it(tmp_path):
    src = cp1251_book(tmp_path / "ru.txt")
    bookport.convert(src, tmp_path / "book.epub")
    out = tmp_path / "again.epub"
    result = run_cli(tmp_path / "book.epub", out, "--encoding", "cp1251")
    assert result.returncode == 1
    assert "Unknown option for EPUB: encoding" in result.stderr
    with pytest.raises(BookportError, match="Unknown option for EPUB: encoding"):
        bookport.read(tmp_path / "book.epub", encoding="cp1251")


def test_bomless_utf16_little_endian_has_no_nul(tmp_path):
    src = tmp_path / "u16le.txt"
    src.write_bytes((RU * 3).encode("utf-16-le"))
    text = written_text(src)
    assert "\x00" not in text
    assert RU.strip()[:20] in text


def test_bomless_utf16_big_endian_has_no_nul(tmp_path):
    src = tmp_path / "u16be.txt"
    src.write_bytes((RU * 3).encode("utf-16-be"))
    text = written_text(src)
    assert "\x00" not in text
    assert RU.strip()[:20] in text


def test_utf16_with_a_bom_still_reads(tmp_path):
    src = tmp_path / "bom.txt"
    src.write_bytes(b"\xff\xfe" + (RU * 3).encode("utf-16-le"))
    assert RU.strip()[:20] in written_text(src)


def test_plain_utf8_and_single_byte_text_are_untouched():
    assert markup.decode(b"hello world\n") == "hello world\n"
    assert markup.decode((RU * 3).encode("utf-8")) == RU * 3
    assert "\x00" not in markup.decode((RU * 3).encode("cp1251"))


def test_a_cyrillic_txt_file_is_read_by_the_reader_option(tmp_path):
    src = cp1251_book(tmp_path / "ru.txt")
    assert bookport.read(src, encoding="cp1251").text().strip() == (RU * 3).strip()
