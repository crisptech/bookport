# bookport

A Python library that reads and writes most ebook formats and nine markup languages, reads DjVu, turns PostScript and EPS into PDF and back, and draws Windows metafiles, with no other program and no dependencies. It is written for [Latheport](https://github.com/crisptech/Latheport).

What's new: the [changelog](CHANGELOG.md).

## Install

```
pip install git+https://github.com/crisptech/bookport
pip install https://github.com/crisptech/bookport/releases/download/v0.5.0/bookport_native-0.5.0-cp310-abi3-win_amd64.whl
```

Installing from `git+` needs Git. The second line is optional: bookport-native, the compiled DjVu decoders for 64-bit Windows (each [release](https://github.com/crisptech/bookport/releases) has Linux and macOS wheels too). Without it bookport reads DjVu the same way, in Python, more slowly.

PDFs with Hindi, Bengali, Tamil, Thai, Khmer, Burmese and other scripts whose letters join, stack or change places also need [typeport](https://github.com/crisptech/typeport). On 64-bit Windows:

```
pip install "bookport[scripts] @ git+https://github.com/crisptech/bookport"
```

On other systems that extra installs nothing: build typeport from its source and install it beside bookport.

## Use

```python
import bookport

book = bookport.read("novel.mobi")                  # any supported format -> Book
book.write("novel.epub")                             # format from the extension
book.write("novel.pdf", page_size="ereader", text_size="large")
bookport.convert("story.fb2", "story.azw3")
bookport.formats()                                   # {"epub": {"name": "EPUB", "read": True, "write": True}, ...}
bookport.convert("paper.tex", "paper.docx")         # LaTeX with its equations and citations
bookport.djvu.to_pdf("scan.djvu", "scan.pdf")        # a searchable PDF
bookport.ps.to_pdf("figure.eps", "figure.pdf")       # PostScript or EPS as PDF
bookport.ps.from_pdf("paper.pdf", "paper.ps")        # and PDF as PostScript (or one page as EPS)
bookport.ps.to_svg("figure.eps", "figure.svg")       # PostScript or EPS as SVG, for books
bookport.metafile.to_pdf("chart.emf", "chart.pdf")   # a Windows metafile (EMF, EMF+, WMF) as PDF or SVG
```

From a terminal:

```
bookport novel.mobi novel.epub
bookport novel.epub novel.rst --pictures
bookport novel.epub novel.pdf --page-size a5 --text-size normal
bookport novel.fb2 novel.book --to epub --epub-version 2
bookport --info novel.azw3
bookport --formats
```

All the calls, command line options and writer options are in [docs/api.md](docs/api.md).

## What it reads and writes

| Format | Read | Write |
|---|---|---|
| EPUB 2 and 3 | ✓ | ✓ (EPUB 3 with an NCX, or EPUB 2) |
| Kobo EPUB (`.kepub`), OEB zip | ✓ | |
| Kindle MOBI, AZW (MOBI 6 + KF8 in one file) | ✓ | ✓ |
| Kindle AZW3 (KF8) | ✓ | ✓ |
| Mobipocket PRC | ✓ | |
| FictionBook 2 (`.fb2`, `.fb2.zip`) | ✓ | ✓ |
| PDF | ✓ | ✓ |
| Word (DOCX) | ✓ | ✓ |
| RTF | ✓ | ✓ |
| OpenDocument text (ODT) | ✓ | ✓ |
| HTML, HTMLZ | ✓ | ✓ |
| Plain text, TXTZ, Markdown | ✓ | ✓ |
| Palm eReader, PalmDOC, zTXT (`.pdb`) | ✓ | ✓ |
| Plucker (`.pdb`) | ✓ (text, links and pictures) | |
| PML, PMLZ | ✓ | ✓ |
| Sony BBeB (LRF) | ✓ | ✓ |
| Microsoft Reader (LIT) | ✓ (and unpacked) | ✓ |
| Compiled HTML Help (CHM) | ✓ (and unpacked) | |
| Rocket eBook (RB) | ✓ | ✓ |
| Psion TCR | ✓ | ✓ |
| Shanda Bambook (SNB) | ✓ | ✓ |
| Comics: CBZ, CBR (stored pages), a folder of images, one image | ✓ (fixed layout) | ✓ CBZ, from books made of pictures |
| LaTeX, reStructuredText, Org, AsciiDoc, MediaWiki, Typst | ✓ | ✓ |
| DocBook (4 and 5), man pages, Textile | ✓ | ✓ (DocBook 5) |
| DjVu (bundled and indirect) | ✓ (and `djvu.to_pdf`, `djvu.to_text`) | |
| PostScript and EPS (`.ps`, `.eps`, DOS EPS with a preview) | ✓ (fixed layout, through PDF), and `ps.to_pdf`, `ps.to_svg` | from PDF (`ps.from_pdf`) |

Every book goes through one model, `bookport.Book`, so anything read can be written to any writable format. What each format keeps is in [docs/formats.md](docs/formats.md).

## What it does not do

- It never removes DRM. Protected books raise `bookport.DRMError`.
- Kindle KFX and Topaz books are refused.
- JBIG2 pictures inside PDFs are not read.
- CHM, DjVu, Plucker, Kobo EPUB, OEB zip and Mobipocket PRC are read, not written.
- Without typeport, the letters of the scripts above are drawn one after the other.

## Results

Each row compares the two on the same files. The Calibre figures were measured with bookport 0.1.0 (MOBI) and 0.2.0 (CHM, PDF), the Pandoc and DjVuLibre ones with 0.3.0, and Ghostscript's with 0.4.0 (its version was not recorded).

| Job | The other program | bookport |
|---|---|---|
| Install size | Calibre 9.17.0: 666.5 MB | 4.3 MB |
| Python documentation CHM to EPUB | Calibre: 196.8 s, 7,781 epubcheck errors | 18.0 s, 0 errors |
| EPUB to MOBI, median of 13 books | Calibre: 1.60 s | 0.96 s |
| EPUB to PDF, median of 13 books | Calibre: 5.88 s, 1,140 MB peak | 1.46 s, 46 MB |
| 11 arXiv papers in LaTeX, median | Pandoc 3.12: 0.271 s | 0.100 s |
| 20 DjVu books to PDF, with bookport-native | DjVuLibre 3.5: 388.8 s, 2,194 MB | 28.9 s, 146 MB |
| 60-page PostScript file to PDF | Ghostscript: **0.28 s** | 0.74 s |

Where the others are ahead: Ghostscript is faster on that file, and DjVuLibre makes PDFs about 13 times faster than bookport without bookport-native. Full tables: [docs/measured.md](docs/measured.md).

## More

- [docs/api.md](docs/api.md): command line, Python, writer options, errors
- [docs/formats.md](docs/formats.md): what each format keeps, limits on untrusted files
- [docs/measured.md](docs/measured.md): the comparison with Calibre and how it is tested
- [CONTRIBUTING.md](CONTRIBUTING.md) (code layout), [SECURITY.md](SECURITY.md)

Sibling libraries: [officeport](https://github.com/crisptech/officeport) (office documents to PDF), [typeport](https://github.com/crisptech/typeport) (fonts and text), [meshport](https://github.com/crisptech/meshport) (3D), [packport](https://github.com/crisptech/packport) (archives) and [pixport](https://github.com/crisptech/pixport) (pictures).

## Requirements

Python 3.10 or later, nothing else. Pillow (optional) adds WebP, TIFF and JPEG 2000 pictures. The tests run on Windows and Linux with Python 3.10 and 3.13.

## License

MIT, see [LICENSE](LICENSE). The bundled Noto fonts are under the SIL Open Font License 1.1 (`src/bookport/fonts/OFL.txt`). The Core 14 AFM files in `src/bookport/ps/afm/` are Adobe's, unchanged, with their terms in `MustRead.html` beside them.
