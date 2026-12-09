"""FB2 subjects: genre codes go in <genre>, every subject comes back, none is invented."""

import re

import pytest

import bookport
from bookport import Book, Metadata

PAGE = ('<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>t</title></head>'
        "<body><p>x</p></body></html>")


def _write(tmp_path, subjects, fmt="fb2"):
    book = Book(Metadata(title="T", authors=["A"], language="en", subjects=list(subjects)))
    book.add("c.xhtml", PAGE, spine=True)
    path = tmp_path / f"book.{fmt}"
    book.write(path)
    return path


def _genres(path):
    return re.findall(r"<genre>([^<]*)</genre>", path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("subjects", [
    ["romance", "history", "war", "love", "family", "travel", "science"],   # the report: two were lost
    ["Romance", "History"],                                                # the report: "prose" was added
    ["sf_fantasy", "humor", "adventure", "detective", "poetry", "thriller", "science"],  # seven real genres
    ["dragons", "sf_fantasy", "Magic", "humor"],                           # genres between other subjects
    ["prose"],                                                             # not a genre code, though it was written as one
    ["unrecognised"],
    [],
], ids=["seven-lower-case", "capitalised", "seven-genres", "mixed", "prose", "unrecognised", "none"])
def test_subjects_read_back_as_written(tmp_path, subjects):
    assert bookport.read(_write(tmp_path, subjects)).metadata.subjects == subjects


def test_only_real_genre_codes_are_written_as_genres(tmp_path):
    path = _write(tmp_path, ["romance", "sf_fantasy", "History", "science", "war"])

    assert _genres(path) == ["sf_fantasy", "science"]
    assert "<keywords>romance, sf_fantasy, History, science, war</keywords>" in path.read_text(encoding="utf-8")


def test_a_book_without_a_genre_code_gets_the_schemas_placeholder_not_an_invented_genre(tmp_path):
    path = _write(tmp_path, ["Romance", "History"])

    assert _genres(path) == ["unrecognised"]
    assert bookport.read(path).metadata.subjects == ["Romance", "History"]


def test_more_than_five_genres_are_all_written(tmp_path):
    genres = ["sf_fantasy", "humor", "adventure", "detective", "poetry", "thriller", "science"]
    path = _write(tmp_path, genres)

    assert _genres(path) == genres
    assert "<keywords>" not in path.read_text(encoding="utf-8")


def test_another_writers_genres_and_keywords_are_both_subjects(tmp_path):
    path = _write(tmp_path, [])
    text = path.read_text(encoding="utf-8").replace(
        "<genre>unrecognised</genre>",
        "<genre>sf_fantasy</genre><genre>humor</genre>")
    text = text.replace("<book-title>", "<keywords>dragons, humor, Magic</keywords><book-title>", 1)
    path.write_text(text, encoding="utf-8")

    assert bookport.read(path).metadata.subjects == ["sf_fantasy", "dragons", "humor", "Magic"]


def test_epub_control_keeps_the_same_subjects(tmp_path):
    subjects = ["romance", "history", "war", "love", "family", "travel", "science"]
    assert bookport.read(_write(tmp_path, subjects, "epub")).metadata.subjects == subjects
