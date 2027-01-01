# Contributing

Thanks for helping. Bug reports, new formats and fixes are all welcome.

## Reporting a bug

Open an issue with the book that fails, if you can share it, what you ran, and what went wrong: an error, missing text, a lost table of contents, a file another reader refuses.

Security problems go through [SECURITY.md](SECURITY.md) instead, not a public issue.

## Making a change

On Linux or macOS:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/python -m pytest
.venv/bin/ruff check .
```

On Windows:

```
python -m venv .venv
.venv\Scripts\pip install -e .[dev]
.venv\Scripts\python -m pytest
.venv\Scripts\ruff check .
```

Some tests check bookport's output with independent tools and skip when those aren't there: Calibre (`ebook-convert`), epubcheck (set `BOOKPORT_TOOLS` to the `tools.json` that `benchmarks/fetch_corpus.py --tools` writes) and PyMuPDF (installed with the `dev` extra, as is Pillow). GitHub Actions runs the tests on Windows and Linux with Python 3.10 and 3.13 and `ruff check` on every pull request.

- **Write from published format descriptions**: the IDPF/W3C EPUB specifications, the MobileRead wiki, ECMA-376, ODF, RTF 1.9.1, ISO 32000, Microsoft's LZX description. Never from another converter's source code, and in particular never from Calibre's, which is GPL.
- **No dependencies.** bookport is pure Python with nothing to install. Pillow is optional and only widens the image formats that can be converted.
- **Hostile files**: readers must raise `BookportError` (or `DRMError`) and nothing else, never write outside a temporary folder, and never use unbounded memory. Unpack through the helpers in `limits.py` (`inflate`, `bunzip`, `zip_read`, `check_pixels`) and find local files with `limits.safe_path`, which allows only the book's own folder and one level up. A new reader gets seed files in `tests/test_fuzz.py`, and each new check gets a file in `tests/test_hostile.py` that fails without it.
- **Never remove DRM.** Protected books are refused with `DRMError`.
- **Check against real readers.** New output should be read back by at least one independent program (Calibre, epubcheck, PyMuPDF), as the tests do.
- **Changelog:** add a line under `## Unreleased` in [CHANGELOG.md](CHANGELOG.md) for anything a user would notice.

`benchmarks/fetch_corpus.py` downloads the comparison corpus (public-domain books from Project Gutenberg and Standard Ebooks), epubcheck and a portable Java into a scratch folder; `benchmarks/compare_calibre.py` runs the comparison.

## Code layout

- `src/bookport/book.py`: the Book model. `registry.py`: formats, detection, read, write, convert.
- `src/bookport/markup.py`, `css.py`, `flow.py`, `clean.py`, `links.py`, `toc.py`, `text.py`: HTML parsing and writing, a CSS engine, styled blocks for non-HTML writers, XHTML5 cleanup, link rewriting.
- `src/bookport/fmt/`: one module per format family. `src/bookport/textwriter.py`, `mathml.py`, `bib.py`: what the markup writers share (equations, citations).
- `src/bookport/djvu/`: the DjVu decoders (ZP, BZZ, JB2, IW44, MMR), page compositing and the PDF writer; `native/`: the optional bookport-native package (Rust, PyO3), the same decoders compiled.
- `src/bookport/pdf/`: the typesetter (`typeset.py`), TrueType subsetting (`ttf.py`), the PDF writer (`objects.py`) and reader (`parser.py`, `crypt.py`, `reader.py`), rewriting (`rewrite.py`) and the invisible text layer (`textlayer.py`).
- `src/bookport/palm.py`, `mobi_index.py`, `lzx.py`, `images.py`: PDB, PalmDOC, HUFF/CDIC, Kindle indexes, LZX, image codecs.
- `src/bookport/ps/`: PostScript. The scanner (`scan.py`), files and filters (`files.py`), the interpreter (`interp.py`) and its operators (`ops_core.py`, `ops_graphics.py`, `ops_text.py`), the PDF pages it paints (`device.py`), fonts (`fonts.py`, `cff.py`) and `topdf.py`; SVG output in `tosvg.py`, with glyph outlines (Type 1, Type 2, TrueType) from `outlines.py`; the other way, `write.py` and its `write_*.py` helpers. `ps/afm/`: Adobe's Core 14 font metrics.
- `src/bookport/metafile/`: Windows metafiles. `emf.py`, `wmf.py` and `emfplus.py` read the records; `gdi.py` keeps the drawing state (mapping modes, world transforms, pens, brushes, clipping, SaveDC) and draws on `canvas.py`, a page of the PostScript reader's PDF device; `fonts.py` finds and embeds Windows' own fonts, `shape.py` joins Arabic and orders right-to-left text, `region.py` combines regions, `dib.py` decodes bitmaps.
- `src/bookport/fonts/`: Noto Serif (four styles) and Noto Sans Mono, under the SIL Open Font License.

## License

By contributing, you agree that your contribution is licensed under the [MIT License](LICENSE).
