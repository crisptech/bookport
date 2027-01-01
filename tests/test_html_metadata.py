import bookport


def test_html_round_trip_publication_metadata(tmp_path):
    src = tmp_path / "in.html"
    src.write_text("<html><head><title>T</title></head><body><p>text</p></body></html>")
    book = bookport.read(src)
    book.metadata.publisher = 'Small & "Independent" Press'
    book.metadata.date = "1999-05-04"
    book.metadata.subjects = ["Cats", "Maps"]
    dst = tmp_path / "out.html"
    book.write(dst)
    metadata = bookport.read(dst).metadata
    assert metadata.publisher == book.metadata.publisher
    assert metadata.date == book.metadata.date
    assert metadata.subjects == book.metadata.subjects
